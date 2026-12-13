"""Canonical UTC clock and market-session calendar.

Internal timestamps and event-log times are always UTC. Session boundaries map
explicitly: NYSE equity days use America/New_York dates; crypto uses UTC days.
Denver is retained only as a display alias for the paper desk calendar day —
breaker resets use the equity session calendar (NY) for stocks and UTC for crypto.
"""

from __future__ import annotations

from datetime import datetime, timezone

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


def session_zone(symbol: str):
    return UTC if is_crypto_symbol(symbol) else _NY


def session_day(symbol: str, now: datetime | None = None) -> str:
    """Market calendar day for bar boundaries and session resets."""
    return utc_now(now).astimezone(session_zone(symbol)).date().isoformat()


def desk_calendar_day(now: datetime | None = None) -> str:
    """Human desk day (America/Denver) for UI labels only — not for fills."""
    return utc_now(now).astimezone(_DENVER).date().isoformat()


def next_session_day(symbol: str, day: str) -> str:
    """Next calendar date string after ``day`` (ISO). Simple +1 day; weekends OK for paper."""
    from datetime import date, timedelta

    stamp = date.fromisoformat(str(day)[:10])
    return (stamp + timedelta(days=1)).isoformat()


def bar_is_forming(symbol: str, bar_date: str, now: datetime | None = None) -> bool:
    return str(bar_date)[:10] >= session_day(symbol, now)
