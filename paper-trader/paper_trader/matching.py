"""Pure MatchingSimulator: path-dependent OHLC fills for paper OMS.

Replaces last-close-only ticket_decision for working-order evaluation.
Supports partial fills when ``qty`` and ``fill_qty`` are present.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from paper_trader.model import Bar


@dataclass(frozen=True)
class MatchResult:
    fills: bool
    price: float
    triggered: bool
    filled_qty: float = 0.0
    remaining_qty: float = 0.0
    reason: str = ""


def slip_price(reference: float, side: str, slip_bps: float) -> float:
    slip = float(slip_bps) / 10_000.0
    if side == "buy":
        return reference * (1.0 + slip)
    return reference * (1.0 - slip)


def ticket_decision(ticket: dict, last: float, market_price: float) -> tuple[bool, float, bool]:
    """Backward-compatible wrapper: (fills, price, triggered) on a single print."""
    result = match_on_print(ticket, last, market_price)
    return result.fills, result.price, result.triggered


def match_on_print(ticket: dict, last: float, market_price: float) -> MatchResult:
    side = str(ticket.get("side") or "")
    kind = str(ticket.get("kind") or "market")
    limit = float(ticket.get("limit") or 0)
    stop = float(ticket.get("stop") or 0)
    qty = float(ticket.get("qty") or ticket.get("remaining_qty") or 0)
    buy = side == "buy"
    if kind == "market":
        return MatchResult(True, market_price, False, qty, 0.0, "market")
    if kind == "limit":
        reached = last <= limit if buy else last >= limit
        price = min(last, limit) if buy else max(last, limit)
        return MatchResult(reached, price if reached else 0.0, False, qty if reached else 0.0, 0.0 if reached else qty, "limit")
    stop_hit = last >= stop if buy else last <= stop
    if kind == "stop":
        return MatchResult(stop_hit, market_price if stop_hit else 0.0, stop_hit, qty if stop_hit else 0.0, 0.0 if stop_hit else qty, "stop")
    triggered = bool(ticket.get("triggered")) or stop_hit
    if not triggered:
        return MatchResult(False, 0.0, False, 0.0, qty, "stop_limit_wait")
    reached = last <= limit if buy else last >= limit
    price = min(last, limit) if buy else max(last, limit)
    return MatchResult(reached, price if reached else 0.0, True, qty if reached else 0.0, 0.0 if reached else qty, "stop_limit")


def match_bar_path(
    ticket: dict,
    bar: Bar,
    *,
    slip_bps: float = 5.0,
    fill_policy: str = "path",
) -> MatchResult:
    """Path-dependent match across a bar's OHLC.

    Sweep order for long-only paper desk:
      open → (high then low if close>=open else low then high) → close
    Market / next_open policies fill at open ± slip once the execution bar arrives.
    """
    side = str(ticket.get("side") or "")
    kind = str(ticket.get("kind") or "market")
    qty = float(ticket.get("qty") or ticket.get("remaining_qty") or 0)
    policy = str(ticket.get("fill_policy") or fill_policy)
    buy = side == "buy"

    if policy == "next_open" or kind == "market":
        # Market and next-open marketable orders fill at the bar open ± slip.
        price = slip_price(bar.open, side, slip_bps)
        if kind == "limit":
            limit = float(ticket.get("limit") or 0)
            # Marketable limit at open only if open is within limit.
            ok = bar.open <= limit if buy else bar.open >= limit
            if not ok:
                # Fall through to path for resting limits.
                return _path_limit_or_stop(ticket, bar, slip_bps=slip_bps)
            price = min(bar.open, limit) if buy else max(bar.open, limit)
            return MatchResult(True, price, False, qty, 0.0, "next_open_limit")
        if kind in {"stop", "stop_limit"}:
            return _path_limit_or_stop(ticket, bar, slip_bps=slip_bps)
        return MatchResult(True, price, False, qty, 0.0, "next_open")

    return _path_limit_or_stop(ticket, bar, slip_bps=slip_bps)


def _path_points(bar: Bar) -> list[float]:
    if bar.close >= bar.open:
        return [bar.open, bar.high, bar.low, bar.close]
    return [bar.open, bar.low, bar.high, bar.close]


def _path_limit_or_stop(ticket: dict, bar: Bar, *, slip_bps: float) -> MatchResult:
    side = str(ticket.get("side") or "")
    kind = str(ticket.get("kind") or "market")
    limit = float(ticket.get("limit") or 0)
    stop = float(ticket.get("stop") or 0)
    qty = float(ticket.get("qty") or ticket.get("remaining_qty") or 0)
    buy = side == "buy"
    triggered = bool(ticket.get("triggered"))
    points = _path_points(bar)

    if kind == "market":
        price = slip_price(bar.open, side, slip_bps)
        return MatchResult(True, price, False, qty, 0.0, "market_path")

    if kind == "limit":
        for px in points:
            hit = px <= limit if buy else px >= limit
            if hit:
                fill_px = min(px, limit) if buy else max(px, limit)
                return MatchResult(True, fill_px, False, qty, 0.0, "limit_path")
        return MatchResult(False, 0.0, False, 0.0, qty, "limit_rest")

    # stop / stop_limit: stop touch uses the extremes; stop_limit fill checks the
    # close (avoids ambiguous same-bar high→low paths that invent impossible prints).
    stop_touch = (bar.high >= stop) if buy else (bar.low <= stop)
    if kind == "stop":
        if triggered or stop_touch:
            raw = max(bar.close, stop) if buy else min(bar.close, stop)
            # Prefer the stop print; worsen by slip from the touch.
            touch = stop if stop_touch else bar.close
            price = slip_price(touch, side, slip_bps)
            return MatchResult(True, price, True, qty, 0.0, "stop_path")
        return MatchResult(False, 0.0, False, 0.0, qty, "stop_wait")
    # stop_limit
    if triggered or stop_touch:
        triggered = True
        reached = bar.close <= limit if buy else bar.close >= limit
        if reached:
            fill_px = min(bar.close, limit) if buy else max(bar.close, limit)
            return MatchResult(True, fill_px, True, qty, 0.0, "stop_limit_path")
        return MatchResult(False, 0.0, True, 0.0, qty, "stop_limit_rest")
    return MatchResult(False, 0.0, False, 0.0, qty, "stop_wait")


def apply_partial(ticket: dict, filled_qty: float) -> dict[str, Any]:
    """Return an updated ticket after a partial fill."""
    qty = float(ticket.get("qty") or 0)
    already = float(ticket.get("filled_qty") or 0)
    new_filled = already + filled_qty
    remaining = max(0.0, qty - new_filled) if qty > 0 else 0.0
    updated = dict(ticket)
    updated["filled_qty"] = new_filled
    updated["remaining_qty"] = remaining
    if qty > 0 and remaining <= 1e-12:
        updated["state"] = "FILLED"
    elif new_filled > 0:
        updated["state"] = "PARTIALLY_FILLED"
    return updated
