"""Pure fill accounting shared by live OMS fills, EventLog replay, and the replay backtest.

Two styles, chosen by the product:

* ``cash``     Fully funded long. Cash falls by notional + fee, rises by notional - fee.
               ``cost`` is the fee-inclusive cost basis; ``avg_price`` is cost / shares.
* ``contract`` Futures. Cash only pays fees at entry and realises P/L at exit
               (qty x multiplier x price change). ``cost`` is the entry notional and
               ``avg_price`` is the quantity-weighted entry price. Margin is checked
               before the order, not deducted from cash.

No I/O and no globals, so the same inputs always give the same books.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from paper_trader.instruments import InstrumentSpec, fee_for

EPS = 1e-12


@dataclass(frozen=True)
class Ledger:
    cash: float
    shares: float = 0.0
    avg_price: float = 0.0
    cost: float = 0.0


@dataclass(frozen=True)
class FillAccount:
    ledger: Ledger
    qty: float
    price: float
    fee: float
    notional: float
    realized_pnl: float
    accounting: str


def affordable_qty(cash: float, price: float, spec: InstrumentSpec, default_fee_bps: float) -> float:
    """Largest quantity the account can open. Whole contracts for futures."""
    if not (cash > 0 and price > 0 and math.isfinite(price)):
        return 0.0
    if spec.is_contract:
        per_contract = price * spec.multiplier * spec.margin_pct + spec.fee_per_contract
        return float(math.floor(cash / per_contract + 1e-9)) if per_contract > 0 else 0.0
    unit = price * (1.0 + _fee_rate(spec, default_fee_bps))
    return cash / unit if unit > 0 else 0.0


def _fee_rate(spec: InstrumentSpec, default_fee_bps: float) -> float:
    bps = spec.fee_bps if spec.fee_bps is not None else default_fee_bps
    return float(bps) / 10_000.0


def apply_fill(
    ledger: Ledger,
    side: str,
    qty: float,
    price: float,
    spec: InstrumentSpec,
    default_fee_bps: float,
    *,
    fee: float | None = None,
) -> FillAccount:
    """Return the books after one fill. ``fee`` is the recorded fee (replay); None computes it."""
    if side not in {"buy", "sell"}:
        raise ValueError("side must be buy or sell")
    if not (math.isfinite(price) and price > 0):
        raise ValueError("fill price must be positive")
    contract = spec.is_contract
    qty = float(qty)
    if side == "sell":
        qty = min(qty, ledger.shares)
    if qty <= EPS:
        return FillAccount(ledger, 0.0, price, 0.0, 0.0, 0.0, spec.accounting)
    value = qty * price * spec.multiplier
    charged = float(fee) if fee is not None else fee_for(qty, price, spec, default_fee_bps)

    if side == "buy":
        shares = ledger.shares + qty
        if contract:
            cost = ledger.cost + value
            avg = cost / (shares * spec.multiplier)
            cash = ledger.cash - charged
        else:
            cost = ledger.cost + value + charged
            avg = cost / shares if shares else 0.0
            cash = ledger.cash - value - charged
        return FillAccount(Ledger(cash, shares, avg, cost), qty, price, charged, value, 0.0, spec.accounting)

    fraction = qty / ledger.shares if ledger.shares > 0 else 1.0
    released = ledger.cost * fraction
    shares = ledger.shares - qty
    if contract:
        realized = qty * spec.multiplier * (price - ledger.avg_price) - charged
        cash = ledger.cash + realized
    else:
        proceeds = value - charged
        realized = proceeds - released
        cash = ledger.cash + proceeds
    if shares <= EPS:
        return FillAccount(Ledger(cash, 0.0, 0.0, 0.0), qty, price, charged, value, realized, spec.accounting)
    remaining_cost = ledger.cost - released
    avg = ledger.avg_price if contract else remaining_cost / shares
    return FillAccount(Ledger(cash, shares, avg, remaining_cost), qty, price, charged, value, realized, spec.accounting)


def mark_equity(ledger: Ledger, last: float, spec: InstrumentSpec) -> float:
    """Account equity at ``last``. Futures mark unrealised P/L; cash products mark the shares."""
    if ledger.shares <= 0 or not (last > 0):
        return ledger.cash
    if spec.is_contract:
        return ledger.cash + ledger.shares * spec.multiplier * (last - ledger.avg_price)
    return ledger.cash + ledger.shares * last


def unrealized_pnl(ledger: Ledger, last: float, spec: InstrumentSpec) -> float:
    if ledger.shares <= 0 or not (last > 0):
        return 0.0
    if spec.is_contract:
        return ledger.shares * spec.multiplier * (last - ledger.avg_price)
    return ledger.shares * last - ledger.cost


def drawdown(curve: list[float]) -> float:
    """Peak-to-trough fraction of the equity curve (0..1)."""
    peak = 0.0
    worst = 0.0
    for value in curve:
        peak = max(peak, value)
        if peak > 0:
            worst = max(worst, (peak - value) / peak)
    return worst
