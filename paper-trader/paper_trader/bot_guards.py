"""Master kill switch, Denver options hours, once-a-day refusals, and the monthly update record.

State lives in desk_state/bot_state.json, which upgrades keep.
"""

from __future__ import annotations

import copy
import json
import threading
import time
from datetime import date, datetime, time as clock, timedelta, timezone
from pathlib import Path

from paper_trader import market_calendar
from paper_trader.heal_common import write_json
from paper_trader.zones import zone

DENVER_TZ = zone("America/Denver")
OPEN_AT = clock(7, 30)
CLOSE_AT = clock(14, 0)
EARLY_CLOSE_AT = clock(11, 0)
MONTHLY_DAYS = 28

MASTER_NOTE = "Master kill switch is ON. All new buys halted until you turn it off."
DAILY_NOTE = "Kill switch is on. New paper option buys stay stopped for this Denver day."
BREAKER_NOTE = "Breaker is tripped. New paper option buys stay stopped."
CLOSED_NOTE = "Outside Denver options hours (Mon–Fri 7:30 AM – 2:00 PM MT). Options Auto buy waits."

DEFAULT_STATE = {
    "master_kill_switch": False,
    "master_kill_since": None,
    "last_monthly_update": None,
    "monthly_report": None,
    "refusal_cache_date": None,
    "logged_refusals": {},
}

_LOCK = threading.RLock()


def state_path(folder) -> Path:
    return Path(folder) / "desk_state" / "bot_state.json"


def now_denver(now: datetime | None = None) -> datetime:
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=DENVER_TZ)
    return moment.astimezone(DENVER_TZ)


def _read(path: Path) -> dict:
    for attempt in range(3):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            break
        except FileNotFoundError:
            return copy.deepcopy(DEFAULT_STATE)
        except (OSError, ValueError):
            if attempt == 2:
                raise
            time.sleep(0.05)
    if not isinstance(raw, dict):
        raise ValueError("bot_state.json is unreadable")
    state = copy.deepcopy(DEFAULT_STATE)
    state.update(raw)
    if not isinstance(state["logged_refusals"], dict):
        state["logged_refusals"] = {}
    return state


def load_state(folder) -> dict:
    """An unreadable file fails closed: buys stay halted until the switch is set again."""
    with _LOCK:
        try:
            return _read(state_path(folder))
        except (OSError, ValueError):
            return dict(copy.deepcopy(DEFAULT_STATE), master_kill_switch=True, unreadable=True)


def update_state(folder, change, repair: bool = False):
    with _LOCK:
        path = state_path(folder)
        try:
            state = _read(path)
        except (OSError, ValueError) as exc:
            if not repair:
                raise ValueError("bot_state.json is unreadable. Set the Master Kill Switch again to repair it.") from exc
            state = copy.deepcopy(DEFAULT_STATE)
        result = change(state)
        write_json(path, state)
        return result


# ---- master kill switch
def master_kill_on(folder) -> bool:
    return bool(load_state(folder)["master_kill_switch"])


def set_master_kill(folder, on: bool, now: datetime | None = None) -> None:
    def change(state):
        if on and not state["master_kill_switch"]:
            state["master_kill_since"] = now_denver(now).isoformat(timespec="seconds")
        if not on:
            state["master_kill_since"] = None
        state["master_kill_switch"] = bool(on)
    update_state(folder, change, repair=True)


# ---- options hours
def options_close(day: date) -> clock | None:
    if not market_calendar.us_trading_day(day):
        return None
    return EARLY_CLOSE_AT if day in market_calendar.us_early_closes(day.year) else CLOSE_AT


def is_us_options_market_open(now: datetime | None = None) -> bool:
    """Mon–Fri 7:30 AM to 2:00 PM Denver, skipping US market holidays and honoring early closes."""
    local = now_denver(now)
    close = options_close(local.date())
    return close is not None and OPEN_AT <= local.time() < close


def is_auto_entry(source: str) -> bool:
    return str(source or "").lower().startswith("auto buy")


def opens_position(row: dict) -> bool:
    side = str(row.get("side") or "").lower()
    if str(row.get("structure") or "").upper().endswith("CREDIT_SPREAD"):
        return side != "buy"
    return side == "buy"


# ---- refusals
def refusal_code(detail: str) -> str:
    text = str(detail or "").lower()
    if "master kill switch" in text:
        return "MASTER_KILL"
    if "kill switch" in text:
        return "DAILY_KILL"
    if "breaker is" in text:
        return "BREAKER"
    if "options hours" in text or "market closed" in text or "market is closed" in text:
        return "MARKET_CLOSED"
    return ""


def should_log(folder, ticker: str, code: str, now: datetime | None = None) -> bool:
    """True once per ticker per Denver day. A new Denver day starts an empty cache."""
    today = now_denver(now).date().isoformat()
    key = str(ticker or "OPTIONS").upper()
    with _LOCK:
        try:
            state = _read(state_path(folder))
        except (OSError, ValueError):
            return True
        if state["refusal_cache_date"] != today:
            state["refusal_cache_date"] = today
            state["logged_refusals"] = {}
        if key in state["logged_refusals"]:
            return False
        state["logged_refusals"][key] = code
        try:
            write_json(state_path(folder), state)
        except OSError:
            pass
        return True


def clear_refusals(folder) -> None:
    try:
        update_state(folder, lambda s: s.update(logged_refusals={}))
    except (OSError, ValueError):
        pass


# ---- monthly update
def monthly_status(state: dict, now: datetime | None = None) -> dict:
    today = now_denver(now).date()
    try:
        last = date.fromisoformat(str(state.get("last_monthly_update") or ""))
    except ValueError:
        return {"last": None, "days_since": None, "next": today.isoformat(), "due": True}
    since = (today - last).days
    return {"last": last.isoformat(), "days_since": since,
            "next": (last + timedelta(days=MONTHLY_DAYS)).isoformat(), "due": since >= MONTHLY_DAYS}


def record_monthly(folder, report: dict, now: datetime | None = None) -> None:
    today = now_denver(now).date().isoformat()
    update_state(folder, lambda s: s.update(last_monthly_update=today, monthly_report=report))
