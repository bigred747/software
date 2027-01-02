"""Rung Desk: long-only multi-timeframe ATR trailing-zone strategy, plus order block alerts.

Mirrors web/ext_flow_engine.js. Closed bars only. Paper only.
"""

from __future__ import annotations

import math
import threading

from paper_trader.model import Bar

STRATEGY_ID = "rungdesk"
STRATEGY_NAME = "Rung Desk"
ATR_PERIOD = 28
ATR_FACTOR = 5.0
FIBS = (61.8, 78.6, 88.6)
RUNGS = (1, 2, 3, 4, 5)
MIN_READY = 3
ENTER_SHARE = 0.6
EXIT_SHARE = 0.4
MIN_BARS = 120
WARM = 90

_SEEN: list[str] = []
_LOCK = threading.Lock()


def atr_trail(bars: list[tuple[float, float, float]]) -> list[tuple[int, int, float] | None]:
    """bars are (high, low, close). Returns (direction, zone, trail) per bar or None while warming."""
    p = ATR_PERIOD
    out: list[tuple[int, int, float] | None] = [None] * len(bars)
    total = 0.0
    avg = None
    direction = 0
    trail = 0.0
    extreme = 0.0
    for i, (high, low, close) in enumerate(bars):
        span = high - low
        total += span
        if i >= p:
            total -= bars[i - p][0] - bars[i - p][1]
        if i < p - 1:
            continue
        prev_high, prev_low, prev_close = bars[i - 1]
        hi_lo = min(span, 1.5 * total / p)
        h_ref = high - prev_close if low <= prev_high else high - prev_close - 0.5 * (low - prev_high)
        l_ref = prev_close - low if high >= prev_low else prev_close - low - 0.5 * (prev_low - high)
        tr = max(hi_lo, h_ref, l_ref)
        avg = tr if avg is None else avg + (tr - avg) / p
        loss = ATR_FACTOR * avg
        if direction == 0:
            direction, trail, extreme = 1, close - loss, high
        elif direction > 0:
            if close > trail:
                trail, extreme = max(trail, close - loss), max(extreme, high)
            else:
                direction, trail, extreme = -1, close + loss, low
        elif close < trail:
            trail, extreme = min(trail, close + loss), min(extreme, low)
        else:
            direction, trail, extreme = 1, close - loss, high
        zone = 4
        for depth, fib in enumerate(FIBS):
            level = extreme + (trail - extreme) * fib / 100
            if (close > level) if direction > 0 else (close < level):
                zone = depth + 1
                break
        out[i] = (direction, zone, trail)
    return out


def rung_series(bars: list[tuple[float, float, float]], size: int) -> list:
    """Group `size` bars per rung bar. A rung value appears on the bar that completes it."""
    groups = []
    for start in range(0, len(bars) - size + 1, size):
        chunk = bars[start:start + size]
        groups.append((max(b[0] for b in chunk), min(b[1] for b in chunk), chunk[-1][2]))
    rows = atr_trail(groups)
    out: list = [None] * len(bars)
    held = None
    for i in range(len(bars)):
        if (i + 1) % size == 0:
            held = rows[(i + 1) // size - 1]
        out[i] = held
    return out


def rung_plan(bars: list[Bar]) -> dict:
    data = [(float(b.high), float(b.low), float(b.close)) for b in bars]
    series = [rung_series(data, size) for size in RUNGS]
    enter = [False] * len(data)
    leave = [False] * len(data)
    ready = longs = 0
    for i in range(len(data)):
        live = [rows[i] for rows in series if rows[i] is not None]
        ready = len(live)
        longs = sum(1 for row in live if row[0] > 0)
        base = series[0][i]
        if base is None or ready < MIN_READY:
            continue
        share = longs / ready
        enter[i] = base[0] > 0 and base[1] <= 2 and share >= ENTER_SHARE
        leave[i] = base[0] < 0 or base[1] >= 3 or share < EXIT_SHARE
    return {"enter": enter, "exit": leave, "ready": ready, "longs": longs, "base": series[0]}


def build(bars: list[Bar], closes: list[float], count: int):
    from paper_trader.strategy_board import _run_rule

    if count < MIN_BARS:
        return None, f"Needs at least {MIN_BARS} bars."
    plan = rung_plan(bars)
    run = _run_rule(bars, WARM, lambda i: {"stop": 0} if plan["enter"][i] else None, lambda i, _open: plan["exit"][i])
    run["agree"] = plan["longs"]
    run["rungs"] = plan["ready"]
    return run, ""


def _price(value) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError("Order block alert needs prices.") from None
    if not math.isfinite(number):
        raise ValueError("Order block alert needs prices.")
    return number


def handle(desk, method: str, path: str, query: dict, body: dict):
    if method != "POST" or path != "/api/flow/alert":
        return None
    from paper_trader import alert_dispatcher

    body = body or {}
    symbol = str(body.get("symbol") or "").strip()[:24]
    frame = str(body.get("frame") or "").strip()[:8]
    side = str(body.get("side") or "")
    confirmed = str(body.get("confirmed") or "").strip()[:24]
    if not symbol or not frame or not confirmed or side not in ("bull", "bear"):
        raise ValueError("Order block alert needs a symbol, timeframe, side, and bar.")
    high, low = _price(body.get("high")), _price(body.get("low"))
    key = f"{symbol}|{frame}|{side}|{confirmed}"
    with _LOCK:
        if key in _SEEN:
            return {"queued": False, "duplicate": True}
        _SEEN.append(key)
        del _SEEN[:-200]
    word = "Bullish" if side == "bull" else "Bearish"
    return alert_dispatcher.enqueue(
        "orderblock",
        {
            "title": f"{word} order block · {symbol} {frame}",
            "text": f"{word} order block confirmed on the {confirmed} close. Range {low:g} to {high:g}. Paper only. No order was sent.",
            "tone": "buy" if side == "bull" else "sell",
            "symbol": symbol,
            "price": (high + low) / 2,
        },
    )
