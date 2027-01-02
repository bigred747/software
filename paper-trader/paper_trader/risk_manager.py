"""Paper-only risk firewall. Every new paper buy passes here before a fill is recorded.

Live stays locked. A missing bid or ask is unread and is never invented.
The existing 5% desk breaker still sells all. This firewall also refuses new
paper buys after a configurable daily drawdown, default 2%.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

INSTALL_ROOT = Path(__file__).resolve().parents[1]
PREFS_PATH = INSTALL_ROOT / "risk_prefs.json"
KILL_PATH = INSTALL_ROOT / "risk_kill.json"

DEFAULT: dict[str, Any] = {
    "risk_per_trade_pct": 0.01,
    "atr_stop_mult": 1.5,
    "max_single_asset_pct": 0.18,
    "max_portfolio_exposure_pct": 0.90,
    "max_open_positions": 5,
    "daily_drawdown_pct": 0.02,
    "weekly_drawdown_pct": 0.05,
    "max_consecutive_losses": 3,
    "max_spread_bps": 15.0,
    "min_dollar_volume": 0.0,
    "paper_only": True,
    "live_locked": True,
}


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def load_prefs(path: Path | None = None) -> dict[str, Any]:
    target = path or PREFS_PATH
    raw: dict[str, Any] = {}
    if target.is_file():
        try:
            loaded = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                raw = loaded
        except (OSError, json.JSONDecodeError):
            raw = {}
    prefs = dict(DEFAULT)
    for key, fallback in DEFAULT.items():
        if key in {"paper_only", "live_locked"}:
            continue
        if key not in raw:
            continue
        try:
            prefs[key] = type(fallback)(raw[key])
        except (TypeError, ValueError):
            prefs[key] = fallback
    prefs["risk_per_trade_pct"] = _clamp(float(prefs["risk_per_trade_pct"]), 0.0015, 0.01)
    prefs["atr_stop_mult"] = _clamp(float(prefs["atr_stop_mult"]), 0.5, 8.0)
    prefs["max_single_asset_pct"] = _clamp(float(prefs["max_single_asset_pct"]), 0.01, 0.18)
    prefs["max_portfolio_exposure_pct"] = _clamp(float(prefs["max_portfolio_exposure_pct"]), 0.05, 1.0)
    prefs["max_open_positions"] = int(_clamp(float(prefs["max_open_positions"]), 1, 20))
    prefs["daily_drawdown_pct"] = _clamp(float(prefs["daily_drawdown_pct"]), 0.005, 0.20)
    prefs["weekly_drawdown_pct"] = _clamp(float(prefs["weekly_drawdown_pct"]), 0.01, 0.40)
    prefs["max_consecutive_losses"] = int(_clamp(float(prefs["max_consecutive_losses"]), 1, 20))
    prefs["max_spread_bps"] = _clamp(float(prefs["max_spread_bps"]), 1.0, 200.0)
    prefs["min_dollar_volume"] = max(0.0, float(prefs["min_dollar_volume"]))
    prefs["paper_only"] = True
    prefs["live_locked"] = True
    return prefs


def save_prefs(updates: dict[str, Any], path: Path | None = None) -> dict[str, Any]:
    current = load_prefs(path)
    current.update({key: updates[key] for key in updates if key in DEFAULT})
    target = path or PREFS_PATH
    cleaned = load_prefs_from_dict(current)
    target.write_text(json.dumps(cleaned, indent=2) + "\n", encoding="utf-8")
    return cleaned


def load_prefs_from_dict(raw: dict[str, Any]) -> dict[str, Any]:
    target_keys = dict(DEFAULT)
    target_keys.update(raw)
    # Reuse load path by writing through the same clamps without touching disk.
    prefs = dict(DEFAULT)
    for key, fallback in DEFAULT.items():
        if key in {"paper_only", "live_locked"} or key not in target_keys:
            continue
        try:
            prefs[key] = type(fallback)(target_keys[key])
        except (TypeError, ValueError):
            prefs[key] = fallback
    prefs["risk_per_trade_pct"] = _clamp(float(prefs["risk_per_trade_pct"]), 0.0015, 0.01)
    prefs["daily_drawdown_pct"] = _clamp(float(prefs["daily_drawdown_pct"]), 0.005, 0.20)
    prefs["weekly_drawdown_pct"] = _clamp(float(prefs["weekly_drawdown_pct"]), 0.01, 0.40)
    prefs["max_spread_bps"] = _clamp(float(prefs["max_spread_bps"]), 1.0, 200.0)
    prefs["min_dollar_volume"] = max(0.0, float(prefs["min_dollar_volume"]))
    prefs["max_open_positions"] = int(_clamp(float(prefs["max_open_positions"]), 1, 20))
    prefs["max_consecutive_losses"] = int(_clamp(float(prefs["max_consecutive_losses"]), 1, 20))
    prefs["max_single_asset_pct"] = _clamp(float(prefs["max_single_asset_pct"]), 0.01, 0.18)
    prefs["max_portfolio_exposure_pct"] = _clamp(float(prefs["max_portfolio_exposure_pct"]), 0.05, 1.0)
    prefs["atr_stop_mult"] = _clamp(float(prefs["atr_stop_mult"]), 0.5, 8.0)
    prefs["paper_only"] = True
    prefs["live_locked"] = True
    return prefs


def kill_state(path: Path | None = None, day: str = "") -> dict[str, Any]:
    target = path or KILL_PATH
    if not target.is_file():
        return {"armed": False, "reason": ""}
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"armed": False, "reason": ""}
    if not isinstance(raw, dict):
        return {"armed": False, "reason": ""}
    armed = bool(raw.get("armed"))
    saved_day = str(raw.get("day") or "")
    if armed and day and saved_day and saved_day != day:
        armed = False
    return {"armed": armed, "reason": str(raw.get("reason") or "") if armed else "", "day": saved_day}


def set_kill(armed: bool, reason: str = "", path: Path | None = None, day: str = "") -> dict[str, Any]:
    target = path or KILL_PATH
    payload = {
        "armed": bool(armed),
        "reason": str(reason or "")[:160],
        "day": str(day or ""),
        "paper_only": True,
        "live_locked": True,
    }
    target.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    return payload


def atr14(bars: list[Any]) -> float:
    if len(bars) < 15:
        return 0.0
    ranges: list[float] = []
    for index in range(len(bars) - 14, len(bars)):
        bar = bars[index]
        prev = bars[index - 1]
        high = float(bar.high if hasattr(bar, "high") else bar["high"])
        low = float(bar.low if hasattr(bar, "low") else bar["low"])
        prev_close = float(prev.close if hasattr(prev, "close") else prev["close"])
        ranges.append(max(high - low, abs(high - prev_close), abs(low - prev_close)))
    return sum(ranges) / len(ranges) if ranges else 0.0


def dollar_volume(bars: list[Any], window: int = 20) -> float | None:
    if len(bars) < window:
        return None
    total = 0.0
    for bar in bars[-window:]:
        close = float(bar.close if hasattr(bar, "close") else bar["close"])
        volume = float(bar.volume if hasattr(bar, "volume") else bar["volume"])
        total += close * volume
    return total / window


def spread_bps(bid: float | None, ask: float | None) -> float | None:
    if bid is None or ask is None:
        return None
    if bid <= 0 or ask <= 0 or ask < bid:
        return None
    mid = (bid + ask) / 2.0
    if mid <= 0:
        return None
    return (ask - bid) / mid * 10_000.0


def consecutive_losses(trades: list[dict[str, Any]]) -> int:
    count = 0
    for trade in reversed(trades):
        try:
            pnl = float(trade.get("pnl") or 0)
        except (TypeError, ValueError):
            break
        if pnl < 0:
            count += 1
        else:
            break
    return count


def position_size(equity: float, price: float, atr: float, prefs: dict[str, Any] | None = None) -> dict[str, float]:
    rules = prefs or load_prefs()
    equity = max(0.0, float(equity))
    price = float(price)
    stop_distance = float(atr) * float(rules["atr_stop_mult"]) if atr and atr > 0 else price * 0.01
    if price <= 0 or stop_distance <= 0 or equity <= 0:
        return {"shares": 0.0, "stop_distance": stop_distance, "risk_cash": 0.0}
    risk_cash = equity * float(rules["risk_per_trade_pct"])
    shares = risk_cash / stop_distance
    cap = equity * float(rules["max_single_asset_pct"]) / price
    shares = max(0.0, min(shares, cap))
    return {"shares": shares, "stop_distance": stop_distance, "risk_cash": risk_cash}


def desk_week(day: str) -> str:
    """Monday of the Denver desk day, as YYYY-MM-DD."""
    current = date.fromisoformat(str(day))
    return (current - timedelta(days=current.weekday())).isoformat()


def week_start_equity(path: Path, equity: float, day: str) -> float:
    """Keep the equity recorded at the start of this Denver week."""
    week = desk_week(day)
    saved_week = ""
    start = 0.0
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            raw = {}
        if isinstance(raw, dict):
            saved_week = str(raw.get("week") or "")
            try:
                start = float(raw.get("start_equity") or 0)
            except (TypeError, ValueError):
                start = 0.0
    equity = float(equity or 0)
    if saved_week != week or not start > 0:
        if equity > 0:
            path.write_text(json.dumps({"week": week, "start_equity": equity}, indent=2) + "\n", encoding="utf-8")
            return equity
        return equity
    return start


def load_loss_pct(path: Path) -> float:
    """Quants daily loss circuit breaker, in percent. Default 5."""
    pct = 5.0
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            pct = float(raw.get("loss_pct") if isinstance(raw, dict) else raw)
        except (OSError, json.JSONDecodeError, TypeError, ValueError):
            pct = 5.0
    if not pct > 0:
        pct = 5.0
    return max(0.5, min(20.0, pct))


def save_loss_pct(path: Path, pct: float) -> float:
    cleaned = load_loss_pct_value(pct)
    path.write_text(json.dumps({"loss_pct": cleaned, "paper_only_default": True}, indent=2) + "\n", encoding="utf-8")
    return cleaned


def load_loss_pct_value(pct: float) -> float:
    try:
        value = float(pct)
    except (TypeError, ValueError):
        value = 5.0
    if not value > 0:
        value = 5.0
    return max(0.5, min(20.0, value))


def check_entry(context: dict[str, Any], prefs: dict[str, Any] | None = None) -> dict[str, Any]:
    """Return ok False with reasons when a new paper buy must not be recorded."""
    rules = prefs or load_prefs()
    reasons: list[str] = []
    equity = float(context.get("equity") or 0)
    day_start = float(context.get("day_start_equity") or equity or 0)
    week_start = float(context.get("week_start_equity") or day_start or equity or 0)
    price = float(context.get("price") or 0)
    bars = list(context.get("bars") or [])
    bid = context.get("bid")
    ask = context.get("ask")
    bid_n = None if bid in (None, "") else float(bid)
    ask_n = None if ask in (None, "") else float(ask)
    spread = spread_bps(bid_n, ask_n)
    dollars = dollar_volume(bars) if bars else None
    losses = consecutive_losses(list(context.get("trades") or []))
    open_positions = int(context.get("open_positions") or 0)
    exposure = float(context.get("portfolio_exposure_pct") or 0)
    symbol_pct = float(context.get("symbol_allocation_pct") or 0)

    if context.get("live"):
        reasons.append("Live is locked. This desk has no broker link, so every order stays paper.")
    from paper_trader import bot_guards

    if bot_guards.master_kill_on(Path(context.get("kill_path") or KILL_PATH).parent):
        reasons.insert(0, bot_guards.MASTER_NOTE)
    if kill_state(context.get("kill_path"), str(context.get("day") or "")).get("armed") or context.get("kill_armed"):
        reasons.append("Kill switch is on. New paper buys stay stopped.")
    if day_start > 0 and equity <= day_start * (1.0 - float(rules["daily_drawdown_pct"])):
        reasons.append(
            f"Daily drawdown is at the {rules['daily_drawdown_pct'] * 100:.1f}% paper limit. New buys stay stopped."
        )
    if week_start > 0 and equity <= week_start * (1.0 - float(rules["weekly_drawdown_pct"])):
        reasons.append(
            f"Weekly drawdown is at the {rules['weekly_drawdown_pct'] * 100:.1f}% paper limit. New buys stay stopped."
        )
    if losses >= int(rules["max_consecutive_losses"]):
        reasons.append(f"Consecutive paper losses reached {int(rules['max_consecutive_losses'])}. New buys stay stopped.")
    if open_positions >= int(rules["max_open_positions"]):
        reasons.append(f"Open paper positions are at the cap of {int(rules['max_open_positions'])}.")
    if exposure > float(rules["max_portfolio_exposure_pct"]):
        reasons.append("Portfolio exposure is above the paper cap.")
    if symbol_pct > float(rules["max_single_asset_pct"]):
        reasons.append("This market is above the single-asset paper cap.")
    if spread is not None and spread > float(rules["max_spread_bps"]):
        reasons.append(f"Spread {spread:.1f} bps is wider than {rules['max_spread_bps']:.1f} bps.")
    floor = float(rules["min_dollar_volume"])
    if floor > 0 and dollars is not None and dollars < floor:
        reasons.append("20-bar dollar volume is below the paper liquidity floor.")

    atr = atr14(bars) if bars else 0.0
    size = position_size(equity, price, atr, rules)
    return {
        "ok": not reasons,
        "reasons": reasons,
        "paper_only": True,
        "live_locked": True,
        "spread_bps": spread,
        "spread_status": "unread" if spread is None else "measured",
        "dollar_volume": dollars,
        "consecutive_losses": losses,
        "size": size,
        "prefs": rules,
    }
