"""Calendar, session, and fallback rules for market bars. Never invents a price."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from paper_trader.model import Bar
from paper_trader.zones import zone

MAX_INTRADAY_BARS = 1500
STEP_MINUTES = {"1m": 1, "2m": 2, "5m": 5, "15m": 15, "30m": 30, "60m": 60, "1h": 60}
_GRAINS = frozenset({"ZC", "ZS", "ZW"})
_LIVESTOCK = frozenset({"LE", "HE"})

# Tried in order after the primary range comes back empty or is refused.
FALLBACKS = {
    "1m": [("1m", "7d"), ("1m", "8d"), ("1m", "5d")],
    "5m": [("5m", "1mo"), ("5m", "60d"), ("5m", "7d")],
    "15m": [("15m", "60d"), ("15m", "1mo"), ("15m", "7d")],
    "30m": [("30m", "1mo"), ("30m", "7d")],
    "39m": [("2m", "1mo"), ("1m", "7d"), ("5m", "60d")],
    "78m": [("5m", "1mo"), ("2m", "60d")],
    "195m": [("15m", "60d"), ("5m", "1mo")],
    "1h": [("60m", "1y"), ("60m", "1mo")],
    "4h": [("60m", "1y"), ("60m", "3mo")],
    "1D": [("1d", "5y"), ("1d", "1y")],
    "1W": [("1wk", "5y"), ("1wk", "2y")],
    "1M": [("1mo", "10y"), ("1mo", "max")],
    "1Q": [("1mo", "10y"), ("1mo", "max")],
}
# Below this many bars a futures history is rebuilt from real hourly bars.
THIN_FUTURES = {"1d": 40, "1wk": 10, "1mo": 4}


def primary(frame: str, default: tuple[str, str], kind: str, symbol: str = "") -> tuple[str, str]:
    """Range that fits the market. 24-hour markets need fewer days for the same bar count."""
    if kind == "future" and frame == "1m":
        return ("1m", "7d")
    if kind == "crypto" and frame == "1m":
        return ("1m", "2d")
    if kind in {"future", "crypto"} and symbol.split("=")[0] not in _LIVESTOCK:
        if frame == "5m":
            return ("5m", "10d")
        if frame == "30m":
            return ("30m", "1mo")
        if frame == "39m":
            return ("2m", "1mo")
        if frame == "78m":
            return ("5m", "1mo")
    return default


def span_query(span: str, now: float) -> str:
    """Yahoo downsamples range=max and shifts range=5y weeks, so those use explicit periods."""
    end = int(now) + 86400
    if span == "all":
        return f"period1=0&period2={end}"
    if span == "5y-cal":
        start = datetime.fromtimestamp(now, timezone.utc).date() - timedelta(days=5 * 366)
        start -= timedelta(days=start.weekday())
        begin = int(datetime(start.year, start.month, start.day, tzinfo=timezone.utc).timestamp())
        return f"period1={begin}&period2={end}"
    return "range=" + span


def chart_zone(meta: dict):
    """The exchange's real zone, so daylight saving never shifts a bar."""
    name = str(meta.get("exchangeTimezoneName") or "")
    if name in {"UTC", "Etc/UTC", "GMT", "Etc/GMT"}:
        return timezone.utc
    if name:
        try:
            return zone(name)
        except Exception:
            pass
    return timezone(timedelta(seconds=int(meta.get("gmtoffset") or 0)))


def local_time(stamp: int, tz) -> datetime:
    return datetime.fromtimestamp(stamp, timezone.utc).astimezone(tz)


def session_open(symbol: str, kind: str) -> int:
    """Minute of the exchange day where a trading session starts."""
    root = symbol.split("=")[0].upper()
    if kind == "future":
        if root in _GRAINS:
            return 20 * 60
        if root in _LIVESTOCK:
            return 9 * 60 + 30
        return 18 * 60
    if kind == "cash":
        return 9 * 60 + 30
    return 0


def futures_day(day: date, minute: int) -> date:
    """Globex trading date: an evening print belongs to the next weekday."""
    if minute >= 18 * 60:
        day += timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def period_key(day: date, interval: str) -> date:
    if interval == "1wk":
        return week_start(day)
    if interval == "1mo":
        return day.replace(day=1)
    return day


def fold(first: Bar, second: Bar, overlap: bool) -> Bar:
    """Fold a trailing duplicate into its bar. Overlapping volume is not counted twice."""
    return Bar(
        first.date,
        first.open,
        max(first.high, second.high),
        min(first.low, second.low),
        second.close,
        max(first.volume, second.volume) if overlap else first.volume + second.volume,
    )


def merge(chunk: list[Bar], label: str) -> Bar:
    return Bar(
        label,
        chunk[0].open,
        max(bar.high for bar in chunk),
        min(bar.low for bar in chunk),
        chunk[-1].close,
        sum(bar.volume for bar in chunk),
    )


def _split(label: str) -> tuple[date, int]:
    return date.fromisoformat(label[:10]), int(label[11:13]) * 60 + int(label[14:16])


def session_buckets(bars: list[Bar], bucket: int, symbol: str, kind: str) -> list[Bar]:
    """Fixed buckets counted from each session's open. The label is the last source bar."""
    anchor = session_open(symbol, kind)
    groups: dict[tuple[date, int], list[Bar]] = {}
    for bar in bars:
        if len(bar.date) < 16:
            continue
        day, minute = _split(bar.date)
        if kind == "cash":
            if day.weekday() >= 5 or minute < anchor or minute >= 16 * 60:
                continue
            offset = minute - anchor
        elif kind == "future":
            session = futures_day(day, minute)
            if anchor >= 18 * 60:
                offset = max(0, minute - anchor) if minute >= 18 * 60 else minute + 1440 - anchor
            else:
                offset = max(0, minute - anchor)
            day = session
        else:
            offset = minute
        slot = offset // bucket
        if kind in {"future", "crypto"} and slot > 0:
            length = 1440
            if kind == "future":
                length = 1440 - anchor + (14 * 60 + 20 if anchor == 20 * 60 else 17 * 60) if anchor >= 18 * 60 else 275
            if length - slot * bucket < bucket / 2:
                slot -= 1  # A short tail joins the bar before it.
        groups.setdefault((day, slot), []).append(bar)
    out = [merge(chunk, chunk[-1].date) for chunk in groups.values()]
    out.sort(key=lambda bar: bar.date)
    return out


def daily_from_intraday(bars: list[Bar], kind: str) -> list[Bar]:
    """One bar per trading session, built only from real intraday bars."""
    groups: dict[date, list[Bar]] = {}
    for bar in bars:
        if len(bar.date) < 16:
            continue
        day, minute = _split(bar.date)
        if kind == "future":
            day = futures_day(day, minute)
        groups.setdefault(day, []).append(bar)
    return [merge(groups[day], day.isoformat()) for day in sorted(groups)]


def regroup(bars: list[Bar], interval: str) -> list[Bar]:
    groups: dict[date, list[Bar]] = {}
    for bar in bars:
        groups.setdefault(period_key(date.fromisoformat(bar.date[:10]), interval), []).append(bar)
    return [merge(groups[day], day.isoformat()) for day in sorted(groups)]


def has_month_gap(bars: list[Bar], since: str) -> bool:
    months = [int(b.date[:4]) * 12 + int(b.date[5:7]) for b in bars if b.date >= since]
    return any(b - a > 1 for a, b in zip(months, months[1:]))


def fill_months(monthly: list[Bar], daily: list[Bar]) -> list[Bar]:
    """Fill months the feed skipped with months built from its own daily bars."""
    if not monthly or not daily:
        return monthly
    have = {bar.date[:7]: bar for bar in monthly}
    first_full = daily[0].date[:7]
    for bar in regroup(daily, "1mo"):
        key = bar.date[:7]
        if key > first_full and key > monthly[0].date[:7] and key not in have:
            have[key] = bar
    return [have[key] for key in sorted(have)]
