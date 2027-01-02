"""Execution rails shared by paper and live orders.

Holds the daily idempotency keys, the separate refused log, the live order
ledger, whole-unit sizing, OCC symbols, and the pre-trade checks.
"""

from __future__ import annotations

import json
import math
import os
import re
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from paper_trader import market_calendar
from paper_trader.zones import zone

ROOT = Path(__file__).resolve().parents[1]
BLOCKING = {"SUBMITTED", "WORKING", "FILLED", "UNKNOWN"}
DEFAULTS = {
    "TRADING_MODE": "PAPER",
    "MAX_SINGLE_TRADE_USD": "2500",
    "MAX_OPEN_POSITIONS": "5",
    "MAX_DAILY_LOSS_USD": "1000",
    "MAX_QUOTE_AGE_SEC": "5",
    "MAX_OPTION_SPREAD_PCT": "12",
    "OPEN_BUFFER_MIN": "5",
    "CLOSE_BUFFER_MIN": "5",
    "WHOLE_UNITS": "1",
    "LIVE_OPTIONS": "0",
}
MAX_BROKER_ERRORS = 3
EXPIRY_CLOSE_MIN = 30
LOSS_STREAK_COOLDOWN_DAYS = 7
_LOCK = threading.RLock()


def setting(name: str) -> str:
    """Process env first, then the .env file beside the desk, then the default."""
    value = (os.environ.get(name) or "").strip()
    if value:
        return value
    try:
        from paper_trader import schwab_env

        if schwab_env.ENV_PATH.is_file():
            parsed = schwab_env.parse_env_text(schwab_env.read_env_text(schwab_env.ENV_PATH))
            value = str(parsed.get(name) or "").strip()
    except Exception:
        value = ""
    return value or DEFAULTS.get(name, "")


def number(name: str) -> float:
    try:
        value = float(setting(name))
    except ValueError:
        value = float("nan")
    return value if math.isfinite(value) and value >= 0 else float(DEFAULTS[name])


def live_mode_configured() -> bool:
    return setting("TRADING_MODE").upper() == "LIVE"


def require_live_mode() -> None:
    if not live_mode_configured():
        raise ValueError(
            "Live stays locked. Set TRADING_MODE=LIVE in the .env file, then turn Live Trading on. Paper is still on."
        )


def denver_day(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).astimezone(zone("America/Denver")).date().isoformat()


def ny_day(now: datetime | None = None) -> str:
    return (now or datetime.now(timezone.utc)).astimezone(zone("America/New_York")).date().isoformat()


def whole_units(raw_qty: float) -> int:
    try:
        qty = float(raw_qty)
    except (TypeError, ValueError):
        return 0
    return int(math.floor(qty + 1e-9)) if math.isfinite(qty) and qty > 0 else 0


def occ_symbol(root: str, expiration: str, right: str, strike: float) -> str:
    """21-character OCC symbol: root padded to 6, YYMMDD, C/P, strike x 1000 in 8 digits."""
    base = str(root or "").upper().strip().lstrip("$")
    if not re.fullmatch(r"[A-Z0-9.]{1,6}", base):
        raise ValueError(f"{root!r} is not a valid option root.")
    side = {"CALL": "C", "C": "C", "PUT": "P", "P": "P"}.get(str(right or "").upper())
    if not side:
        raise ValueError("Option right must be CALL or PUT.")
    day = date.fromisoformat(str(expiration)[:10])
    mills = int(round(float(strike) * 1000))
    if not 0 < mills < 100_000_000:
        raise ValueError("Option strike is out of range.")
    return f"{base:<6}{day:%y%m%d}{side}{mills:08d}"


def parse_occ(symbol: str) -> dict | None:
    match = re.fullmatch(r"([A-Z0-9.]{1,6}) *(\d{6})([CP])(\d{8})", str(symbol or "").upper())
    if not match:
        return None
    root, stamp, side, mills = match.groups()
    try:
        day = datetime.strptime(stamp, "%y%m%d").date()
    except ValueError:
        return None
    return {"root": root, "expiration": day.isoformat(), "right": "CALL" if side == "C" else "PUT",
            "strike": int(mills) / 1000.0}


def idem_key(mode: str, symbol: str, side: str, strategy: str, day: str = "") -> str:
    return "|".join([day or denver_day(), mode.upper(), str(symbol).upper(), str(side).upper(), str(strategy).upper()])


def recent_trades(trades: list, now_day: str) -> list:
    """A loss streak older than the cooldown no longer blocks buys forever."""
    if not trades:
        return []
    try:
        last = date.fromisoformat(str(trades[-1].get("exit_date") or "")[:10])
        today = date.fromisoformat(str(now_day)[:10])
    except ValueError:
        return trades
    return [] if today - last > timedelta(days=LOSS_STREAK_COOLDOWN_DAYS) else trades


def expires_today(expiration: str, now: datetime | None = None) -> bool:
    return str(expiration or "")[:10] == ny_day(now)


def expiry_close_due(underlying: str, expiration: str, now: datetime | None = None) -> bool:
    if not expires_today(expiration, now):
        return False
    left = market_calendar.minutes_to_close(market_calendar.option_market(underlying), now)
    return left is not None and 0 < left <= EXPIRY_CLOSE_MIN


def _pos(value) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return 0.0
    return out if math.isfinite(out) and out > 0 else 0.0


def check_order(order: dict, quote: dict | None, account: dict | None = None, *,
                now: datetime | None = None, buffers: bool = True, strict_quote: bool = True) -> str:
    """Return a refusal or ''. order: symbol, underlying, side, kind, qty, limit, asset, expiration, opening."""
    moment = now or datetime.now(timezone.utc)
    option = order.get("asset") == "option"
    underlying = str(order.get("underlying") or order.get("symbol") or "")
    opening = bool(order.get("opening", str(order.get("side")).lower() == "buy"))
    market = market_calendar.market_for(underlying, option=option)
    use_buf = buffers and opening
    session = market_calendar.check_session(
        market, moment,
        number("OPEN_BUFFER_MIN") if use_buf else 0,
        number("CLOSE_BUFFER_MIN") if use_buf else 0,
    )
    if not session["open"]:
        return session["detail"] + ". Nothing was sent."
    qty = whole_units(order.get("qty"))
    if qty < 1:
        return "Quantity is under 1 whole unit. Nothing was sent."
    quote = quote or {}
    bid, ask = _pos(quote.get("bid")), _pos(quote.get("ask"))
    if not (bid and ask and ask >= bid):
        return "Bid and ask are unread. Nothing was sent."
    if strict_quote:
        stamp = _pos(quote.get("quote_time"))
        if not stamp:
            return "The quote time is missing. Nothing was sent."
        age = moment.timestamp() - stamp
        limit_age = number("MAX_QUOTE_AGE_SEC")
        if age > limit_age or age < -limit_age:
            return f"Stale quote ({age:.1f}s old, limit {limit_age:g}s). Nothing was sent."
    kind = str(order.get("kind") or "market").lower()
    limit = _pos(order.get("limit"))
    buy = str(order.get("side")).lower() == "buy"
    if option:
        if kind != "limit" or not limit:
            return "Option orders must be LIMIT orders with a price. Nothing was sent."
        if opening and (ask - bid) / ask > number("MAX_OPTION_SPREAD_PCT") / 100.0:
            return f"Option spread {(ask - bid) / ask:.1%} is wider than {number('MAX_OPTION_SPREAD_PCT'):g}%. Nothing was sent."
        if opening and str(order.get("expiration") or "")[:10] <= ny_day(moment):
            return "0-DTE and expired option entries are blocked. Nothing was sent."
        if buy and limit > ask + 1e-9:
            return "Buy limit is above the ask. Nothing was sent."
        if not buy and limit < bid - 1e-9:
            return "Sell limit is below the bid. Nothing was sent."
    if opening:
        price = limit or _pos(order.get("stop")) or ask
        notional = qty * price * (100 if option else 1)
        cap = number("MAX_SINGLE_TRADE_USD")
        if notional > cap + 1e-6:
            return f"Order size ${notional:,.2f} is above MAX_SINGLE_TRADE_USD ${cap:,.2f}. Nothing was sent."
        if account is not None:
            held = int(account.get("open_positions") or 0)
            if held >= number("MAX_OPEN_POSITIONS"):
                return f"Open positions {held} reached MAX_OPEN_POSITIONS. Nothing was sent."
    return ""


def replace_file(tmp: Path, target: Path, text: str) -> None:
    """Windows refuses a replace while another reader or scanner holds the file open."""
    for attempt in range(8):
        try:
            tmp.replace(target)
            return
        except PermissionError:
            time.sleep(0.05 * (attempt + 1))
    target.write_text(text, encoding="utf-8")
    try:
        tmp.unlink()
    except OSError:
        pass


class Ledger:
    """Persistent execution state in desk_state/execution.json."""

    def __init__(self, folder: Path):
        self.path = Path(folder) / "desk_state" / "execution.json"

    def load(self) -> dict:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raw = {}
        raw = raw if isinstance(raw, dict) else {}
        for key, empty in (("keys", {}), ("rejections", []), ("live_fills", []), ("live_working", []),
                           ("prefs", {}), ("broker_errors", 0), ("live_day", {})):
            if not isinstance(raw.get(key), type(empty)):
                raw[key] = empty
        return raw

    def update(self, change):
        with _LOCK:
            data = self.load()
            result = change(data)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            text = json.dumps(data, indent=1) + "\n"
            tmp.write_text(text, encoding="utf-8")
            replace_file(tmp, self.path, text)
            return result

    # preferences
    def whole_units_on(self) -> bool:
        saved = self.load()["prefs"].get("whole_units")
        return bool(saved) if saved is not None else setting("WHOLE_UNITS") not in {"0", "false", "off"}

    def set_whole_units(self, on: bool) -> None:
        self.update(lambda d: d["prefs"].__setitem__("whole_units", bool(on)))

    # idempotency
    def seen(self, key: str) -> str:
        state = str(self.load()["keys"].get(key) or "")
        return state if state in BLOCKING else ""

    def claim(self, key: str) -> str:
        """Atomically mark a key SUBMITTED. Returns the earlier state when already taken."""
        def change(d):
            day = key.split("|", 1)[0]
            d["keys"] = {k: v for k, v in d["keys"].items() if k.startswith(day + "|")}
            prior = str(d["keys"].get(key) or "")
            if prior in BLOCKING:
                return prior
            d["keys"][key] = "SUBMITTED"
            return ""
        return self.update(change)

    def mark(self, key: str, state: str) -> None:
        if key:
            self.update(lambda d: d["keys"].__setitem__(key, state))

    # refusals
    def refuse(self, symbol: str, side: str, reason: str, source: str = "", mode: str = "PAPER") -> None:
        day = denver_day()

        def change(d):
            rows = d["rejections"]
            for row in reversed(rows):
                if (row.get("day"), row.get("symbol"), row.get("reason")) == (day, symbol, reason[:240]):
                    row["count"] = int(row.get("count") or 1) + 1
                    row["at"] = int(time.time())
                    return
            rows.append({"at": int(time.time()), "day": day, "symbol": symbol, "side": side,
                         "reason": reason[:240], "source": source, "mode": mode, "status": "REFUSED", "count": 1})
            d["rejections"] = rows[-300:]
        try:
            self.update(change)
        except OSError:
            pass
        self.audit_refusal(symbol, side, reason, source)

    def audit_refusal(self, symbol: str, side: str, reason: str, source: str = "", signal: dict | None = None) -> None:
        """Append one refusal per symbol, Denver day, and reason to the audit log."""
        from paper_trader.ai_telemetry import AuditLog

        try:
            AuditLog(self.path.parent / "logs" / "ai_decision_audit.jsonl").refuse(
                {**(signal or {"status": "REFUSED", "ppo_size_multiplier": 0.0}), "symbol": symbol,
                 "reason": reason[:240], "side": side, "source": source})
        except (OSError, ValueError, KeyError):
            pass

    def clear_rejections(self, through: int = 0) -> int:
        """Empty the log. `through` marks option refusals cleared up to that time."""
        def change(d):
            count = len(d["rejections"])
            d["rejections"] = []
            if through:
                d["refusals_cleared_through"] = max(through, self._mark(d))
            return count
        return self.update(change)

    @staticmethod
    def _mark(data: dict) -> int:
        try:
            return int(data.get("refusals_cleared_through") or 0)
        except (TypeError, ValueError):
            return 0

    def cleared_through(self) -> int:
        return self._mark(self.load())

    # broker health
    def broker_error(self) -> bool:
        """Count one error. True when the kill switch should trip."""
        def change(d):
            d["broker_errors"] += 1
            return d["broker_errors"] >= MAX_BROKER_ERRORS
        return self.update(change)

    def broker_ok(self) -> None:
        if self.load()["broker_errors"]:
            self.update(lambda d: d.__setitem__("broker_errors", 0))

    def live_day_pnl(self, equity: float, day: str = "") -> float:
        day = day or denver_day()

        def change(d):
            if d["live_day"].get("day") != day:
                d["live_day"] = {"day": day, "start": equity}
            return equity - float(d["live_day"]["start"])
        return self.update(change)
