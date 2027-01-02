"""Routes for the Master Kill Switch and the once-a-month update."""

from __future__ import annotations

import threading
import time

from paper_trader import bot_guards, learn, market_calendar, quotes, risk_manager
from paper_trader.options_book import OPTION_PRODUCTS

MAX_WATCH = 24
MAX_RETRAIN = 6

_JOBS: dict[str, dict] = {}
_GUARD = threading.Lock()


def _key(desk) -> str:
    return str(desk.guard_dir.resolve())


def status(desk) -> dict:
    # Read the job first: a finished job has already saved its report.
    with _GUARD:
        job = dict(_JOBS.get(_key(desk)) or {})
    state = bot_guards.load_state(desk.guard_dir)
    today = learn.desk_day()
    daily = bool(risk_manager.kill_state(desk.kill_path, today).get("armed") or desk.breaker().get("tripped"))
    now = bot_guards.now_denver()
    return {
        "ok": True,
        "master_kill_switch": bool(state["master_kill_switch"]),
        "master_kill_since": state["master_kill_since"],
        "unreadable": bool(state.get("unreadable")),
        "daily_kill_switch_date": today if daily else None,
        "options_open": bot_guards.is_us_options_market_open(now),
        "denver": market_calendar.denver_clock(now),
        "last_monthly_update": state["last_monthly_update"],
        "monthly": bot_guards.monthly_status(state, now),
        "monthly_report": state["monthly_report"],
        "job": job,
    }


def _rate(row: dict) -> float:
    seen = int(row.get("seen") or 0)
    return int(row.get("matched") or 0) / seen if seen else 0.0


def refresh(desk, job: dict) -> dict:
    """Refit strategy settings, rank the option watchlist, and queue AI retraining."""
    focus = str(desk.journal.symbol or "").upper()
    _saved, watched = learn.read_watch(desk.watch_path)
    watch = list(dict.fromkeys(s for s in [focus, *(watched or ())] if s))[:MAX_WATCH]
    targets = list(dict.fromkeys(watch + list(OPTION_PRODUCTS)))
    job.update(total=len(targets), done=0)
    rows, failed = {}, []
    for symbol in targets:
        job["step"] = f"Refitting {symbol}"
        try:
            rows[symbol] = learn.touch_symbol(desk.learn_path, symbol, quotes.load_bars(symbol, refresh=True),
                                              tab="monthly")
        except Exception:
            failed.append(symbol)
        job["done"] += 1
    if len(rows) * 2 < len(targets):
        raise ValueError(f"Only {len(rows)} of {len(targets)} markets had fresh quotes. "
                         "Nothing was recorded, so you can try again.")
    ranked = sorted((s for s in OPTION_PRODUCTS if s in rows),
                    key=lambda s: (-_rate(rows[s]), -int(rows[s].get("seen") or 0), s))
    ranked += [s for s in OPTION_PRODUCTS if s not in rows]

    retraining = []
    try:
        from paper_trader import ext_ai

        svc = ext_ai.service(desk)
        svc._shared.clear()
        svc.frames.clear()
        trained = [s for s in ext_ai._read(svc.models / "marks.json", {}) if s in rows]
        for symbol in list(dict.fromkeys([focus, *trained, *ranked[:3]])):
            if len(retraining) >= MAX_RETRAIN:
                break
            if symbol in rows and svc.retrain(symbol):
                retraining.append(symbol)
    except Exception:
        pass

    changed = [{"symbol": s, "from": r["previous_rule"], "to": r["rule"]}
               for s, r in rows.items() if r.get("previous_rule") and r["previous_rule"] != r["rule"]]
    keep = ("rule", "seen", "matched", "average", "squeeze", "calc", "smooth", "as_of")
    return {
        "at": int(time.time()),
        "refit": len(rows),
        "failed": failed,
        "changed": changed,
        "option_watchlist": ranked,
        "retraining": retraining,
        "params": {s: {k: r.get(k) for k in keep} for s, r in rows.items()},
    }


def _run(desk, job: dict) -> None:
    try:
        report = refresh(desk, job)
        bot_guards.record_monthly(desk.guard_dir, report)
        job.update(status="updated", step="", message=f"Monthly update completed on {learn.desk_day()}.")
    except Exception as exc:
        job.update(status="failed", step="", message=str(exc) or exc.__class__.__name__)


def trigger_monthly_update(desk, force: bool = False, background: bool = True) -> dict:
    with _GUARD:
        job = _JOBS.get(_key(desk))
        if job and job["status"] == "running":
            return {"status": "running", "message": "The monthly update is already running."}
        state = bot_guards.load_state(desk.guard_dir)
        if state.get("unreadable"):
            raise ValueError("bot_state.json is unreadable. Set the Master Kill Switch again to repair it.")
        when = bot_guards.monthly_status(state)
        if not when["due"] and not force:
            days = when["days_since"]
            ago = "today" if days == 0 else f"{days} day{'' if days == 1 else 's'} ago"
            return {"status": "skipped",
                    "message": f"Already updated {ago} ({when['last']}). Next update is due {when['next']}."}
        job = _JOBS[_key(desk)] = {"status": "running", "done": 0, "total": 0, "step": "Starting", "message": ""}
    if background:
        threading.Thread(target=_run, args=(desk, job), daemon=True, name="monthly-update").start()
        return {"status": "running", "message": "Monthly update started."}
    _run(desk, job)
    return {"status": job["status"], "message": job["message"]}


def handle(desk, method, path, query, body):
    if not path.startswith("/api/guards/"):
        return None
    body = body or {}
    if method == "GET" and path == "/api/guards/status":
        return status(desk)
    if method == "POST" and path == "/api/guards/master-kill":
        on = body.get("enabled")
        if not isinstance(on, bool):
            raise ValueError("enabled must be true or false")
        if not on and body.get("confirmed") is not True:
            raise ValueError("Confirm first to turn the Master Kill Switch off.")
        canceled = desk.set_master_kill(on)
        note = "Master Kill Switch is OFF. New buys are allowed again."
        if on:
            note = "Master Kill Switch is ON. New buys stay halted until you turn it off. Open positions were kept."
            if canceled:
                note += f" Canceled {canceled} waiting entr{'y' if canceled == 1 else 'ies'}."
        return dict(status(desk), message=note, canceled=canceled)
    if method == "POST" and path == "/api/guards/monthly-update":
        result = trigger_monthly_update(desk, force=body.get("force") is True)
        return dict(status(desk), **result)
    return None
