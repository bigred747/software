"""Per-product trading rules: tick, lot, multiplier, fees, slippage, margin, session.

Every number a fill depends on lives here as data, not as a constant scattered across
modules. Exchange facts (tick size, multiplier) come from the contract specs. Costs,
margin and quote-age limits are paper defaults and can be overridden at runtime.

Paper only. Nothing in this module talks to a broker.
"""

from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass, replace
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any, Final

LOG = logging.getLogger(__name__)

STOCK: Final = "stock"
ETF: Final = "etf"
FUTURE: Final = "future"
CRYPTO: Final = "crypto"

SESSION_24X7: Final = "24X7"
SESSION_NYSE: Final = "NYSE"
SESSION_GLOBEX: Final = "GLOBEX"

# Free Yahoo prints run about ten minutes behind in the regular session.
DELAYED_QUOTE_AGE_S: Final = 20 * 60.0
THIN_QUOTE_AGE_S: Final = 30 * 60.0
CRYPTO_QUOTE_AGE_S: Final = 5 * 60.0


class InstrumentError(ValueError):
    """An order breaks the contract rules for its product."""


@dataclass(frozen=True)
class InstrumentSpec:
    """Trading rules for one product."""

    symbol: str
    category: str
    tick_size: float
    qty_step: float
    min_qty: float
    multiplier: float = 1.0
    fee_bps: float | None = None
    fee_per_contract: float = 0.0
    slip_bps: float | None = None
    slip_ticks: float = 0.0
    margin_pct: float = 1.0
    session: str = SESSION_NYSE
    max_quote_age_s: float = THIN_QUOTE_AGE_S
    legacy_fractional: bool = False

    @property
    def is_contract(self) -> bool:
        """Futures: whole contracts, point value, margin accounting."""
        return self.category == FUTURE

    @property
    def accounting(self) -> str:
        return "contract" if self.is_contract else "cash"

    def to_view(self) -> dict[str, Any]:
        """Small, UI-safe description of the rules for this product."""
        return {
            "symbol": self.symbol,
            "category": self.category,
            "tick_size": self.tick_size,
            "qty_step": self.qty_step,
            "min_qty": self.min_qty,
            "multiplier": self.multiplier,
            "margin_pct": self.margin_pct,
            "fee_per_contract": self.fee_per_contract,
            "fee_bps": self.fee_bps,
            "slip_bps": self.slip_bps,
            "slip_ticks": self.slip_ticks,
            "session": self.session,
            "max_quote_age_s": self.max_quote_age_s,
            "contract": self.is_contract,
            "accounting": self.accounting,
        }


# (tick, multiplier, margin_pct, fee_per_contract, group) — exchange tick/point value;
# margin_pct and fee are paper approximations of broker initial margin and commissions.
_FUTURES: Final[dict[str, tuple[float, float, float, float]]] = {
    "ES": (0.25, 50.0, 0.06, 2.50),
    "NQ": (0.25, 20.0, 0.06, 2.50),
    "YM": (1.0, 5.0, 0.06, 2.50),
    "RTY": (0.10, 50.0, 0.07, 2.50),
    "MES": (0.25, 5.0, 0.06, 0.75),
    "MNQ": (0.25, 2.0, 0.06, 0.75),
    "MYM": (1.0, 0.5, 0.06, 0.75),
    "M2K": (0.10, 5.0, 0.07, 0.75),
    "CL": (0.01, 1000.0, 0.09, 2.50),
    "MCL": (0.01, 100.0, 0.09, 0.75),
    "NG": (0.001, 10000.0, 0.12, 2.50),
    "GC": (0.10, 100.0, 0.06, 2.50),
    "MGC": (0.10, 10.0, 0.06, 0.75),
    "SI": (0.005, 5000.0, 0.10, 2.50),
    "HG": (0.0005, 25000.0, 0.07, 2.50),
    "ZB": (1.0 / 32.0, 1000.0, 0.03, 2.50),
    "ZN": (1.0 / 64.0, 1000.0, 0.02, 2.50),
    "ZF": (1.0 / 128.0, 1000.0, 0.015, 2.50),
    "ZT": (1.0 / 256.0, 2000.0, 0.01, 2.50),
    "6E": (0.00005, 125000.0, 0.03, 2.50),
    "6J": (0.0000005, 12500000.0, 0.03, 2.50),
    "6B": (0.0001, 62500.0, 0.03, 2.50),
    "6A": (0.0001, 100000.0, 0.03, 2.50),
    "6C": (0.00005, 100000.0, 0.03, 2.50),
    "ZC": (0.25, 50.0, 0.05, 2.50),
    "ZS": (0.25, 50.0, 0.05, 2.50),
    "ZW": (0.25, 50.0, 0.06, 2.50),
    "LE": (0.025, 400.0, 0.05, 2.50),
    "HE": (0.025, 400.0, 0.05, 2.50),
}
_FUTURE_DEFAULT: Final = (0.01, 1.0, 0.07, 2.50)

_OVERRIDES: dict[str, dict[str, Any]] = {}


def _category_for(symbol: str, hint: str | None) -> str:
    if hint:
        kind = hint.strip().lower()
        if kind in {STOCK, ETF, FUTURE, CRYPTO}:
            return kind
    text = str(symbol or "").upper()
    if text.endswith("-USD"):
        return CRYPTO
    if text in _FUTURES:
        return FUTURE
    try:
        from paper_trader.samples import market_row

        return str(market_row(text)["category"]).lower()
    except (ValueError, KeyError, OSError):
        return STOCK


def _crypto_tick(price: float | None) -> float:
    if price is None or not math.isfinite(price) or price <= 0:
        return 0.01
    if price >= 1000:
        return 0.01
    if price >= 10:
        return 0.01
    if price >= 1:
        return 0.0001
    if price >= 0.01:
        return 0.00001
    return 0.0000001


def spec_for(symbol: str, *, category: str | None = None, price: float | None = None) -> InstrumentSpec:
    """The trading rules for ``symbol``. Unknown names fall back to a cash stock."""
    name = str(symbol or "").strip().upper()
    root = name[:-2] if name.endswith("=F") else name
    kind = _category_for(root, category)
    if kind == FUTURE:
        tick, mult, margin, fee = _FUTURES.get(root, _FUTURE_DEFAULT)
        spec = InstrumentSpec(
            symbol=name,
            category=FUTURE,
            tick_size=tick,
            qty_step=1.0,
            min_qty=1.0,
            multiplier=mult,
            fee_bps=None,
            fee_per_contract=fee,
            slip_bps=0.0,
            slip_ticks=1.0,
            margin_pct=margin,
            session=SESSION_GLOBEX,
            max_quote_age_s=DELAYED_QUOTE_AGE_S,
            legacy_fractional=True,
        )
    elif kind == CRYPTO:
        spec = InstrumentSpec(
            symbol=name,
            category=CRYPTO,
            tick_size=_crypto_tick(price),
            qty_step=0.000001,
            min_qty=0.000001,
            session=SESSION_24X7,
            max_quote_age_s=CRYPTO_QUOTE_AGE_S,
        )
    else:
        spec = InstrumentSpec(
            symbol=name,
            category=kind if kind in {STOCK, ETF} else STOCK,
            tick_size=0.01,
            qty_step=0.0001,
            min_qty=0.0001,
            session=SESSION_NYSE,
        )
    override = _OVERRIDES.get(name)
    if override:
        allowed = {key: value for key, value in override.items() if key in InstrumentSpec.__dataclass_fields__}
        spec = replace(spec, **allowed)
    return spec


def legacy_cash_spec(spec: InstrumentSpec) -> InstrumentSpec:
    """Rules for closing a pre-contract paper position: fractional size, 1x multiplier, fully funded."""
    return replace(
        spec,
        category=STOCK,
        multiplier=1.0,
        fee_per_contract=0.0,
        slip_ticks=0.0,
        slip_bps=None,
        margin_pct=1.0,
        qty_step=0.0001,
        min_qty=0.0001,
        legacy_fractional=True,
    )


def apply_overrides(rows: dict[str, dict[str, Any]]) -> None:
    """Replace per-symbol overrides (tick, fee, margin, ...) for this process."""
    _OVERRIDES.clear()
    for symbol, fields in rows.items():
        if isinstance(fields, dict):
            _OVERRIDES[str(symbol).strip().upper()] = dict(fields)


def load_overrides(path: Path) -> int:
    """Read ``instrument_overrides.json`` if present. Returns the number of symbols loaded."""
    try:
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    if not isinstance(raw, dict):
        return 0
    apply_overrides({str(key): value for key, value in raw.items() if isinstance(value, dict)})
    LOG.info("instrument overrides loaded", extra={"count": len(_OVERRIDES)})
    return len(_OVERRIDES)


def _dec(value: float) -> Decimal:
    return Decimal(repr(float(value)))


def round_price(price: float, spec: InstrumentSpec, mode: str = "nearest") -> float:
    """Snap ``price`` to the tick grid. ``mode``: nearest | up | down."""
    if not (math.isfinite(price) and price > 0) or spec.tick_size <= 0:
        return float(price)
    tick = _dec(spec.tick_size)
    ratio = _dec(price) / tick
    rounding = {"nearest": ROUND_HALF_UP, "down": ROUND_DOWN}.get(mode)
    if mode == "up":
        steps = ratio.to_integral_value(rounding=ROUND_DOWN)
        if steps * tick < _dec(price):
            steps += 1
    elif rounding is not None:
        steps = ratio.to_integral_value(rounding=rounding)
    else:
        raise ValueError("mode must be nearest, up, or down")
    return float(steps * tick)


def is_on_tick(price: float, spec: InstrumentSpec) -> bool:
    if spec.tick_size <= 0 or not math.isfinite(price):
        return True
    tick = _dec(spec.tick_size)
    remainder = _dec(price) % tick
    return remainder == 0 or abs(float(remainder)) < 1e-12 or abs(float(tick - remainder)) < 1e-12


def normalize_qty(qty: float, spec: InstrumentSpec) -> float:
    """Round ``qty`` down to the lot step. Futures return whole contracts."""
    if not (math.isfinite(qty) and qty > 0):
        return 0.0
    step = _dec(spec.qty_step)
    steps = (_dec(qty) / step).to_integral_value(rounding=ROUND_DOWN)
    return float(steps * step)


def validate_new_order_qty(qty: float, spec: InstrumentSpec) -> float:
    """New orders must respect the lot size. Fractional futures are refused, never rounded."""
    if not (math.isfinite(qty) and qty > 0):
        raise InstrumentError("Quantity must be a positive number")
    if spec.is_contract:
        if abs(qty - round(qty)) > 1e-9:
            raise InstrumentError(
                f"{spec.symbol} trades in whole contracts. {qty:g} is not allowed on new orders."
            )
        whole = float(round(qty))
        if whole < spec.min_qty:
            raise InstrumentError(f"{spec.symbol} needs at least {spec.min_qty:g} contract.")
        return whole
    snapped = normalize_qty(qty, spec)
    if snapped < spec.min_qty:
        raise InstrumentError(f"{spec.symbol} minimum size is {spec.min_qty:g}.")
    return snapped


def validate_price(price: float, spec: InstrumentSpec, label: str = "Price") -> float:
    """A limit or stop price on the tick grid. Off-grid prices are snapped to the nearest tick."""
    if not (math.isfinite(price) and price > 0):
        raise InstrumentError(f"{label} must be a positive number")
    return round_price(price, spec, "nearest")


def notional(price: float, qty: float, spec: InstrumentSpec) -> float:
    return float(price) * float(qty) * spec.multiplier


def margin_required(price: float, qty: float, spec: InstrumentSpec) -> float:
    """Cash an open position ties up. Cash products are fully funded (margin_pct = 1)."""
    pct = spec.margin_pct if spec.is_contract else 1.0
    return notional(price, qty, spec) * pct


def fee_for(qty: float, price: float, spec: InstrumentSpec, default_fee_bps: float) -> float:
    """One-side fee in account currency."""
    if spec.fee_per_contract > 0:
        return float(qty) * spec.fee_per_contract
    bps = spec.fee_bps if spec.fee_bps is not None else default_fee_bps
    return notional(price, qty, spec) * float(bps) / 10_000.0


def slipped_price(reference: float, side: str, spec: InstrumentSpec, default_slip_bps: float) -> float:
    """Marketable fill price: worse than ``reference`` by the product's slippage, on the tick grid."""
    if spec.slip_ticks > 0:
        move = spec.slip_ticks * spec.tick_size
        raw = reference + move if side == "buy" else reference - move
    else:
        bps = spec.slip_bps if spec.slip_bps is not None else default_slip_bps
        factor = bps / 10_000.0
        raw = reference * (1.0 + factor) if side == "buy" else reference * (1.0 - factor)
    if spec.is_contract:
        return round_price(raw, spec, "up" if side == "buy" else "down")
    return raw
