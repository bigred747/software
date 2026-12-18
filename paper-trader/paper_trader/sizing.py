"""Phase C — Paper position sizing preferences.

Hard rule: cash all-in is impossible. Every buy uses ATR / fixed-fractional risk
(≤1.0% equity) with a per-name notional cap (≤18%). Live stays LOCKED.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from paper_trader.asset_sim import simulate_fill

INSTALL_ROOT = Path(__file__).resolve().parents[1]
PREFS_PATH = INSTALL_ROOT / "sizing_prefs.json"

# cash remains listed for UI migration only — fills always coerce to atr_vol.
MODES = ("atr_vol", "risk_1pct", "risk_2pct", "cash")
DEFAULT: dict[str, Any] = {
    "mode": "atr_vol",
    "stop_atr_mult": 1.5,
    "live_locked": True,
    "paper_only": True,
    "max_notional_pct": 0.18,
    "max_risk_pct": 0.01,
    "migrated_from_cash_all_in": True,
    "cash_all_in_banned": True,
}

MAX_NOTIONAL_PCT = 0.18
MAX_RISK_PCT = 0.01
ATR_STOP_MULT = 1.5


def _load() -> dict[str, Any]:
    if not PREFS_PATH.is_file():
        out = dict(DEFAULT)
        try:
            PREFS_PATH.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
        except OSError:
            pass
        return out
    try:
        raw = json.loads(PREFS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return dict(DEFAULT)
    if not isinstance(raw, dict):
        return dict(DEFAULT)
    mode = str(raw.get("mode") or "atr_vol").lower()
    if mode not in MODES or mode == "cash":
        # Ban cash all-in for persisted prefs — coerce to atr_vol.
        mode = "atr_vol"
    try:
        mult = float(raw.get("stop_atr_mult") or ATR_STOP_MULT)
    except (TypeError, ValueError):
        mult = ATR_STOP_MULT
    out = {
        "mode": mode,
        "stop_atr_mult": max(0.5, min(8.0, mult)),
        "live_locked": True,
        "paper_only": True,
        "max_notional_pct": MAX_NOTIONAL_PCT,
        "max_risk_pct": MAX_RISK_PCT,
        "migrated_from_cash_all_in": True,
        "cash_all_in_banned": True,
    }
    try:
        PREFS_PATH.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
    except OSError:
        pass
    return out


def get_sizing() -> dict[str, Any]:
    return _load()


def set_sizing(mode: str, *, stop_atr_mult: float | None = None) -> dict[str, Any]:
    cur = _load()
    mode = str(mode or "").lower().strip()
    if mode not in MODES:
        raise ValueError(f"Unknown sizing mode {mode!r}. Use: atr_vol, risk_1pct, risk_2pct")
    # Cash all-in is banned — selecting cash stores atr_vol.
    if mode == "cash":
        mode = "atr_vol"
    cur["mode"] = mode
    if stop_atr_mult is not None:
        cur["stop_atr_mult"] = max(0.5, min(8.0, float(stop_atr_mult)))
    cur["live_locked"] = True
    cur["paper_only"] = True
    cur["cash_all_in_banned"] = True
    cur["migrated_from_cash_all_in"] = True
    cur["max_notional_pct"] = MAX_NOTIONAL_PCT
    cur["max_risk_pct"] = MAX_RISK_PCT
    PREFS_PATH.write_text(json.dumps(cur, indent=2) + "\n", encoding="utf-8")
    return cur


def shares_for_buy(
    cash: float,
    price: float,
    *,
    fee_rate: float = 0.0,
    atr: float = 0.0,
    mode: str | None = None,
    stop_atr_mult: float | None = None,
    risk_pct: float | None = None,
) -> float:
    """Paper buy share count. Cash all-in is impossible (always risk-capped)."""
    prefs = _load()
    use_mode = str(mode or prefs.get("mode") or "atr_vol").lower()
    if use_mode not in MODES or use_mode == "cash":
        use_mode = "atr_vol"
    mult = float(stop_atr_mult if stop_atr_mult is not None else prefs.get("stop_atr_mult") or ATR_STOP_MULT)
    cash = float(cash or 0)
    price = float(price or 0)
    fee_rate = max(0.0, float(fee_rate or 0))
    atr = float(atr or 0)
    if not (cash > 0 and price > 0):
        return 0.0

    # Hard rule: max base risk is 1.0% even if UI still lists risk_2pct.
    try:
        rp = float(risk_pct) if risk_pct is not None else MAX_RISK_PCT
    except (TypeError, ValueError):
        rp = MAX_RISK_PCT
    rp = max(0.0015, min(MAX_RISK_PCT, rp))

    stop = max(1e-9, atr * mult if atr > 0 else price * 0.01)
    risk_shares = (cash * rp) / stop
    max_shares_cash = cash / (price * (1.0 + fee_rate))
    max_shares_notional = (cash * MAX_NOTIONAL_PCT) / (price * (1.0 + fee_rate))
    shares = min(risk_shares, max_shares_cash, max_shares_notional)
    return max(0.0, float(shares))


def protective_levels(price: float, atr: float, *, stop_mult: float = ATR_STOP_MULT, tp_mult: float = 3.0) -> dict[str, float | None]:
    price = float(price or 0)
    atr = float(atr or 0)
    if not (price > 0 and atr > 0):
        return {"stop_price": None, "take_profit_price": None, "stop_distance": None}
    stop_dist = atr * float(stop_mult or ATR_STOP_MULT)
    return {
        "stop_price": round(price - stop_dist, 4),
        "take_profit_price": round(price + atr * float(tp_mult or 3.0), 4),
        "stop_distance": round(stop_dist, 4),
    }


def size_buy(
    equity: float,
    price: float,
    *,
    atr: float = 0.0,
    stop_atr_mult: float | None = None,
    symbol: str = "SPY",
) -> dict[str, Any]:
    """Return paper buy qty + protective levels. Never cash all-in."""
    prefs = _load()
    mult = float(stop_atr_mult if stop_atr_mult is not None else prefs["stop_atr_mult"])
    mode = "atr_vol" if prefs["mode"] == "cash" else prefs["mode"]
    risk_pct = MAX_RISK_PCT
    qty = shares_for_buy(
        float(equity or 0),
        float(price or 0),
        atr=float(atr or 0),
        mode=mode,
        stop_atr_mult=mult,
        risk_pct=risk_pct,
    )
    sim = simulate_fill(
        symbol,
        "buy",
        qty,
        price,
        sizing="atr_vol" if mode == "cash" else mode,
        equity=float(equity or 0),
        risk_pct=risk_pct,
        atr=float(atr or 0),
        stop_atr_mult=mult,
    )
    shares = float(sim.get("qty") or qty or 0)
    levels = protective_levels(float(price or 0), float(atr or 0), stop_mult=mult)
    notional = shares * float(price or 0)
    return {
        "mode": mode,
        "shares": shares,
        "qty": shares,
        "notional": float(sim.get("notional") or notional),
        "notional_pct": round((notional / float(equity)) * 100, 2) if equity else 0,
        "detail": str(sim.get("detail") or f"{mode} · ≤{int(MAX_NOTIONAL_PCT*100)}% notional · Live locked"),
        "kind": sim.get("kind"),
        "live_locked": True,
        "paper_only": True,
        "stop_atr_mult": mult,
        "cash_all_in": False,
        "max_notional_pct": MAX_NOTIONAL_PCT * 100,
        **levels,
    }
