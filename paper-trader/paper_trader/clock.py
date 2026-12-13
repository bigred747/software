"""Canonical UTC clock and market-session calendar.

Internal timestamps and event-log times are always UTC. Session boundaries map
explicitly: NYSE equity days use America/New_York dates; crypto uses UTC days.
Denver is retained only as a display alias for the paper desk calendar day —
breaker resets use the equity session calendar (NY) for stocks and UTC for crypto.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone, tzinfo
from functools import lru_cache

from paper_trader.zones import zone

UTC = timezone.utc
_NY = zone("America/New_York")
_DENVER = zone("America/Denver")


def utc_now(now: datetime | None = None) -> datetime:
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(UTC)


def utc_iso(now: datetime | None = None) -> str:
    return utc_now(now).isoformat().replace("+00:00", "Z")


def is_crypto_symbol(symbol: str) -> bool:
    return str(symbol or "").upper().endswith("-USD")


def session_zone(symbol: str) -> tzinfo:
    return UTC if is_crypto_symbol(symbol) else _NY


def session_day(symbol: str, now: datetime | None = None) -> str:
    """Market calendar day for bar boundaries and session resets."""
    return utc_now(now).astimezone(session_zone(symbol)).date().isoformat()


def desk_calendar_day(now: datetime | None = None) -> str:
    """Human desk day (America/Denver) for UI labels only — not for fills."""
    return utc_now(now).astimezone(_DENVER).date().isoformat()


def _nth_weekday(year: int, month: int, weekday: int, nth: int) -> date:
    first = date(year, month, 1)
    shift = (weekday - first.weekday()) % 7
    return first + timedelta(days=shift + 7 * (nth - 1))


def _last_weekday(year: int, month: int, weekday: int) -> date:
    nxt = date(year + (month == 12), (month % 12) + 1, 1)
    last = nxt - timedelta(days=1)
    return last - timedelta(days=(last.weekday() - weekday) % 7)


def _easter(year: int) -> date:
    """Gregorian Easter Sunday (anonymous algorithm)."""
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    ell = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * ell) // 451
    month, day = divmod(h + ell - 7 * m + 114, 31)
    return date(year, month, day + 1)


def _observed(holiday: date, *, saturday_rolls_back: bool = True) -> date | None:
    if holiday.weekday() == 5:
        return holiday - timedelta(days=1) if saturday_rolls_back else None
    if holiday.weekday() == 6:
        return holiday + timedelta(days=1)
    return holiday


@lru_cache(maxsize=32)
def nyse_holidays(year: int) -> frozenset[date]:
    """Full-day NYSE closures for ``year`` (weekday dates only)."""
    days: list[date | None] = [
        # A Saturday New Year's Day is not observed on the prior Friday.
        _observed(date(year, 1, 1), saturday_rolls_back=False),
        _nth_weekday(year, 1, 0, 3),
        _nth_weekday(year, 2, 0, 3),
        _easter(year) - timedelta(days=2),
        _last_weekday(year, 5, 0),
        _observed(date(year, 7, 4)),
        _nth_weekday(year, 9, 0, 1),
        _nth_weekday(year, 11, 3, 4),
        _observed(date(year, 12, 25)),
    ]
    if year >= 2022:
        days.append(_observed(date(year, 6, 19)))
    return frozenset(day for day in days if day is not None)


def nyse_early_close_days(year: int) -> frozenset[date]:
    """1:00 pm ET closes: day after Thanksgiving, Dec 24, Jul 3 when both are trading days."""
    holidays = nyse_holidays(year)
    days = {_nth_weekday(year, 11, 3, 4) + timedelta(days=1)}
    for month, day in ((12, 24), (7, 3)):
        stamp = date(year, month, day)
        if stamp.weekday() < 5 and stamp not in holidays:
            days.add(stamp)
    return frozenset(days - holidays)


_GLOBEX_CLOSED_MONTH_DAYS = frozenset({(1, 1), (12, 25)})


def is_trading_day(symbol: str, day: date | str) -> bool:
    """Whether the market for ``symbol`` has a session on this calendar date."""
    stamp = date.fromisoformat(day[:10]) if isinstance(day, str) else day
    if is_crypto_symbol(symbol):
        return True
    if stamp.weekday() >= 5:
        return False
    if _is_future_root(symbol):
        if (stamp.month, stamp.day) in _GLOBEX_CLOSED_MONTH_DAYS:
            return False
        return stamp != _easter(stamp.year) - timedelta(days=2)
    return stamp not in nyse_holidays(stamp.year)


def _is_future_root(symbol: str) -> bool:
    from paper_trader.instruments import FUTURE, spec_for

    return spec_for(symbol).category == FUTURE


def next_session_day(symbol: str, day: str) -> str:
    """Next trading date after ``day`` (ISO). Skips weekends and market holidays; crypto is daily."""
    stamp = date.fromisoformat(str(day)[:10]) + timedelta(days=1)
    for _ in range(14):
        if is_trading_day(symbol, stamp):
            break
        stamp += timedelta(days=1)
    return stamp.isoformat()


def session_status(symbol: str, now: datetime | None = None) -> dict[str, object]:
    """Whether new prints are expected right now, and when the session next opens.

    Equity sessions: 09:30-16:00 ET (13:00 on early-close days). Index/commodity futures:
    Sunday 18:00 ET to Friday 17:00 ET with a 17:00-18:00 ET break. Crypto never closes.
    Holiday handling is approximate for futures (Jan 1, Good Friday, Dec 25 only).
    """
    moment = utc_now(now)
    if is_crypto_symbol(symbol):
        return {"open": True, "session": "24X7", "reason": "", "next_open": ""}
    future = _is_future_root(symbol)
    name = "GLOBEX" if future else "NYSE"
    if _session_open_fast(symbol, moment):
        return {"open": True, "session": name, "reason": "", "next_open": ""}
    ny = moment.astimezone(_NY)
    if not is_trading_day(symbol, ny.date()):
        reason = "weekend or market holiday"
    else:
        reason = "daily maintenance break" if future else "outside regular hours"
    return {"open": False, "session": name, "reason": reason, "next_open": next_open_utc(symbol, moment)}


def next_open_utc(symbol: str, now: datetime) -> str:
    """ISO UTC time of the next regular open for ``symbol`` (minute scan, bounded to 10 days)."""
    probe = utc_now(now).replace(second=0, microsecond=0)
    for _ in range(10 * 24 * 60):
        probe += timedelta(minutes=1)
        if _session_open_fast(symbol, probe):
            return utc_iso(probe)
    return ""


def _session_open_fast(symbol: str, moment: datetime) -> bool:
    ny = moment.astimezone(_NY)
    local_day = ny.date()
    minute = ny.hour * 60 + ny.minute
    if _is_future_root(symbol):
        weekday = ny.weekday()
        if weekday == 5:
            return False
        if weekday == 6:
            return minute >= 18 * 60
        if not is_trading_day(symbol, local_day):
            return False
        if weekday == 4:
            return minute < 17 * 60
        return not (17 * 60 <= minute < 18 * 60)
    if not is_trading_day(symbol, local_day):
        return False
    close = 13 * 60 if local_day in nyse_early_close_days(local_day.year) else 16 * 60
    return 9 * 60 + 30 <= minute < close


def bar_is_forming(symbol: str, bar_date: str, now: datetime | None = None) -> bool:
    return str(bar_date)[:10] >= session_day(symbol, now)
