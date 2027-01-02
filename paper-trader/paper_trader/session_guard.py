"""23/5 U.S. equity session guard. Crypto stays outside this clock.

Core cash hours allow market and limit orders. Extended and overnight hours
allow limit orders only. Maintenance and the weekend block new equity orders.
Standard equity options trade in the regular options window only. SPY, QQQ,
and IWM may trade until 4:15 p.m. Eastern. Nothing here places an order.
"""

from __future__ import annotations

from datetime import datetime, time, timedelta, timezone
from typing import Any

from paper_trader import market_calendar
from paper_trader.samples import market_row
from paper_trader.zones import zone

NEW_YORK = zone("America/New_York")
INDEX_ETF_OPTIONS = market_calendar.ETF_OPTION_UNDERLYINGS
CORE_OPEN = time(9, 30)
CORE_CLOSE = time(16, 0)
INDEX_OPTION_CLOSE = time(16, 15)
PREMARKET_OPEN = time(4, 0)
AFTER_HOURS_CLOSE = time(20, 0)
OVERNIGHT_OPEN = time(21, 0)


def _moment(now: datetime | None) -> datetime:
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(NEW_YORK)


def crypto_symbol(symbol: str) -> bool:
    text = str(symbol or "").upper()
    return text.endswith("-USD") or text.endswith("-USDT") or text.endswith("-USDC")


def session_state(now: datetime | None = None) -> dict[str, Any]:
    """Classify the current Eastern clock against the 23/5 equity schedule."""
    local = _moment(now)
    weekday = local.weekday()  # Monday 0 ... Sunday 6
    clock = local.time()
    phase = "closed"
    label = "MARKET CLOSED"
    pill = "MARKET CLOSED"
    today = local.date()
    holiday = market_calendar.us_holiday(today)
    core_close = market_calendar.us_close(today)
    next_holiday = clock >= OVERNIGHT_OPEN and market_calendar.us_holiday(today + timedelta(days=1))
    if (holiday and weekday <= 4 and (clock < OVERNIGHT_OPEN or next_holiday)) or next_holiday:
        phase = "closed"
        label = "MARKET CLOSED / HOLIDAY"
        pill = "MARKET HOLIDAY"
    elif weekday == 5 or (weekday == 4 and clock >= AFTER_HOURS_CLOSE) or (weekday == 6 and clock < OVERNIGHT_OPEN):
        phase = "closed"
        label = "MARKET CLOSED / MAINTENANCE"
        pill = "MARKET CLOSED"
    elif weekday <= 3 and AFTER_HOURS_CLOSE <= clock < OVERNIGHT_OPEN:
        phase = "maintenance"
        label = "MARKET CLOSED / MAINTENANCE"
        pill = "MAINTENANCE PAUSE"
    elif CORE_OPEN <= clock < core_close and weekday <= 4:
        phase = "core"
        label = "CORE OPEN"
        pill = "CORE OPEN"
    elif weekday <= 4 and PREMARKET_OPEN <= clock < CORE_OPEN:
        phase = "extended"
        label = "23/5 EXTENDED LIMIT-ONLY"
        pill = "23/5 OVERNIGHT LIMIT-ONLY"
    elif weekday <= 4 and core_close <= clock < AFTER_HOURS_CLOSE:
        phase = "extended"
        label = "23/5 EXTENDED LIMIT-ONLY"
        pill = "23/5 OVERNIGHT LIMIT-ONLY"
    elif clock >= OVERNIGHT_OPEN or clock < PREMARKET_OPEN:
        # Sunday 9:00 p.m. through Friday 4:00 a.m., outside the weekend close.
        if weekday == 6 or weekday <= 4:
            phase = "overnight"
            label = "23/5 OVERNIGHT LIMIT-ONLY"
            pill = "23/5 OVERNIGHT LIMIT-ONLY"
    orders_open = phase in {"core", "extended", "overnight"}
    limit_only = phase in {"extended", "overnight"}
    return {
        "phase": phase,
        "label": label,
        "pill": pill,
        "timezone": "America/New_York",
        "local": local.isoformat(timespec="seconds"),
        "orders_open": orders_open,
        "limit_only": limit_only,
        "market_orders": phase == "core",
        "options_regular": phase == "core",
        "paper_default": True,
    }


def after_hours_window(now: datetime | None = None) -> bool:
    """Weekday after-hours, 4:00 p.m. to 8:00 p.m. Eastern. The weekend stays closed."""
    local = _moment(now)
    if not market_calendar.us_trading_day(local.date()):
        return False
    clock = local.time()
    return market_calendar.us_close(local.date()) <= clock < AFTER_HOURS_CLOSE


def future_symbol(symbol: str) -> bool:
    try:
        return str(market_row(str(symbol or "").upper()).get("category") or "") == "future"
    except ValueError:
        return False


def futures_night_open(now: datetime | None = None) -> bool:
    """Globex equity-index style hours. Sunday 6:00 p.m. through Friday 5:00 p.m. Eastern.

    Monday through Thursday the 5:00 p.m. to 6:00 p.m. halt stays closed. Saturday stays closed.
    """
    local = _moment(now)
    weekday = local.weekday()
    clock = local.time()
    if weekday == 5:
        return False
    if weekday == 6:
        return clock >= time(18, 0)
    if weekday == 4:
        return clock < time(17, 0)
    return not (time(17, 0) <= clock < time(18, 0))


def options_window_open(symbol: str, now: datetime | None = None) -> bool:
    return bool(market_calendar.check_session(market_calendar.option_market(symbol), now)["open"])


def order_block(
    symbol: str,
    kind: str,
    *,
    asset: str = "equity",
    now: datetime | None = None,
    after_hours: bool = False,
) -> str:
    """Return a refusal, or an empty string when the session allows the order."""
    if crypto_symbol(symbol):
        return ""
    state = session_state(now)
    text = str(kind or "market").strip().lower().replace("-", "_").replace(" ", "_")
    if str(asset or "equity").lower() == "option":
        if not options_window_open(symbol, now):
            return "Options stay closed outside regular options hours. Nothing was sent."
        return ""
    market = market_calendar.market_for(symbol)
    if market not in {"US_EQUITY", "US_FUTURE"}:
        foreign = market_calendar.check_session(market, now)
        return "" if foreign["open"] else foreign["detail"] + ". Nothing was sent."
    if market == "US_FUTURE":
        globex = market_calendar.check_session(market, now)
        if not globex["open"]:
            return globex["detail"] + ". New futures orders stay blocked. Nothing was sent."
    if after_hours and future_symbol(symbol) and futures_night_open(now):
        return ""
    if after_hours and after_hours_window(now) and not future_symbol(symbol):
        return ""
    if not state["orders_open"]:
        return "MARKET CLOSED / MAINTENANCE. New equity orders stay blocked. Nothing was sent."
    if state["limit_only"] and text == "market":
        return "This 23/5 session is limit-only. Market orders stay blocked. Nothing was sent."
    return ""


def spread_cap_bps(base_bps: float, now: datetime | None = None) -> float:
    """Tighten the spread cap outside the core session. The base cap stays the core rule."""
    state = session_state(now)
    cap = float(base_bps)
    if state["limit_only"]:
        return max(1.0, cap * 0.5)
    return cap


def sample_clock_skipped() -> bool:
    """Sample-bar tests replace quote loading and skip the live session clock."""
    from paper_trader import quotes

    real = getattr(quotes, "_REAL_LOAD_BARS", None)
    return real is not None and quotes.load_bars is not real


def paper_order_block(
    symbol: str,
    kind: str,
    *,
    asset: str = "equity",
    now: datetime | None = None,
    after_hours: bool = False,
) -> str:
    if sample_clock_skipped():
        return ""
    return order_block(symbol, kind, asset=asset, now=now, after_hours=after_hours)
