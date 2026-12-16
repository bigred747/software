"""Phase C — Paper position sizing preferences.

Modes:
  cash      — legacy all-in cash (default)
  risk_1pct — 1% equity risk vs stop
  risk_2pct — 2% equity risk vs stop
  atr_vol   — 1% equity risk vs ATR×mult stop

Never places broker orders. Live stays LOCKED.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from paper_trader.asset_sim import simulate_fill

INSTALL_ROOT = Path(__file__).resolve().parents[1]
PREFS_PATH = INSTALL_ROOT / "sizing_prefs.json"

MODES = ("cash", "risk_1pct", "risk_2pct", "atr_vol")
DEFAULT: dict[str, Any] = {
    "mode": "cash",
    "stop_atr_mult": 2.5,
    "live_locked": True,
    "paper_only": True,
}


def _load() -> dict[str, Any]:
    if not PREFS_PATH.is_file():
        return dict(DEFAULT)
    try:
        raw = json.loads(PREFS_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return dict(DEFAULT)
    if not isinstance(raw, dict):
        return dict(DEFAULT)
    mode = str(raw.get("mode") or "cash").lower()
    if mode not in MODES:
        mode = "cash"
    try:
        mult = float(raw.get("stop_atr_mult") or 2.5)
    except (TypeError, ValueError):
        mult = 2.5
    return {
        "mode": mode,
        "stop_atr_mult": max(0.5, min(8.0, mult)),
        "live_locked": True,
        "paper_only": True,
    }


def get_sizing() -> dict[str, Any]:
    return _load()


def set_sizing(mode: str, *, stop_atr_mult: float | None = None) -> dict[str, Any]:
    cur = _load()
    mode = str(mode or "").lower().strip()
    if mode not in MODES:
        raise ValueError(f"Unknown sizing mode {mode!r}. Use: {', '.join(MODES)}")
    cur["mode"] = mode
    if stop_atr_mult is not None:
        cur["stop_atr_mult"] = max(0.5, min(8.0, float(stop_atr_mult)))
    cur["live_locked"] = True
    cur["paper_only"] = True
    PREFS_PATH.write_text(json.dumps(cur, indent=2) + "\n", encoding="utf-8")
    return cur


def size_buy(
    equity: float,
    price: float,
    *,
    atr: float = 0.0,
    stop_atr_mult: float | None = None,
    symbol: str = "SPY",
) -> dict[str, Any]:
    """Return paper buy qty + detail for the active sizing mode."""
    prefs = _load()
    mult = float(stop_atr_mult if stop_atr_mult is not None else prefs["stop_atr_mult"])
    mode = prefs["mode"]
    risk_pct = 0.02 if mode == "risk_2pct" else 0.01
    sim = simulate_fill(
        symbol,
        "buy",
        0,
        price,
        sizing=mode,
        equity=float(equity or 0),
        risk_pct=risk_pct,
        atr=float(atr or 0),
        stop_atr_mult=mult,
    )
    return {
        "mode": mode,
        "shares": float(sim.get("qty") or 0),
        "qty": float(sim.get("qty") or 0),
        "notional": float(sim.get("notional") or 0),
        "detail": str(sim.get("detail") or ""),
        "kind": sim.get("kind"),
        "live_locked": True,
        "paper_only": True,
        "stop_atr_mult": mult,
    }
