"""AI desk service: /api/ai/*. Paper only.

Reads are served from a cache that one background worker fills, so GET and
batch calls never wait on quotes or training. Orders re-evaluate every gate
on fresh data and then hand off to desk.ai_buy().
"""

from __future__ import annotations

import json
import queue
import re
import threading
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from paper_trader import ai_backtest as BT
from paper_trader import ai_engine as E
from paper_trader import ai_features as F
from paper_trader import ai_telemetry as T
from paper_trader import alert_dispatcher, bot_guards, quotes, risk_manager, session_guard
from paper_trader.learn import closed_bars, desk_day
from paper_trader.zones import zone

FRAMES = ("39m", "78m", "195m", "1D", "1W")
LATCH_GATE = 65.0
REFRESH_OPEN_S = 60
REFRESH_CLOSED_S = 900
RETRY_S = 60
VIEW_TTL_S = 5
SCAN_TTL_S = 15
RETRAIN_HOURS = 24 * 7
MAX_QUEUE = 60
MAX_BATCH = 50
FRAMES_WAIT_S = 12

_SERVICES: dict = {}
_GUARD = threading.Lock()


def _symbol(raw) -> str:
    s = str(raw or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9^][A-Z0-9.^=\-]{0,19}", s):
        raise ValueError("A valid symbol is required")
    return s


def _asset(symbol):
    if quotes.crypto_symbol(symbol):
        return "crypto"
    try:
        from paper_trader.samples import market_row
        return str(market_row(symbol)["category"])
    except ValueError:
        return "equity"


def _bars(rows):
    return F.to_bars(rows)


def _write(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(path)


def _read(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _unread(symbol, why, state="UNREAD"):
    return E.AIDeskSignal(symbol, _asset(symbol), model_state=state, reason=why, rationale=[why]).to_dict()


# ---------------------------------------------------------------- data access (patched in tests)

def load_daily(symbol, refresh=False):
    """Return (bars, as_of)."""
    if session_guard.sample_clock_skipped():
        return list(quotes.load_bars(symbol)), int(time.time())
    payload = _fresh(quotes.fetch_frame(symbol, "1D", refresh=refresh))
    return _bars(payload["bars"]), int(payload.get("as_of") or 0)


def _fresh(payload):
    if payload.get("stale"):
        raise ValueError(payload.get("stale_reason") or "The quote feed is stale")
    return payload


def load_frame(symbol, frame):
    return _bars(_fresh(quotes.fetch_frame(symbol, frame))["bars"])


def load_chain(desk, symbol):
    try:
        return desk._live_option_chain(symbol)
    except Exception:
        return None


def account(desk):
    from paper_trader.journal import view_journal
    return view_journal(desk.journal)


def _quote_age(symbol, as_of, now):
    """Quote age for the 120-second check. Free futures quotes run about 10 minutes late,
    so they get the same 15-minute allowance the desk uses for paper buys."""
    if not as_of:
        return None
    age = now.timestamp() - as_of
    if session_guard.future_symbol(symbol):
        age = max(0.0, age - (15 * 60 - quotes.QUOTE_STALE_SEC))
    return age


def now_utc():
    return datetime.now(timezone.utc)


def closed_frame(bars, symbol, frame, now=None):
    """Drop a bar that may still be forming."""
    if not bars:
        return bars
    now = now or now_utc()
    crypto = quotes.crypto_symbol(symbol)
    if frame == "1D":
        return closed_bars(bars, symbol, now)
    local = now.astimezone(timezone.utc if crypto else zone("America/New_York"))
    last = date.fromisoformat(bars[-1].date[:10])
    if frame == "1W":
        return bars[:-1] if F._week(last.isoformat()) == F._week(local.date().isoformat()) or last > local.date() else bars
    # Intraday labels carry the last sub-bar's time, so the newest bar counts as
    # closed only once a full bucket has passed (or the cash session is over).
    stamp = datetime.strptime(bars[-1].date[:16], "%Y-%m-%d %H:%M")
    naive = local.replace(tzinfo=None)
    if _asset(symbol) in ("stock", "etf") and (last < local.date() or naive.hour >= 16):
        return bars
    return bars if naive - stamp >= timedelta(minutes=int(frame[:-1])) else bars[:-1]


class Service:
    def __init__(self, desk):
        self.desk = desk
        self.root = Path(desk.state_path).parent / "desk_state"
        self.models = self.root / "ai_models"
        self.audit = T.AuditLog(self.root / "logs" / "ai_decision_audit.jsonl")
        self.lock = threading.RLock()
        self.order_lock = threading.Lock()
        self.cache: dict = {}
        self.views: dict = {}
        self.engines: dict = {}
        self.frames: dict = {}
        self.frame_jobs: dict = {}
        self.frame_lock = threading.Lock()
        self.jobs: dict = {}
        self.pending: dict = {}
        self.auto = False
        self.halt_count = 0
        self.focus = ""
        self._shared: dict = {}
        self.q: queue.Queue = queue.Queue()
        self.worker = None

    # ------------------------------------------------------------ queue
    def _enqueue(self, kind, symbol, force=False):
        key = (kind, symbol)
        with self.lock:
            if key in self.pending:
                return True
            if len(self.pending) >= MAX_QUEUE:
                return False
            self.pending[key] = force
            if self.worker is None:
                self.worker = threading.Thread(target=self._loop, daemon=True, name="ai-desk")
                self.worker.start()
        self.q.put((kind, symbol, force))
        return True

    def _loop(self):
        while True:
            kind, symbol, force = self.q.get()
            try:
                if kind == "options":
                    self._refresh_options(symbol)
                else:
                    with self.lock:
                        force = force or bool(self.pending.get((kind, symbol)))
                    self.refresh(symbol, retrain=force)
            except Exception as exc:
                if kind == "signal":
                    self._store(symbol, _unread(symbol, f"AI read failed: {exc}"))
            finally:
                with self.lock:
                    self.pending.pop((kind, symbol), None)
                self.q.task_done()

    def drain(self):
        self.q.join()

    # ------------------------------------------------------------ state
    def engine(self, symbol):
        with self.lock:
            eng = self.engines.get(symbol)
            if eng is None:
                eng = self.engines[symbol] = E.MultiAssetAIDeskEngine(self.models, name=symbol, auto_fit=False)
            return eng

    def halted(self) -> bool:
        try:
            if bot_guards.master_kill_on(self.root.parent):
                return True
            return bool(self.desk.breaker().get("tripped")) or bool(
                risk_manager.kill_state(self.desk.kill_path, desk_day()).get("armed"))
        except Exception:
            return True

    def _memo(self, key, ttl, fn):
        hit = self._shared.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
        val = fn()
        self._shared[key] = (time.time(), val)
        return val

    def vix(self):
        def get():
            try:
                return closed_bars(load_daily("^VIX")[0], "^VIX", now_utc())
            except Exception:
                return []
        return self._memo("vix", 60, get)

    def tide(self):
        def get():
            board = {}
            for s in F.SCORECARD_INDEXES + F.SCORECARD_SECTORS:
                try:
                    board[s] = closed_bars(load_daily(s)[0], s, now_utc())
                except Exception:
                    continue
            return F.tide_read(board)
        return self._memo("tide", 900, get)

    def risk(self, symbol, bars):
        """Read-only mirror of the desk's buy checks. Returns (ok, reason, equity)."""
        try:
            view = self._memo("account", 15, lambda: account(self.desk))
            equity = float(view.get("equity") or 0)
            day = desk_day()
            start = float(self.desk.breaker().get("start_equity") or 0) or equity
            week = _read(Path(self.desk.week_path), {})
            week_start = float(week.get("start_equity") or 0) if week.get("week") == risk_manager.desk_week(day) else equity
            check = risk_manager.check_entry({
                "equity": equity, "day_start_equity": start, "week_start_equity": week_start,
                "price": float(bars[-1].close), "bars": bars, "trades": self.desk._risk_trades(view) if hasattr(self.desk, "_risk_trades") else list(view.get("trades") or []),
                "open_positions": 1 if float(view.get("shares") or 0) > 0 else 0,
                "live": False, "day": day, "kill_path": self.desk.kill_path})
            reasons = list(check.get("reasons") or [])
            if equity <= 0:
                reasons.append("Paper equity is unavailable")
            loss = risk_manager.load_loss_pct(self.desk.loss_path)
            if start > 0 and equity <= start * (1 - loss / 100):
                reasons.append(f"Quants daily loss stop is {loss:.1f}%")
            session = session_guard.paper_order_block(symbol, "market", after_hours=getattr(self.desk, "after_hours", False))
            if session:
                reasons.append(session)
            return not reasons, "; ".join(reasons), equity
        except Exception as exc:
            return False, f"Risk check unavailable: {exc}", 0.0

    # ------------------------------------------------------------ evaluation
    def _store(self, key, signal, preview=None, as_of=0):
        with self.lock:
            for old in [k for k in self.views if k[0] == key]:
                del self.views[old]
            self.cache[key] = {"signal": signal, "preview": preview, "at": time.time(), "as_of": as_of}
        return signal

    def _context(self, symbol, bars, as_of, **extra):
        now = now_utc()
        tide = self.tide()
        ok, why, equity = self.risk(symbol, bars)
        ctx = dict(breaker_tripped=self.halted(), vix_bars=self.vix(), require_vix=True,
                   in_cash_hours=quotes.cash_session_open(now), quote_age_s=_quote_age(symbol, as_of, now),
                   tide_ok=bool(tide["ready"] and not tide["on"]), risk_ok=ok, equity=equity, **extra)
        return ctx, tide, why

    def refresh(self, symbol, retrain=False, fresh=False):
        eng = self.engine(symbol)
        try:
            raw, as_of = load_daily(symbol, refresh=fresh)
        except Exception as exc:
            return self._store(symbol, _unread(symbol, f"Quotes unavailable: {exc}"))
        bars = closed_bars(raw, symbol, now_utc())
        asset = _asset(symbol)
        if len(bars) < E.MIN_BARS:
            return self._store(symbol, _unread(symbol, f"Need {E.MIN_BARS} closed bars, got {len(bars)}"))
        vix = self.vix()
        if len(vix) < 2:
            return self._store(symbol, _unread(symbol, "^VIX is missing"))
        age = self._age(eng)
        if retrain or not eng.trained or (age is not None and age > RETRAIN_HOURS and not fresh):
            with self.lock:
                self.pending[("signal", symbol)] = True
            res = eng.fit_walk_forward(bars, vix_bars=vix, asset_class=asset)
            with self.lock:
                if fresh:
                    self.pending.pop(("signal", symbol), None)
            if res["status"] != "TRAINED" and not eng.trained:
                return self._store(symbol, _unread(symbol, res["detail"], "UNTRAINED"))
            if res["status"] == "TRAINED":
                self._merge_history(symbol, eng.model["history"])
        ctx, tide, why = self._context(symbol, bars, as_of)
        sig = eng.evaluate_symbol(symbol, asset, bars, True, **ctx)
        if sig.status == "LOCKED":
            if not ctx["tide_ok"]:
                sig.rationale.append(tide["why"])
            if why:
                sig.rationale.append(why)
        out = sig.to_dict()
        preview = None
        if len(raw) > len(bars) and sig.status == "LOCKED":
            p = eng.evaluate_symbol(symbol, asset, raw, False, **ctx)
            preview = p.to_dict() if p.status == "FORMING_PREVIEW" else None
        self._store(symbol, out, preview, as_of)
        if out["status"] == "LOCKED":
            self._record(out)
        return out

    def _refresh_options(self, symbol):
        key = symbol + "|options"
        chain = load_chain(self.desk, symbol)
        if not chain or not chain.get("ok") or not chain.get("contracts"):
            return self._store(key, _unread(symbol, "Schwab option chain is missing"))
        base = self.refresh(symbol)
        if base["status"] != "LOCKED":
            return self._store(key, base)
        raw, as_of = load_daily(symbol)
        bars = closed_bars(raw, symbol, now_utc())
        ctx, _, _ = self._context(symbol, bars, as_of, options_read=True, schwab_chain=chain)
        return self._store(key, self.engine(symbol).evaluate_symbol(symbol, _asset(symbol), bars, True, **ctx).to_dict(), as_of=as_of)

    @staticmethod
    def _age(eng):
        if not eng.trained:
            return None
        return (datetime.now(timezone.utc) - datetime.fromisoformat(eng.model["trained_at"])).total_seconds() / 3600

    # ------------------------------------------------------------ history & alerts
    def _hist_path(self, symbol):
        return self.models / "history" / f"{self.engine(symbol).name}.json"

    def history(self, symbol):
        return _read(self._hist_path(symbol), [])

    def _merge_history(self, symbol, rows):
        """Append-only: a stored date is never rewritten."""
        with self.lock:
            have = self.history(symbol)
            last = have[-1]["date"] if have else ""
            new = [r for r in rows if r["date"] > last]
            if new:
                _write(self._hist_path(symbol), (have + new)[-1500:])
            return have, new

    def _record(self, sig):
        symbol = sig["symbol"]
        row = {"date": sig["bar_date"], "regime": sig["hmm_regime"], "prob": sig["gbm_win_prob"],
               "meta": sig["meta_pass"], "fire": sig["edge_fire"]}
        have, new = self._merge_history(symbol, [row])
        mark_path = self.models / "marks.json"
        with self.lock:
            marks = _read(mark_path, {})
            mark = marks.get(symbol, {})
            stamp = [sig["bar_date"], sig["model_version"], sig["gates"]]
            if mark.get("stamp") == stamp:
                return
            drift = sig["model_state"] == "SHADOW_ADVISORY_ONLY"
            prev = mark.get("regime") or (have[-1]["regime"] if have and new else None)
            marks[symbol] = {"stamp": stamp, "regime": sig["hmm_regime"], "drift": drift}
            _write(mark_path, marks)
        self.audit.append(sig)
        if prev and prev != sig["hmm_regime"]:
            alert_dispatcher.enqueue("ai_regime", {
                "title": f"AI regime shift: {symbol}", "symbol": symbol, "price": sig["close"],
                "text": f"{symbol} moved from {prev} to {sig['hmm_regime']} on {sig['bar_date']}.",
                "tone": "risk" if sig["hmm_regime"] == E.BEAR else "prespike"})
        if drift and not mark.get("drift"):
            alert_dispatcher.enqueue("ai_drift", {
                "title": f"AI drift: {symbol}", "symbol": symbol, "price": sig["close"], "tone": "risk",
                "text": f"Feature PSI {sig['psi']:.2f} is above {T.PSI_LIMIT}. {symbol} AI is advisory only until retrained."})

    # ------------------------------------------------------------ reads
    def _live_view(self, entry):
        """Apply checks that can change after the cached read."""
        sig = dict(entry["signal"])
        if sig["status"] != "LOCKED":
            return sig
        now = now_utc()
        if quotes.cash_session_open(now) and (_quote_age(sig["symbol"], entry["as_of"], now) or 0) > quotes.QUOTE_STALE_SEC:
            return _unread(sig["symbol"], "Quote is older than 120 seconds during cash hours")
        if self.halted():
            sig.update(gates={**sig["gates"], "breaker": False}, consensus=False, ppo_size_multiplier=0.0,
                       recommended_shares=0.0, reason="Blocked: breaker")
        return sig

    def _halt_mark(self):
        """Changes whenever a breaker or kill file changes, so a cached view cannot hide a halt."""
        mark = [self.halt_count, getattr(self.desk, "tripped", None)]
        for path in (getattr(self.desk, "breaker_path", None), getattr(self.desk, "kill_path", None),
                     self.root / "bot_state.json"):
            try:
                st = path.stat() if path is not None else None
            except OSError:
                st = None
            mark.append((st.st_mtime_ns, st.st_size) if st else None)
        return tuple(mark)

    def _view(self, key, entry, ttl, mark):
        slot = (key, entry["signal"].get("bar_date"))
        now = time.monotonic()
        with self.lock:
            hit = self.views.get(slot)
        if hit and hit["entry"] is entry and hit["mark"] == mark and now - hit["at"] < ttl:
            return dict(hit["view"])
        view = self._live_view(entry)
        with self.lock:
            self.views[slot] = {"entry": entry, "mark": mark, "at": now, "view": view}
        return dict(view)

    def get(self, symbol, options=False, ttl=VIEW_TTL_S, mark=None):
        key = symbol + "|options" if options else symbol
        kind = "options" if options else "signal"
        with self.lock:
            entry = self.cache.get(key)
            busy = (kind, symbol) in self.pending
            training = self.pending.get(("signal", symbol))
        is_open = quotes.cash_session_open(now_utc())
        ttl = REFRESH_OPEN_S if is_open else REFRESH_CLOSED_S
        if entry and entry["signal"]["status"] != "LOCKED":
            ttl = RETRY_S
        if not busy and (entry is None or time.time() - entry["at"] > ttl):
            if not self._enqueue(kind, symbol) and entry is None:
                return _unread(symbol, "AI queue is full; try again shortly")
            busy = True
        if entry is not None and busy and is_open and entry["signal"]["status"] == "LOCKED" \
                and (_quote_age(symbol, entry["as_of"], now_utc()) or 0) > quotes.QUOTE_STALE_SEC:
            return _unread(symbol, "Refreshing the quote", "TRAINING")
        if entry is None or (training and entry["signal"]["status"] != "LOCKED"):
            return _unread(symbol, "AI read is being prepared", "TRAINING" if busy else "UNREAD")
        return self._view(key, entry, ttl, self._halt_mark() if mark is None else mark)

    def status(self, symbol):
        self.focus = symbol
        sig = self.get(symbol)
        eng = self.engine(symbol)
        h = eng.model["health"] if eng.trained else {}
        with self.lock:
            entry = self.cache.get(symbol) or {}
            training = bool(self.pending.get(("signal", symbol)))
        age = self._age(eng)
        return {"symbol": symbol, "signal": sig, "model_state": "TRAINING" if training else sig["model_state"],
                "ai_auto": self.auto_on(),
                "health": {"age_hours": None if age is None else round(age, 2),
                           "trained_at": eng.model["trained_at"] if eng.trained else None,
                           "wf_accuracy": h.get("wf_accuracy"), "wf_auc": h.get("wf_auc"), "base_rate": h.get("base_rate"),
                           "psi": sig.get("psi"), "latency_ms": sig.get("latency_ms"), "samples": h.get("samples"),
                           "backends": h.get("backends", {}), "features_kept": h.get("features_kept", []),
                           "features_pruned": h.get("features_pruned", [])},
                "preview": entry.get("preview") if sig["status"] == "LOCKED" else None}

    def retrain(self, symbol):
        """Queue a retrain, upgrading a plain refresh that is still waiting."""
        with self.lock:
            if ("signal", symbol) in self.pending:
                self.pending[("signal", symbol)] = True
                return True
            return self._enqueue("signal", symbol, force=True)

    def train(self, symbol):
        with self.lock:
            if ("signal", symbol) in self.pending:
                return {"ok": True, "model_state": "TRAINING", "detail": f"{symbol} is already queued"}
        if not self._enqueue("signal", symbol, force=True):
            return {"ok": False, "model_state": "UNREAD", "detail": "AI queue is full"}
        return {"ok": True, "model_state": "TRAINING", "detail": f"Training {symbol} in the background"}

    # ------------------------------------------------------------ frames
    def get_frames(self, symbol):
        hit = self.frames.get(symbol)
        if hit is None or time.time() - hit[0] > 600:
            with self.lock:
                done = self.frame_jobs.get(symbol)
                if done is None:
                    done = self.frame_jobs[symbol] = threading.Event()
                    threading.Thread(target=self._frames_job, args=(symbol, done), daemon=True, name="ai-frames").start()
            if hit is None:
                done.wait(FRAMES_WAIT_S)  # clients cache this answer for minutes
                hit = self.frames.get(symbol)
        if hit is None:
            return {"symbol": symbol, "rows": [{"frame": f, "lstm_seq_score": None, "status": "TRAINING",
                                                "reason": "Preparing"} for f in FRAMES]}
        return {"symbol": symbol, "rows": hit[1]}

    def _frames_job(self, symbol, done):
        try:
            with self.frame_lock:
                self._build_frames(symbol)
        finally:
            with self.lock:
                self.frame_jobs.pop(symbol, None)
            done.set()

    def _build_frames(self, symbol):
        rows = []
        for f in FRAMES:
            row = {"frame": f, "lstm_seq_score": None, "status": "UNREAD", "reason": ""}
            try:
                score = self._frame_score(symbol, f)
                row.update(lstm_seq_score=round(score * 100, 2), status="LOCKED")
            except Exception as exc:
                row["reason"] = str(exc) or "Unavailable"
            rows.append(row)
        self.frames[symbol] = (time.time(), rows)

    def _frame_score(self, symbol, frame):
        raw = load_daily(symbol)[0] if frame == "1D" else load_frame(symbol, frame)
        bars = closed_frame(raw, symbol, frame)[-800:]
        if len(bars) < E.MIN_BARS:
            raise ValueError(f"Need {E.MIN_BARS} closed bars, got {len(bars)}")
        bad = F.bad_bars(bars)
        if bad:
            raise ValueError(bad)
        t = F.Table(bars, None, E.periods_for(_asset(symbol), frame))
        eng = self.engine(symbol)
        model = eng.model.get("lstm") if frame == "1D" and eng.trained else None
        if model is None:
            path = self.models / "frames" / f"{eng.name}_{frame}.json"
            saved = _read(path, {})
            if saved.get("schema_hash") == E.SCHEMA_HASH and time.time() - saved.get("at", 0) < 86400:
                model = saved["model"]
            else:
                model = E.fit_sequence(t, epochs=4, samples=120)
                if model is None:
                    raise ValueError("Not enough usable sequences")
                _write(path, {"schema_hash": E.SCHEMA_HASH, "at": time.time(), "model": model})
        score = E.sequence_score(model, t)
        if score is None:
            raise ValueError("Latest sequence is incomplete")
        return score

    # ------------------------------------------------------------ backtests
    def start_backtest(self, body):
        if str(body.get("preset") or "").lower() == "xrp":
            symbol, start, end = BT.XRP_PRESET
        else:
            symbol = _symbol(body.get("symbol"))
            start, end = body.get("start") or None, body.get("end") or None
            for d in (start, end):
                if d is not None:
                    date.fromisoformat(str(d))
            if start and end and start >= end:
                raise ValueError("start must be before end")
        with self.lock:
            for jid, job in self.jobs.items():
                if job["status"] == "running":
                    if job["args"] == (symbol, start, end):
                        return {"job": jid, "status": "running"}
                    raise ValueError("Another AI backtest is running")
            for old in list(self.jobs)[:-4]:
                del self.jobs[old]
            jid = uuid.uuid4().hex[:12]
            job = self.jobs[jid] = {"status": "running", "progress": 0.0, "report": None, "error": None,
                                    "args": (symbol, start, end)}

        def run():
            try:
                rep = BT.run_for_symbol(symbol, start, end, progress=lambda x: job.update(progress=round(x, 3)))
                job.update(status="done", progress=1.0, report=rep)
            except Exception as exc:
                job.update(status="error", error=str(exc) or exc.__class__.__name__)

        threading.Thread(target=run, daemon=True, name="ai-backtest").start()
        return {"job": jid, "status": "running"}

    def backtest(self, jid):
        job = self.jobs.get(jid)
        if job is None:
            return {"status": "error", "progress": 0.0, "report": None, "error": "Unknown backtest job"}
        return {k: job[k] for k in ("status", "progress", "report", "error")}

    # ------------------------------------------------------------ auto & orders
    def auto_on(self):
        if self.auto and self.halted():
            self.auto = False
        return self.auto

    def set_auto(self, body):
        """In-memory switch. The desk UI still asks Yes for every buy it proposes."""
        if body.get("enabled") is not True:
            self.auto = False
            return {"ai_auto": False}
        if body.get("confirmed") is not True:
            raise ValueError("Confirm first to turn on AI Auto")
        if self.halted():
            raise ValueError("The circuit breaker or kill switch is on")
        self.auto = True
        return {"ai_auto": True}

    def order(self, body):
        symbol = _symbol(body.get("symbol"))
        mode = body.get("mode") or "consensus"
        if mode not in ("consensus", "latch"):
            raise ValueError("mode must be consensus or latch")
        if body.get("confirmed") is not True:
            raise ValueError("Confirm first. Every paper buy needs the second warning.")

        def refuse(why, sig=None, logged=False):
            self.audit.refuse({**(sig or {"status": "REFUSED", "ppo_size_multiplier": 0.0}), "symbol": symbol,
                               "reason": why[:240], "side": "buy", "source": "ai"})
            if not logged and hasattr(self.desk, "_refuse"):
                self.desk._refuse("buy", why, "ai", symbol=symbol)
            return {"ok": False, "error": why, "detail": why, "signal": sig, "paper_only": True}

        if not self.order_lock.acquire(blocking=False):
            return refuse("Another AI order is in progress")
        try:
            halts = self.halt_count
            if self.halted():
                return refuse("The circuit breaker or kill switch is on")
            buy = getattr(self.desk, "ai_buy", None)
            if not callable(buy):
                return refuse("AI paper execution is not available on this desk")
            if not self.engine(symbol).trained:
                return refuse(f"{symbol} has no trained model")
            self._shared.clear()
            sig = self.refresh(symbol, fresh=True)
            if sig["status"] != "LOCKED" or not sig["is_closed_bar"]:
                return refuse(sig["reason"] or "AI is unread", sig)
            if sig["model_state"] != "READY":
                return refuse(f"Model state is {sig['model_state']}", sig)
            failed = [g for g in E.GATES if sig["gates"].get(g) is not True]
            if failed or not sig["consensus"]:
                return refuse("Blocked by: " + ", ".join(failed or ["consensus"]), sig)
            if mode == "latch" and not (sig["edge_fire"] and sig["hmm_regime"] == E.BULL
                                        and sig["gbm_win_prob"] >= LATCH_GATE and sig["meta_pass"]):
                return refuse(f"Latch needs Edge Fire, BULL_TREND, GBM >= {LATCH_GATE:.0f} and meta PASS", sig)
            if not sig["ppo_size_multiplier"] > 0:
                return refuse("PPO size is zero", sig)
            if self.halt_count != halts or self.halted():
                return refuse("AI was halted", sig)
            reason = f"AI {mode}: {sig['hmm_regime']} GBM {sig['gbm_win_prob']:.0f}% meta {sig['meta_confidence']:.0f}%"
            self.audit.append({**sig, "reason": reason}, event="order")
            try:
                result = buy(symbol, sig["ppo_size_multiplier"], sig["ppo_stop_atr_mult"], sig["ppo_target_atr_mult"], reason)
            except ValueError as exc:
                return refuse(str(exc), sig, logged=hasattr(self.desk, "_refuse"))
            self._shared.pop("account", None)
            ok = not (isinstance(result, dict) and (result.get("ok") is False or result.get("error")))
            return {"ok": ok, "detail": reason if ok else str(result.get("error") or result.get("detail") or "Refused"),
                    "result": result, "signal": sig, "paper_only": True}
        finally:
            self.order_lock.release()


def service(desk) -> Service:
    key = str(Path(desk.state_path).resolve())
    with _GUARD:
        svc = _SERVICES.get(key)
        if svc is None or svc.desk is not desk:
            svc = _SERVICES[key] = Service(desk)
        return svc


# ---------------------------------------------------------------- coordinator hooks

def cached(desk, symbol):
    svc = service(desk)
    entry = svc.cache.get(str(symbol or "").upper())
    return dict(entry["signal"]) if entry else None


def fill_stamp(desk, symbol) -> dict:
    sig = cached(desk, symbol) or {}
    if sig.get("status") != "LOCKED":
        sig = {}
    return {"hmm_regime": sig.get("hmm_regime"), "gbm_win_prob": sig.get("gbm_win_prob"),
            "meta_confidence": sig.get("meta_confidence"), "ppo_size_mult": sig.get("ppo_size_multiplier"),
            "feature_hash": sig.get("feature_hash")}


def on_halt(desk) -> str:
    svc = service(desk)
    svc.auto = False
    svc.halt_count += 1
    for s in (getattr(getattr(desk, "journal", None), "symbol", ""), svc.focus, "SPY"):
        sig = cached(desk, s) if s else None
        if sig and sig.get("status") == "LOCKED":
            return sig["hmm_regime"]
    return "UNREAD"


def handle(desk, method, path, query, body):
    if not path.startswith("/api/ai/"):
        return None
    query, body = query or {}, body or {}
    svc = service(desk)
    route = (method, path[len("/api/ai/"):])

    def sym():
        return _symbol(query.get("symbol") or getattr(getattr(desk, "journal", None), "symbol", ""))

    def is_opt(src):
        return str(src.get("asset_class") or src.get("asset") or "").lower() in ("option", "options") or \
            str(src.get("options") or "").lower() in ("1", "true")

    if route == ("GET", "status"):
        return svc.status(sym())
    if route == ("GET", "signal"):
        return svc.get(sym(), is_opt(query))
    if route == ("POST", "batch"):
        names = body.get("symbols")
        if not isinstance(names, list):
            raise ValueError("symbols must be a list")
        out, mark = {}, svc._halt_mark()
        for n in names[:MAX_BATCH]:
            try:
                s = _symbol(n)
            except ValueError:
                continue
            out[s] = svc.get(s, is_opt(body), SCAN_TTL_S, mark)
        return {"signals": out}
    if route == ("POST", "train"):
        return svc.train(_symbol(body.get("symbol")))
    if route == ("GET", "history"):
        s = sym()
        return {"symbol": s, "rows": svc.history(s)}
    if route == ("GET", "frames"):
        return svc.get_frames(sym())
    if route == ("POST", "backtest"):
        return svc.start_backtest(body)
    if route == ("GET", "backtest"):
        return svc.backtest(str(query.get("job") or ""))
    if route == ("GET", "backtest/saved"):
        try:
            return BT.load_saved()
        except (OSError, ValueError):
            raise ValueError("No saved AI audit report") from None
    if route == ("POST", "auto"):
        return svc.set_auto(body)
    if route == ("POST", "order"):
        return svc.order(body)
    return None
