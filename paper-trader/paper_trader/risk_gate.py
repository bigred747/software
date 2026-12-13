"""Independent pre-trade RiskGate. Vetoes order intents before OMS entry."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from typing import Any

from paper_trader.model import Bar
from paper_trader.sizing import W_MAX

# Defaults (paper institutional floor).
DD_MAX = 0.10
DAY_LOSS_MAX = 0.05
VOL_SPIKE = 2.0
STALE_MS = 60_000
ERR_RATE_MAX = 0.35
MAX_OPEN_ORDERS = 8
MAX_SLIP_BPS = 50.0
MAX_SPREAD_BPS = 100.0


@dataclass
class RiskConfig:
    dd_max: float = DD_MAX
    day_loss_max: float = DAY_LOSS_MAX
    w_max: float = W_MAX
    vol_spike: float = VOL_SPIKE
    stale_ms: int = STALE_MS
    err_rate_max: float = ERR_RATE_MAX
    max_open_orders: int = MAX_OPEN_ORDERS
    max_slip_bps: float = MAX_SLIP_BPS
    max_spread_bps: float = MAX_SPREAD_BPS


VOL_SPIKE_BOUNDS = (1.5, 3.0)


def apply_live_parameters(config: RiskConfig, live: Any) -> RiskConfig:
    """Return ``config`` with the champion's volatility and slippage limits applied.

    The champion may move the volatility spike limit inside a bounded band and may tighten the slippage
    cap. It cannot raise the slippage cap, and it never touches the drawdown, day-loss, or concentration
    limits.
    """
    low, high = VOL_SPIKE_BOUNDS
    vol = min(high, max(low, float(getattr(live, "vol_spike", config.vol_spike))))
    slip = min(MAX_SLIP_BPS, max(1.0, float(getattr(live, "max_slip_bps", config.max_slip_bps))))
    return replace(config, vol_spike=vol, max_slip_bps=slip)


@dataclass
class RiskDecision:
    ok: bool
    reasons: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "reasons": list(self.reasons)}


@dataclass
class RiskState:
    peak_equity: float = 0.0
    day_start_equity: float = 0.0
    day: str = ""
    api_errors: int = 0
    api_calls: int = 0
    open_orders: int = 0
    live_mode_attempt: bool = False
    active: str = ""
    books: dict = field(default_factory=dict)

    def use_book(self, symbol: str) -> None:
        """Each market is its own $ account, so its peak and day start never mix with another market's."""
        if symbol == self.active:
            return
        self.books[self.active] = (self.peak_equity, self.day_start_equity, self.day)
        self.peak_equity, self.day_start_equity, self.day = self.books.get(symbol, (0.0, 0.0, ""))
        self.active = symbol

    def note_api(self, ok: bool) -> None:
        self.api_calls += 1
        if not ok:
            self.api_errors += 1

    def error_rate(self) -> float:
        if self.api_calls <= 0:
            return 0.0
        return self.api_errors / self.api_calls

    def observe_equity(self, equity: float, day: str, symbol: str = "") -> None:
        self.use_book(symbol)
        if day != self.day:
            self.day = day
            self.day_start_equity = equity
            # Peak carries across days for peak-to-trough DD.
        if equity > self.peak_equity:
            self.peak_equity = equity


def atr_spike_ratio(bars: list[Bar]) -> float | None:
    if len(bars) < 25:
        return None
    from paper_trader.indicators import atr

    highs = [b.high for b in bars]
    lows = [b.low for b in bars]
    closes = [b.close for b in bars]
    a5 = atr(highs, lows, closes, 5)[-1]
    a20 = atr(highs, lows, closes, 20)[-1]
    if a5 is None or a20 is None or a20 <= 0:
        return None
    return float(a5) / float(a20)


class RiskGate:
    def __init__(self, config: RiskConfig | None = None) -> None:
        self.config = config or RiskConfig()
        self.state = RiskState()

    def apply_live(self, live: Any) -> RiskConfig:
        """Adopt the verified champion's limits. Called at start and after every retrain."""
        self.config = apply_live_parameters(self.config, live)
        return self.config

    def veto(
        self,
        *,
        side: str,
        equity: float,
        position_value: float = 0.0,
        quote_age_ms: float | None = None,
        max_quote_age_ms: float | None = None,
        spread_bps: float | None = None,
        slip_bps: float | None = None,
        bars: list[Bar] | None = None,
        open_orders: int | None = None,
        live_mode_attempt: bool = False,
        day: str = "",
        symbol: str = "",
    ) -> RiskDecision:
        reasons: list[str] = []
        cfg = self.config
        if day:
            self.state.observe_equity(equity, day, symbol)
        else:
            self.state.use_book(symbol)
            if equity > self.state.peak_equity:
                self.state.peak_equity = equity

        if live_mode_attempt or self.state.live_mode_attempt:
            reasons.append("live_mode_refused")

        peak = self.state.peak_equity or equity
        if peak > 0 and equity <= peak * (1.0 - cfg.dd_max):
            reasons.append(f"peak_drawdown>{cfg.dd_max:.0%}")

        start = self.state.day_start_equity or equity
        if start > 0 and equity <= start * (1.0 - cfg.day_loss_max):
            reasons.append(f"day_loss>{cfg.day_loss_max:.0%}")

        if equity > 0 and position_value > 0:
            weight = position_value / equity
            if weight > cfg.w_max + 1e-12:
                reasons.append(f"concentration>{cfg.w_max:.0%}")

        open_count = self.state.open_orders if open_orders is None else open_orders
        if open_count >= cfg.max_open_orders and side == "buy":
            reasons.append("max_open_orders")

        stale_limit = max_quote_age_ms if max_quote_age_ms and max_quote_age_ms > 0 else cfg.stale_ms
        if quote_age_ms is not None and quote_age_ms > stale_limit:
            reasons.append("stale_quote")

        if spread_bps is not None and spread_bps > cfg.max_spread_bps:
            reasons.append("spread_cap")

        if slip_bps is not None and slip_bps > cfg.max_slip_bps:
            reasons.append("slip_cap")

        if bars:
            ratio = atr_spike_ratio(bars)
            if ratio is not None and ratio > cfg.vol_spike and side == "buy":
                reasons.append("vol_spike")

        if self.state.error_rate() > cfg.err_rate_max:
            reasons.append("api_error_rate")

        # Buys blocked on risk; sells still allowed unless live attempt.
        if side == "sell":
            hard = [r for r in reasons if r == "live_mode_refused"]
            return RiskDecision(ok=not hard, reasons=hard)

        return RiskDecision(ok=not reasons, reasons=reasons)
