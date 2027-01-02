"""Exchange sessions computed in each exchange's own time zone and shown in Denver time.

US holidays and early closes follow the NYSE rules for any year. Foreign
exchanges use weekday hours and lunch breaks; their local holidays are not listed.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from functools import lru_cache

from paper_trader.zones import zone

DENVER = "America/Denver"
NEW_YORK = "America/New_York"
CHICAGO = "America/Chicago"

ETF_OPTION_UNDERLYINGS = frozenset(
    {"SPY", "QQQ", "IWM", "DIA", "GLD", "SLV", "TLT", "TQQQ", "SQQQ", "XLF", "XLE", "XLK", "SMH"}
)


@dataclass(frozen=True)
class Session:
    label: str
    tz: str
    open: time
    close: time
    lunch: tuple[time, time] | None = None


SESSIONS = {
    "US_EQUITY": Session("US stocks", NEW_YORK, time(9, 30), time(16, 0)),
    "US_OPTION": Session("US options", NEW_YORK, time(9, 30), time(16, 0)),
    "US_ETF_OPTION": Session("US ETF options", NEW_YORK, time(9, 30), time(16, 15)),
    "UK_LSE": Session("London", "Europe/London", time(8, 0), time(16, 30)),
    "EU_XETRA": Session("Xetra", "Europe/Berlin", time(9, 0), time(17, 30)),
    "JP_TSE": Session("Tokyo", "Asia/Tokyo", time(9, 0), time(15, 30), (time(11, 30), time(12, 30))),
    "HK_HKEX": Session("Hong Kong", "Asia/Hong_Kong", time(9, 30), time(16, 0), (time(12, 0), time(13, 0))),
    "CN_SSE": Session("Shanghai", "Asia/Shanghai", time(9, 30), time(15, 0), (time(11, 30), time(13, 0))),
    "SG_SGX": Session("Singapore", "Asia/Singapore", time(9, 0), time(17, 0)),
    "AU_ASX": Session("Sydney", "Australia/Sydney", time(10, 0), time(16, 0)),
}
LABELS = {"US_FUTURE": "CME futures", "FOREX": "Forex", "CRYPTO": "Crypto"}
MARKETS = tuple(SESSIONS) + tuple(LABELS)

_SUFFIX = {
    ".L": "UK_LSE", ".DE": "EU_XETRA", ".F": "EU_XETRA", ".PA": "EU_XETRA", ".AS": "EU_XETRA",
    ".T": "JP_TSE", ".HK": "HK_HKEX", ".SS": "CN_SSE", ".SZ": "CN_SSE", ".SI": "SG_SGX", ".AX": "AU_ASX",
}


def _nth(year: int, month: int, weekday: int, n: int) -> date:
    first = date(year, month, 1)
    return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))


def _last(year: int, month: int, weekday: int) -> date:
    end = date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
    return end - timedelta(days=(end.weekday() - weekday) % 7)


def _easter(year: int) -> date:
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    g = (b - (b + 8) // 25 + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month, day = divmod(h + l - 7 * m + 114, 31)
    return date(year, month, day + 1)


def _observed(day: date) -> date:
    if day.weekday() == 5:
        return day - timedelta(days=1)
    if day.weekday() == 6:
        return day + timedelta(days=1)
    return day


@lru_cache(maxsize=16)
def us_holidays(year: int) -> dict[date, str]:
    days = {
        _nth(year, 1, 0, 3): "Martin Luther King Jr. Day",
        _nth(year, 2, 0, 3): "Presidents Day",
        _easter(year) - timedelta(days=2): "Good Friday",
        _last(year, 5, 0): "Memorial Day",
        _observed(date(year, 7, 4)): "Independence Day",
        _nth(year, 9, 0, 1): "Labor Day",
        _nth(year, 11, 3, 4): "Thanksgiving",
        _observed(date(year, 12, 25)): "Christmas",
    }
    new_year = date(year, 1, 1)
    if new_year.weekday() != 5:  # NYSE does not close on Friday Dec 31
        days[_observed(new_year)] = "New Year's Day"
    if year >= 2022:
        days[_observed(date(year, 6, 19))] = "Juneteenth"
    return days


@lru_cache(maxsize=16)
def us_early_closes(year: int) -> frozenset[date]:
    days = {_nth(year, 11, 3, 4) + timedelta(days=1)}
    for day in (date(year, 12, 24), date(year, 7, 3)):
        if day.weekday() <= 4 and day not in us_holidays(year):
            days.add(day)
    return frozenset(days)


def us_holiday(day: date) -> str:
    return us_holidays(day.year).get(day, "")


def us_trading_day(day: date) -> bool:
    return day.weekday() <= 4 and not us_holiday(day)


def us_close(day: date, market: str = "US_EQUITY") -> time:
    late = market == "US_ETF_OPTION"
    if day in us_early_closes(day.year):
        return time(13, 15) if late else time(13, 0)
    return time(16, 15) if late else time(16, 0)


def option_market(underlying: str) -> str:
    return "US_ETF_OPTION" if str(underlying or "").upper() in ETF_OPTION_UNDERLYINGS else "US_OPTION"


def market_for(symbol: str, option: bool = False) -> str:
    from paper_trader.session_guard import crypto_symbol, future_symbol

    text = str(symbol or "").upper()
    if option:
        return option_market(text)
    if crypto_symbol(text):
        return "CRYPTO"
    if text.endswith("=X"):
        return "FOREX"
    if text.startswith("/") or text.endswith("=F") or future_symbol(text):
        return "US_FUTURE"
    for suffix, market in _SUFFIX.items():
        if text.endswith(suffix):
            return market
    return "US_EQUITY"


def _utc(now: datetime | None) -> datetime:
    moment = now or datetime.now(timezone.utc)
    return moment.replace(tzinfo=timezone.utc) if moment.tzinfo is None else moment


def denver_clock(moment: datetime) -> str:
    return moment.astimezone(zone(DENVER)).strftime("%I:%M %p").lstrip("0") + " MT"


def _window(market: str, day: date) -> tuple[datetime, datetime] | None:
    sess = SESSIONS[market]
    if day.weekday() > 4:
        return None
    close = sess.close
    if market.startswith("US_"):
        if us_holiday(day):
            return None
        close = us_close(day, market)
    tz = zone(sess.tz)
    return datetime.combine(day, sess.open, tz), datetime.combine(day, close, tz)


def minutes_to_close(market: str, now: datetime | None = None) -> float | None:
    """Minutes until today's regular close, or None when there is no session today."""
    if market not in SESSIONS:
        return None
    moment = _utc(now)
    span = _window(market, moment.astimezone(zone(SESSIONS[market].tz)).date())
    return None if span is None else (span[1] - moment).total_seconds() / 60.0


def check_session(
    market: str,
    now: datetime | None = None,
    open_buffer_min: float = 0,
    close_buffer_min: float = 0,
) -> dict:
    """Whether `market` accepts orders now. Unknown markets fail closed."""
    moment = _utc(now)
    stamp = denver_clock(moment)
    label = SESSIONS[market].label if market in SESSIONS else LABELS.get(market, market)

    def out(is_open: bool, why: str, hours: str = "") -> dict:
        return {
            "market": market, "label": label, "open": is_open, "reason": why,
            "denver": stamp, "hours_denver": hours,
            "detail": f"{label} {'open' if is_open else 'closed'} · {why} · {stamp}",
        }

    if market == "CRYPTO":
        return out(True, "trades 24/7", "24/7")
    if market == "FOREX":
        local = moment.astimezone(zone(NEW_YORK))
        wd, clock = local.weekday(), local.time()
        if wd == 5 or (wd == 6 and clock < time(17)) or (wd == 4 and clock >= time(17)):
            return out(False, "weekend")
        if time(16, 55) <= clock < time(17, 15):
            return out(False, "daily rollover pause")
        return out(True, "session open", "Sun 3:00 PM – Fri 3:00 PM MT")
    if market == "US_FUTURE":
        local = moment.astimezone(zone(CHICAGO))
        wd, clock = local.weekday(), local.time()
        # The Globex day that starts at 17:00 CT belongs to the next date.
        trade_day = local.date() + timedelta(days=1 if clock >= time(17) else 0)
        holiday = us_holiday(trade_day)
        if holiday in {"Christmas", "New Year's Day", "Good Friday"}:
            return out(False, holiday)
        if wd == 5 or (wd == 6 and clock < time(17)) or (wd == 4 and clock >= time(16)):
            return out(False, "weekend")
        if time(16) <= clock < time(17):
            return out(False, "daily maintenance 3:00–4:00 PM MT")
        return out(True, "Globex open", "Sun 4:00 PM – Fri 3:00 PM MT")
    if market not in SESSIONS:
        return out(False, "unknown market")

    sess = SESSIONS[market]
    local = moment.astimezone(zone(sess.tz))
    day = local.date()
    if day.weekday() > 4:
        return out(False, "weekend")
    span = _window(market, day)
    if span is None:
        return out(False, us_holiday(day) or "holiday")
    start, end = span
    hours = f"{denver_clock(start)} – {denver_clock(end)}"
    if market.startswith("US_") and day in us_early_closes(day.year):
        hours += " (early close)"
    if moment < start:
        return out(False, f"opens {denver_clock(start)}", hours)
    if moment >= end:
        return out(False, f"closed at {denver_clock(end)}", hours)
    if sess.lunch and sess.lunch[0] <= local.time() < sess.lunch[1]:
        return out(False, "lunch break", hours)
    if moment < start + timedelta(minutes=max(0.0, open_buffer_min)):
        return out(False, f"opening buffer ({open_buffer_min:g} min)", hours)
    if moment >= end - timedelta(minutes=max(0.0, close_buffer_min)):
        return out(False, f"closing buffer ({close_buffer_min:g} min)", hours)
    return out(True, "regular session", hours)


def next_session_day(symbol: str, now: datetime | None = None) -> str:
    """Denver date of the session a DAY order placed now belongs to."""
    moment = _utc(now)
    denver = zone(DENVER)
    market = market_for(symbol)
    if market in {"CRYPTO", "FOREX"}:
        return moment.astimezone(denver).date().isoformat()
    if market == "US_FUTURE":
        local = moment.astimezone(zone(CHICAGO))
        day = local.date() + timedelta(days=1 if local.time() >= time(16) else 0)
        while day.weekday() > 4:
            day += timedelta(days=1)
        return day.isoformat()
    day = moment.astimezone(zone(SESSIONS[market].tz)).date()
    for _ in range(15):
        span = _window(market, day)
        if span and moment < span[1]:
            return span[1].astimezone(denver).date().isoformat()
        day += timedelta(days=1)
    return moment.astimezone(denver).date().isoformat()


def board(now: datetime | None = None) -> list[dict]:
    return [check_session(market, now) for market in MARKETS]
