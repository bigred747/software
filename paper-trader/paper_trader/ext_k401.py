"""Long-Term & Dividend Master Watchlist for Tools -> Master 401k. Watch only; no orders."""

from __future__ import annotations

import json
import math
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date
from pathlib import Path

from paper_trader import alert_dispatcher, k401_data, learn

_ROWS = [
    ["VOO", "Vanguard S&P 500 ETF", "core", 0.03, 1.2, "Quarterly", "Core U.S. large-cap benchmark"],
    ["VTI", "Vanguard Total Stock Market ETF", "core", 0.03, 1.2, "Quarterly", "Total U.S. market (large/mid/small cap)"],
    ["VXUS", "Vanguard Total International Stock ETF", "core", 0.05, 2.9, "Quarterly", "Global diversification outside U.S."],
    ["BND", "Vanguard Total Bond Market ETF", "core", 0.03, 4.3, "Monthly", "Investment-grade bond stability anchor"],
    ["QQQM", "Invesco NASDAQ 100 ETF", "growth", 0.15, 0.5, "Quarterly", "Lower-fee Nasdaq 100 tech & innovation growth"],
    ["SCHG", "Schwab U.S. Large-Cap Growth ETF", "growth", 0.04, 0.4, "Quarterly", "Ultra-low-cost broad U.S. growth"],
    ["SCHA", "Schwab U.S. Small-Cap ETF", "growth", 0.03, 1.3, "Quarterly", "U.S. small-cap long-term upside"],
    ["SCHD", "Schwab U.S. Dividend Equity ETF", "divgrowth", 0.06, 3.5, "Quarterly", "Quality cash-flow & dividend growth screen"],
    ["VIG", "Vanguard Dividend Appreciation ETF", "divgrowth", 0.05, 1.7, "Quarterly", "Companies with 10+ consecutive years of dividend hikes"],
    ["DGRO", "iShares Core Dividend Growth ETF", "divgrowth", 0.08, 2.2, "Quarterly", "Broad 5+ year dividend growers with payout ratio filter"],
    ["VYM", "Vanguard High Dividend Yield ETF", "highyield", 0.06, 2.8, "Quarterly", "500+ U.S. above-average dividend payers"],
    ["VYMI", "Vanguard International High Dividend Yield ETF", "highyield", 0.17, 4.4, "Quarterly", "High-yield developed & emerging international stocks"],
    ["JEPI", "JPMorgan Equity Premium Income ETF", "income", 0.35, 7.5, "Monthly", "S&P 500 defensive stocks + covered calls (shelters ordinary-income payouts in 401k)"],
    ["JEPQ", "JPMorgan Nasdaq Equity Premium Income ETF", "income", 0.35, 9.5, "Monthly", "Nasdaq 100 + covered calls (best held in tax-deferred 401k/IRA)"],
]
SHELTERED = {"JEPI", "JEPQ", "BND"}
ETFS = [
    {"ticker": t, "name": n, "category": c, "expense": e, "ref_yield": y, "ref_freq": f, "note": note, "sheltered": t in SHELTERED}
    for t, n, c, e, y, f, note in _ROWS
]
TICKERS = [row["ticker"] for row in ETFS]
CATEGORIES = ("all", "core", "growth", "divgrowth", "highyield", "income")
OVERLAPS = [
    ("VOO", "VTI", "~85% overlap by weight"),
    ("VIG", "DGRO", "~70% overlap by weight"),
    ("QQQM", "SCHG", "high overlap in mega-cap growth"),
    ("VXUS", "VYMI", "VXUS already holds most VYMI names"),
]
DIP_REARM_PCT = 4.0
CROSS_COOLDOWN = 30 * 86400
EX_REMIND_DAYS = 3
REFRESH_OPEN = 15 * 60
REFRESH_CLOSED = 60 * 60
MIN_REFRESH = 60
DEFAULTS = {"amount": 10000.0, "monthly": 500.0, "years": 20.0, "growth": 5.0}
RANGES = {"amount": (0, 100_000_000), "monthly": (0, 1_000_000), "years": (1, 60), "growth": (-10, 20)}

_LOCK = threading.RLock()
_RUNNING: set[str] = set()
_TRIED: dict[str, float] = {}


def _folder(desk) -> Path:
    return Path(desk.state_path).parent / "desk_state"


def _read(path: Path) -> dict:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return raw if isinstance(raw, dict) else {}


def load(desk) -> dict:
    raw = _read(_folder(desk) / "k401_master.json")
    paused = [t for t in raw.get("paused") or [] if t in TICKERS]
    proj = dict(DEFAULTS)
    for key, (low, high) in RANGES.items():
        value = (raw.get("projection") or {}).get(key)
        if isinstance(value, (int, float)) and low <= value <= high:
            proj[key] = float(value)
    return {
        "paused": paused,
        "drip_off": [t for t in raw.get("drip_off") or [] if t in TICKERS],
        "filter": raw.get("filter") if raw.get("filter") in CATEGORIES else "all",
        "banner_dismissed": bool(raw.get("banner_dismissed")),
        "alerts_on": raw.get("alerts_on", True) is not False,
        "projection": proj,
        "market": raw.get("market") or {},
        "refreshed": raw.get("refreshed") or 0,
        "synced": raw.get("synced") or 0,
        "sent": raw.get("sent") or {},
        "side": raw.get("side") or {},
        "log": raw.get("log") or [],
    }


def save(desk, state: dict) -> None:
    learn._store(_folder(desk) / "k401_master.json", state)


def active(state: dict) -> list[str]:
    return [t for t in TICKERS if t not in state["paused"]]


def overlaps(state: dict) -> list[dict]:
    on = set(active(state))
    return [{"a": a, "b": b, "detail": d} for a, b, d in OVERLAPS if a in on and b in on]


def sync(desk, state: dict) -> list[str]:
    symbols = active(state)
    state["synced"] = int(time.time())
    learn._store(_folder(desk) / "k401_watch.json", {"symbols": symbols, "synced": state["synced"]})
    return symbols


def evaluate_alerts(state: dict, today: date, now: float) -> list[dict]:
    """Return new alerts and record them in state so each fires once."""
    if not state["alerts_on"]:
        return []
    sent, side = state["sent"], state["side"]
    found: list[dict] = []

    def add(kind, key, symbol, text, price=None):
        sent[key] = int(now)
        found.append({"kind": kind, "symbol": symbol, "text": text, "price": price, "at": int(now)})

    for t in active(state):
        row = state["market"].get(t) or {}
        if row.get("stale") or not row.get("price"):
            continue
        price = row["price"]
        drop = row.get("from_high_pct")
        key = f"dip:{t}"
        if drop is not None:
            if drop <= -k401_data.DIP_PCT and key not in sent:
                add("dip", key, t, f"{t} is {abs(drop):.1f}% below its 52-week high (${price:,.2f})", price)
            elif drop > -DIP_REARM_PCT:
                sent.pop(key, None)
        vs = row.get("vs_sma_pct")
        if vs is not None:
            now_side = "below" if vs < 0 else "above"
            crossed = now_side == "below" and (row.get("cross_date") or side.get(t) == "above")
            key = f"cross:{t}"
            if crossed and now - sent.get(key, 0) >= CROSS_COOLDOWN:
                add("cross", key, t, f"{t} crossed below its 200-day SMA (${row['sma200']:,.2f})", price)
            side[t] = now_side
        if row.get("next_ex"):
            days = (date.fromisoformat(row["next_ex"]) - today).days
            key = f"ex:{t}:{row['next_ex']}"
            if 0 < days <= EX_REMIND_DAYS and key not in sent:
                add("exdiv", key, t, f"{t} goes ex-dividend on {row['next_ex']} (in {days} day{'s' if days > 1 else ''})", price)
    for key in [k for k in sent if k.startswith("ex:") and k.rsplit(":", 1)[1] < today.isoformat()]:
        del sent[key]
    live = set()
    for pair in overlaps(state):
        key = f"overlap:{pair['a']}+{pair['b']}"
        live.add(key)
        if key not in sent:
            add("overlap", key, pair["a"], f"{pair['a']} + {pair['b']}: {pair['detail']}")
    for key in [k for k in sent if k.startswith("overlap:") and k not in live]:
        del sent[key]
    state["log"] = (state["log"] + found)[-30:]
    return found


_TITLES = {
    "dip": ("401k ETF dip watch", "prespike"),
    "cross": ("401k ETF crossed below 200-day SMA", "risk"),
    "exdiv": ("401k ETF ex-dividend reminder", "buy"),
    "overlap": ("401k ETF overlap guardrail", "prespike"),
}


def dispatch(found: list[dict]) -> None:
    """One message per alert kind, so a first run does not flood a channel."""
    for kind, (title, tone) in _TITLES.items():
        group = [a for a in found if a["kind"] == kind]
        if not group:
            continue
        text = "; ".join(a["text"] for a in group) + ". Watch only, no order placed."
        alert_dispatcher.enqueue(f"k401_{kind}", {
            "title": title, "text": text, "tone": tone,
            "symbol": group[0]["symbol"] if len(group) == 1 else "",
            "price": group[0]["price"] if len(group) == 1 else None,
        })


def refresh(desk) -> list[dict]:
    with _LOCK:
        symbols = active(load(desk))
    rows: dict[str, dict] = {}
    if symbols:
        schwab = k401_data.fetch_schwab(symbols)
        with ThreadPoolExecutor(max_workers=3) as pool:
            rows = dict(zip(symbols, pool.map(lambda t: k401_data.read_symbol(t, schwab.get(t)), symbols)))
    now = time.time()
    with _LOCK:
        state = load(desk)
        for t, row in rows.items():
            old = state["market"].get(t)
            if not row.get("price") and old and old.get("price"):
                state["market"][t] = dict(old, stale=True)
            else:
                state["market"][t] = dict(row, stale=False, fetched=int(now))
        if any(r.get("price") for r in rows.values()):
            state["refreshed"] = int(now)
        found = evaluate_alerts(state, k401_data.today_ny(), now)
        save(desk, state)
    dispatch(found)
    return found


def refresh_soon(desk, force: bool = False) -> None:
    key = str(_folder(desk))
    with _LOCK:
        if key in _RUNNING or (not force and time.time() - _TRIED.get(key, 0) < MIN_REFRESH):
            return
        _RUNNING.add(key)
        _TRIED[key] = time.time()

    def run():
        try:
            refresh(desk)
        except Exception as exc:
            print(f"401k watchlist refresh failed: {exc}", flush=True)
        finally:
            with _LOCK:
                _RUNNING.discard(key)

    threading.Thread(target=run, name="k401-refresh", daemon=True).start()


def _interval() -> int:
    from paper_trader import quotes

    return REFRESH_OPEN if quotes.cash_session_open() else REFRESH_CLOSED


def view(desk, state: dict) -> dict:
    learn_path = Path(getattr(desk, "learn_path", Path(desk.state_path).with_name("learn_state.json")))
    try:
        book = learn._load(learn_path).get("symbols") or {}
        running = learn.learner_healthy(learn_path)
    except Exception:
        book, running = {}, False
    bot = list(learn.read_addon_watch(learn_path.with_name("learn_watch.json")))
    today = k401_data.today_ny().isoformat()
    market = {}
    for t, row in state["market"].items():
        row = dict(row)
        if row.get("next_ex") and row["next_ex"] <= today:
            row["last_ex"], row["next_ex"] = row["next_ex"], None
        market[t] = row
    return {
        "ok": True, "paper_only": True, "live_locked": True, "etfs": ETFS,
        **{k: state[k] for k in ("paused", "drip_off", "filter", "banner_dismissed", "alerts_on", "projection", "refreshed", "synced")},
        "market": market, "overlaps": overlaps(state), "alerts": state["log"][-10:][::-1],
        "refreshing": str(_folder(desk)) in _RUNNING,
        "bot": {"symbols": bot, "running": running, "scored": {t: (book.get(t) or {}).get("rule") for t in bot if t in book}},
    }


def _flag(body: dict, key: str) -> bool:
    if not isinstance(body.get(key), bool):
        raise ValueError(f"{key} must be true or false")
    return body[key]


def _toggle(items: list[str], tickers: list[str], include: bool) -> list[str]:
    chosen = set(items) | set(tickers) if include else set(items) - set(tickers)
    return [t for t in TICKERS if t in chosen]


def update(desk, state: dict, body: dict) -> bool:
    """Apply a settings change. Returns True when a ticker was newly enabled."""
    before = set(active(state))
    ticker = body.get("ticker")
    if ("watch" in body or ("drip" in body and ticker is not None)) and ticker not in TICKERS:
        raise ValueError("Unknown watchlist ticker")
    if "watch" in body:
        state["paused"] = _toggle(state["paused"], [ticker], not _flag(body, "watch"))
    if "drip" in body:
        state["drip_off"] = _toggle(state["drip_off"], [ticker] if ticker is not None else TICKERS, not _flag(body, "drip"))
    for key in ("banner_dismissed", "alerts_on"):
        if key in body:
            state[key] = _flag(body, key)
    if "filter" in body:
        if body["filter"] not in CATEGORIES:
            raise ValueError("Unknown filter")
        state["filter"] = body["filter"]
    if "projection" in body:
        if not isinstance(body["projection"], dict):
            raise ValueError("projection must be an object")
        for key, value in body["projection"].items():
            if key not in RANGES or isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError("Invalid projection value")
            low, high = RANGES[key]
            if not low <= value <= high:
                raise ValueError(f"{key} must be between {low:,} and {high:,}")
            state["projection"][key] = float(value)
    if set(active(state)) != before:
        sync(desk, state)
    return bool(set(active(state)) - before)


def handle(desk, method, path, query, body):
    if path != "/api/k401-watch" and not path.startswith("/api/k401-watch/"):
        return None
    action = path[len("/api/k401-watch"):].strip("/")
    found: list[dict] = []
    with _LOCK:
        state = load(desk)
        if method == "GET" and not action:
            if not state["synced"]:
                sync(desk, state)
                save(desk, state)
            if active(state) and time.time() - state["refreshed"] > _interval():
                refresh_soon(desk)
            return view(desk, state)
        if method != "POST":
            return None
        if action == "update":
            woke = update(desk, state, body or {})
            if "watch" in body or "alerts_on" in body:
                found = evaluate_alerts(state, k401_data.today_ny(), time.time())
            if woke and any(time.time() - (state["market"].get(t) or {}).get("fetched", 0) > _interval() for t in active(state)):
                refresh_soon(desk, force=True)
        elif action == "sync":
            sync(desk, state)
        elif action == "reset":
            state.update(paused=[], drip_off=[], filter="all")
            sync(desk, state)
            refresh_soon(desk)
        elif action == "refresh":
            refresh_soon(desk)
            return view(desk, state)
        else:
            return None
        save(desk, state)
        answer = view(desk, state)
    dispatch(found)
    return answer


def start(desk) -> None:
    with _LOCK:
        state = load(desk)
        sync(desk, state)
        save(desk, state)

    def loop():
        time.sleep(20)
        while True:
            refresh_soon(desk)
            time.sleep(_interval())

    threading.Thread(target=loop, name="k401-watch", daemon=True).start()
