"""Shadow paper fills from a real bid and ask. Missing quotes stay unread.

A buy lifts the ask and a sell hits the bid, then the paper slip is applied.
When bid or ask is missing, the fill stays on the last trade and the existing
5 basis-point slip. No spread is invented.
"""

from __future__ import annotations

from typing import Any

PAPER_SLIP_BPS = 5.0


def _positive(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number or number <= 0:
        return None
    return number


def adaptive_limit(bid: Any, ask: Any, side: str) -> float | None:
    """Peg a limit near the touch: bid + 0.40 * spread for a buy, the mirror for a sell."""
    bid_n = _positive(bid)
    ask_n = _positive(ask)
    if bid_n is None or ask_n is None or ask_n < bid_n:
        return None
    width = ask_n - bid_n
    if str(side).lower() == "sell":
        return round(ask_n - 0.40 * width, 4)
    return round(bid_n + 0.40 * width, 4)


def shadow_fill(
    side: str,
    last: Any,
    bid: Any = None,
    ask: Any = None,
    slip_bps: float = PAPER_SLIP_BPS,
) -> dict[str, Any]:
    """Return a shadow fill. spread_status is unread when bid or ask is missing."""
    last_n = _positive(last)
    bid_n = _positive(bid)
    ask_n = _positive(ask)
    slip = max(0.0, float(slip_bps)) / 10_000.0
    side_n = "sell" if str(side).lower() == "sell" else "buy"
    if bid_n is not None and ask_n is not None and ask_n >= bid_n and last_n is not None:
        touch = ask_n if side_n == "buy" else bid_n
        price = touch * (1 + slip) if side_n == "buy" else touch * (1 - slip)
        mid = (bid_n + ask_n) / 2.0
        slip_vs_mid = abs(price - mid) / mid * 10_000.0 if mid > 0 else None
        return {
            "price": price,
            "quote": last_n,
            "bid": bid_n,
            "ask": ask_n,
            "mid": mid,
            "slip_bps": slip_vs_mid,
            "spread_status": "measured",
            "source": "bid_ask",
        }
    if last_n is None:
        return {
            "price": None,
            "quote": None,
            "bid": bid_n,
            "ask": ask_n,
            "mid": None,
            "slip_bps": None,
            "spread_status": "unread",
            "source": "missing",
        }
    price = last_n * (1 + slip) if side_n == "buy" else last_n * (1 - slip)
    return {
        "price": price,
        "quote": last_n,
        "bid": None,
        "ask": None,
        "mid": None,
        "slip_bps": float(slip_bps),
        "spread_status": "unread",
        "source": "last_trade",
    }
