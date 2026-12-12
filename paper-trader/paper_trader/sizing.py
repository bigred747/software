"""Volatility-normalized position sizing (PRO_RISK / EDGE_TRAIL).

q = min( (0.01 * E) / (2.5 * ATR_14) , (W_max * E) / P_est )
then adjust for fees and estimated slippage so cash covers the buy.
"""

from __future__ import annotations

from paper_trader.indicators import atr as atr_series
from paper_trader.model import Bar

PRO_RISK = 0.01
EDGE_TRAIL = 2.5
W_MAX = 0.20  # max 20% NAV concentration per name


def atr14(bars: list[Bar]) -> float | None:
    if len(bars) < 15:
        return None
    highs = [bar.high for bar in bars]
    lows = [bar.low for bar in bars]
    closes = [bar.close for bar in bars]
    series = atr_series(highs, lows, closes, 14)
    value = series[-1]
    return float(value) if value is not None and value > 0 else None


def size_shares(
    *,
    equity: float,
    price: float,
    bars: list[Bar],
    fee_bps: float = 5.0,
    slip_bps: float = 5.0,
    risk_pct: float = PRO_RISK,
    trail_mult: float = EDGE_TRAIL,
    w_max: float = W_MAX,
    cash: float | None = None,
) -> dict[str, float | None]:
    """Return sized qty and diagnostics. Never all-in by default."""
    if not (equity > 0 and price > 0):
        return {"qty": 0.0, "atr": None, "stop_dist": None, "risk_cash": None, "cap_reason": "no_equity_or_price"}
    atr = atr14(bars)
    fee_rate = float(fee_bps) / 10_000.0
    slip_rate = float(slip_bps) / 10_000.0
    p_est = price * (1.0 + slip_rate)
    risk_cash = equity * float(risk_pct)
    stop_dist = (float(trail_mult) * atr) if atr else None
    by_risk = (risk_cash / stop_dist) if stop_dist and stop_dist > 0 else 0.0
    by_conc = (float(w_max) * equity) / p_est
    raw = min(by_risk, by_conc) if by_risk > 0 else by_conc
    # Cash constraint including fees.
    spendable = float(cash) if cash is not None and cash >= 0 else equity
    by_cash = spendable / (p_est * (1.0 + fee_rate))
    qty = max(0.0, min(raw, by_cash))
    reason = "ok"
    if by_risk <= 0:
        reason = "no_atr_used_concentration"
    if qty <= 0:
        reason = "zero"
    elif qty == by_cash and by_cash < raw:
        reason = "cash_cap"
    elif by_risk > 0 and abs(qty - by_risk) < 1e-12:
        reason = "atr_risk"
    elif abs(qty - by_conc) < 1e-12:
        reason = "concentration"
    return {
        "qty": float(qty),
        "atr": atr,
        "stop_dist": stop_dist,
        "risk_cash": risk_cash,
        "cap_reason": reason,
        "p_est": p_est,
    }
