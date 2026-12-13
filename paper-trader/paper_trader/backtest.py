"""Long-only replay. Signals use the completed bar and fill on the next open."""

from __future__ import annotations

from dataclasses import dataclass

from paper_trader.accounting import Ledger, apply_fill, drawdown, mark_equity
from paper_trader.indicators import rsi, sma, squeeze_marks
from paper_trader.instruments import InstrumentSpec, spec_for
from paper_trader.model import Bar, Params, Trade, validate_bars, validate_params


@dataclass
class Result:
    trades: list[Trade]
    cash: float
    shares: float
    entry_price: float | None
    entry_date: str | None
    pending: str | None
    equity_curve: list[tuple[str, float]]
    last_fast: float | None
    last_slow: float | None
    last_rsi: float | None
    last_close: float | None
    start_cash: float
    multiplier: float = 1.0
    contract: bool = False
    cost: float = 0.0


def max_drawdown(values: list[float]) -> float:
    return drawdown(values)


def run_backtest(
    bars: list[Bar],
    params: Params,
    end: int | None = None,
    manual: dict[int, str] | None = None,
    close_orders: list[tuple] | None = None,
    halt_days: set[str] | None = None,
    symbol: str = "",
    auto_after: str | None = None,
) -> Result:
    """Replay. Fills tagged "contract" in ``close_orders`` use futures accounting for ``symbol``;
    untagged fills (including every pre-existing journal entry) keep the original 1x fractional books.

    ``auto_after`` is the last date on which the replay itself may open or close positions from
    strategy signals or the percent stop. Later bars change the book only through ``close_orders``
    (desk/OMS fills); signals are still computed so the desk can show and act on them."""
    validate_params(params)
    if end is None:
        end = len(bars)
    if end < 1 or end > len(bars):
        raise ValueError("Replay length is outside the market history")
    view = bars[:end]
    validate_bars(view)
    closes = [bar.close for bar in view]
    fast = sma(closes, params.fast)
    slow = sma(closes, params.slow)
    rsi_values = rsi(closes, params.rsi_period) if params.rsi_period else [None] * len(view)
    squeeze_buys, squeeze_sells, _squeeze = squeeze_marks(
        [bar.high for bar in view],
        [bar.low for bar in view],
        closes,
    )
    fee_rate = params.fee_bps / 10_000.0
    stop_fraction = params.stop_pct / 100.0
    cash = params.cash
    shares = 0.0
    entry_price: float | None = None
    entry_date: str | None = None
    cost = 0.0
    pending: str | None = None
    pending_reason = "signal"
    trades: list[Trade] = []
    curve: list[tuple[str, float]] = []
    orders = manual or {}
    fills = close_orders or []
    halts = halt_days or set()
    contract_spec: InstrumentSpec | None = None
    if symbol:
        candidate = spec_for(symbol)
        contract_spec = candidate if candidate.is_contract else None
    cspec: InstrumentSpec | None = None

    for index, bar in enumerate(view):
        halted = bar.date in halts
        manual_side = orders.get(index)
        auto = auto_after is None or bar.date <= auto_after
        if not auto:
            pending = None
            manual_side = None
        if halted and pending == "buy":
            pending = None
        if manual_side == "buy" and shares == 0 and cash > 0 and not halted:
            shares, cash, cost, entry_price = _open_long(cash, bar.open, fee_rate)
            entry_date = bar.date
            pending = None
        elif manual_side == "sell" and shares > 0 and entry_price is not None:
            cash, pnl = _close(cash, shares, bar.open, fee_rate, cost, entry_price, cspec)
            trades.append(
                Trade(entry_date or bar.date, bar.date, entry_price, bar.open, shares, pnl, "trade")
            )
            shares = 0.0
            entry_price = None
            cspec = None
            entry_date = None
            cost = 0.0
            pending = None
        elif pending == "buy" and shares == 0 and cash > 0:
            shares, cash, cost, entry_price = _open_long(cash, bar.open, fee_rate)
            entry_date = bar.date
            pending = None
        elif pending == "sell" and shares > 0 and entry_price is not None:
            cash, pnl = _close(cash, shares, bar.open, fee_rate, cost, entry_price, cspec)
            trades.append(
                Trade(entry_date or bar.date, bar.date, entry_price, bar.open, shares, pnl, pending_reason)
            )
            shares = 0.0
            entry_price = None
            cspec = None
            entry_date = None
            cost = 0.0
            pending = None

        if auto and shares > 0 and stop_fraction > 0 and entry_price is not None:
            stop_price = entry_price * (1 - stop_fraction)
            if bar.low <= stop_price:
                exit_price = bar.open if bar.open < stop_price else stop_price
                cash, pnl = _close(cash, shares, exit_price, fee_rate, cost, entry_price, cspec)
                trades.append(
                    Trade(entry_date or bar.date, bar.date, entry_price, exit_price, shares, pnl, "stop")
                )
                shares = 0.0
                entry_price = None
                cspec = None
                entry_date = None
                cost = 0.0
                pending = None

        if (
            index > 0
            and fast[index] is not None
            and slow[index] is not None
            and fast[index - 1] is not None
            and slow[index - 1] is not None
        ):
            crossed_up = fast[index - 1] <= slow[index - 1] and fast[index] > slow[index]
            crossed_down = fast[index - 1] >= slow[index - 1] and fast[index] < slow[index]
            rsi_now = rsi_values[index]
            buy_blocked = (
                params.rsi_period > 0
                and rsi_now is not None
                and rsi_now >= params.rsi_buy_max
            )
            rsi_exit = (
                params.rsi_period > 0
                and rsi_now is not None
                and rsi_now >= params.rsi_sell_min
            )
            if crossed_up and shares == 0 and not buy_blocked:
                pending = "buy"
                pending_reason = "signal"
            elif shares > 0 and (crossed_down or rsi_exit):
                pending = "sell"
                pending_reason = "signal"
        if index in squeeze_buys and shares == 0:
            pending = "buy"
            pending_reason = "squeeze"
        elif index in squeeze_sells and shares > 0:
            pending = "sell"
            pending_reason = "squeeze"
        for item in [item for item in fills if item[0] == bar.date]:
            side = item[1]
            price = float(item[2]) if len(item) > 2 and item[2] else bar.close
            qty = float(item[3]) if len(item) > 3 and item[3] else None
            tagged = len(item) > 4 and item[4] == "contract" and contract_spec is not None
            executed = len(item) > 4 and item[4] in {"contract", "oms"}
            if side == "buy" and shares == 0 and cash > 0 and (not halted or executed):
                if tagged and qty:
                    done = apply_fill(Ledger(cash), "buy", qty, price, contract_spec, params.fee_bps)
                    shares, cash, cost, entry_price = done.qty, done.ledger.cash, done.ledger.cost, price
                    cspec = contract_spec
                else:
                    shares, cash, cost, entry_price = _open_long(cash, price, fee_rate, qty=qty)
                entry_date = bar.date
                pending = None
            elif side == "sell" and shares > 0 and entry_price is not None:
                sell_qty = min(shares, qty) if qty and qty > 0 else shares
                if sell_qty < shares - 1e-12:
                    # Partial sell: close a slice of cost basis.
                    frac = sell_qty / shares
                    slice_cost = cost * frac
                    cash, pnl = _close(cash, sell_qty, price, fee_rate, slice_cost, entry_price, cspec)
                    trades.append(
                        Trade(entry_date or bar.date, bar.date, entry_price, price, sell_qty, pnl, "trade")
                    )
                    shares -= sell_qty
                    cost -= slice_cost
                else:
                    cash, pnl = _close(cash, shares, price, fee_rate, cost, entry_price, cspec)
                    trades.append(
                        Trade(entry_date or bar.date, bar.date, entry_price, price, shares, pnl, "trade")
                    )
                    shares = 0.0
                    entry_price = None
                    cspec = None
                    entry_date = None
                    cost = 0.0
                    pending = None
        if halted and pending == "buy":
            pending = None
        curve.append((bar.date, _mark(cash, shares, bar.close, cost, entry_price, cspec)))

    return Result(
        trades=trades,
        cash=cash,
        shares=shares,
        entry_price=entry_price,
        entry_date=entry_date,
        pending=pending,
        equity_curve=curve,
        last_fast=fast[-1] if fast else None,
        last_slow=slow[-1] if slow else None,
        last_rsi=rsi_values[-1] if rsi_values else None,
        last_close=view[-1].close,
        start_cash=params.cash,
        multiplier=cspec.multiplier if cspec else 1.0,
        contract=cspec is not None,
        cost=cost,
    )


def signal_name(result: Result) -> str:
    if result.pending == "buy":
        return "BUY"
    if result.pending == "sell":
        return "SELL"
    if result.shares > 0:
        return "HOLD LONG"
    return "HOLD"


def present(result: Result, symbol: str, total_bars: int, params: Params, cursor: int) -> dict:
    ending = result.equity_curve[-1][1] if result.equity_curve else result.start_cash
    wins = [trade for trade in result.trades if trade.pnl > 0]
    losses = [trade for trade in result.trades if trade.pnl < 0]
    gross_profit = sum(trade.pnl for trade in wins)
    gross_loss = -sum(trade.pnl for trade in losses)
    profit_factor = None if gross_loss == 0 else gross_profit / gross_loss
    points: list[dict[str, float | str]] = []
    for trade in result.trades:
        points.append({"date": trade.entry_date, "price": trade.entry_price, "side": "buy"})
        points.append({"date": trade.exit_date, "price": trade.exit_price, "side": "sell"})
    if result.shares > 0 and result.entry_date and result.entry_price is not None:
        points.append({"date": result.entry_date, "price": result.entry_price, "side": "buy"})
    open_pnl = 0.0
    if result.shares > 0 and result.entry_price is not None and result.last_close is not None:
        open_pnl = result.shares * result.multiplier * (result.last_close - result.entry_price)
    return {
        "symbol": symbol,
        "cursor": cursor,
        "total_bars": total_bars,
        "cash": result.cash,
        "shares": result.shares,
        "entry_price": result.entry_price,
        "entry_date": result.entry_date,
        "equity": ending,
        "start_cash": result.start_cash,
        "return_pct": (ending / result.start_cash - 1.0) * 100.0 if result.start_cash else 0.0,
        "max_drawdown_pct": max_drawdown([value for _, value in result.equity_curve]) * 100.0,
        "pending": result.pending,
        "signal": signal_name(result),
        "fast": result.last_fast,
        "slow": result.last_slow,
        "rsi": result.last_rsi,
        "last_close": result.last_close,
        "last_date": result.equity_curve[-1][0] if result.equity_curve else None,
        "open_pnl": open_pnl,
        "cost": result.cost,
        "multiplier": result.multiplier,
        "contract": result.contract,
        "accounting": "contract" if result.contract else "cash",
        "trades": [trade.to_dict() for trade in result.trades],
        "trade_count": len(result.trades),
        "win_rate_pct": (len(wins) / len(result.trades) * 100.0) if result.trades else 0.0,
        "profit_factor": profit_factor,
        "equity_curve": [{"date": day, "equity": value} for day, value in result.equity_curve],
        "markers": points,
        "params": params.to_dict(),
        "finished": cursor >= total_bars,
        "mode": "paper",
        "paper": True,
    }


def _open_long(
    cash: float,
    price: float,
    fee_rate: float,
    qty: float | None = None,
) -> tuple[float, float, float, float]:
    """Open a long. When qty is set, use ATR/OMS size; otherwise legacy all-cash."""
    if qty is not None and qty > 0:
        shares = float(qty)
        notional = shares * price
        fee = notional * fee_rate
        spent = notional + fee
        if spent > cash and price > 0:
            shares = cash / (price * (1.0 + fee_rate))
            notional = shares * price
            fee = notional * fee_rate
            spent = notional + fee
        return shares, cash - spent, spent, price
    shares = cash / (price * (1.0 + fee_rate))
    notional = shares * price
    fee = notional * fee_rate
    spent = notional + fee
    return shares, cash - spent, spent, price


def _close_long(
    cash: float, shares: float, price: float, fee_rate: float, cost: float
) -> tuple[float, float]:
    notional = shares * price
    fee = notional * fee_rate
    proceeds = notional - fee
    return cash + proceeds, proceeds - cost


def _close(
    cash: float,
    shares: float,
    price: float,
    fee_rate: float,
    cost: float,
    entry_price: float | None,
    cspec: InstrumentSpec | None,
) -> tuple[float, float]:
    """Close ``shares`` and return (cash, realised P/L) under the position's own accounting."""
    if cspec is None or entry_price is None:
        return _close_long(cash, shares, price, fee_rate, cost)
    done = apply_fill(
        Ledger(cash, shares, entry_price, cost), "sell", shares, price, cspec, fee_rate * 10_000.0
    )
    return done.ledger.cash, done.realized_pnl


def _mark(
    cash: float,
    shares: float,
    last: float,
    cost: float,
    entry_price: float | None,
    cspec: InstrumentSpec | None,
) -> float:
    if cspec is None or entry_price is None:
        return cash + shares * last
    return mark_equity(Ledger(cash, shares, entry_price, cost), last, cspec)
