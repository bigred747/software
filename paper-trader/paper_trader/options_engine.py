"""Multi-style option selection from a real chain. Missing greeks stay unread.

Liquidity gate: open interest at least 250, daily volume at least 50, and
bid-ask spread no wider than 8% of mid. Contracts that fail stay rejected.
This module never invents a chain, a greek, or an implied volatility.
"""

from __future__ import annotations

import math
from typing import Any

STYLES = ("AUTO", "SCALP", "SWING", "SPREADS")
MIN_OPEN_INTEREST = 250
MIN_VOLUME = 50
MAX_SPREAD_FRAC = 0.08


def _num(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:
        return None
    return number


def expected_move(spot: float, iv: float, dte: float) -> float | None:
    """1-SD expected move. IV is a decimal, for example 0.18 for 18%."""
    if spot <= 0 or iv <= 0 or dte <= 0:
        return None
    return spot * iv * math.sqrt(dte / 365.0)


def liquidity_reason(contract: dict[str, Any]) -> str:
    oi = _num(contract.get("open_interest"))
    volume = _num(contract.get("volume"))
    bid = _num(contract.get("bid"))
    ask = _num(contract.get("ask"))
    if oi is None or oi < MIN_OPEN_INTEREST:
        return "Open interest is under 250 or unread."
    if volume is None or volume < MIN_VOLUME:
        return "Daily volume is under 50 or unread."
    if bid is None or ask is None or bid <= 0 or ask < bid:
        return "Bid or ask is unread."
    mid = (bid + ask) / 2.0
    if mid <= 0 or (ask - bid) / mid > MAX_SPREAD_FRAC:
        return "Bid-ask spread is wider than 8% of mid."
    return ""


def choose_style(
    requested: str,
    *,
    iv_rank: float | None = None,
    rvol: float | None = None,
    squeeze_break: bool = False,
    earnings_inside: bool = False,
) -> str:
    style = str(requested or "AUTO").strip().upper().replace("-", "_").replace(" ", "_")
    aliases = {
        "AUTO": "AUTO",
        "AUTO_SELECT": "AUTO",
        "INTRADAY_SCALP": "SCALP",
        "SCALP": "SCALP",
        "MULTI_DAY_SWING": "SWING",
        "SWING": "SWING",
        "SPREADS": "SPREADS",
        "SPREAD": "SPREADS",
    }
    style = aliases.get(style, "AUTO")
    if style != "AUTO":
        return style
    if earnings_inside or (iv_rank is not None and iv_rank > 50):
        return "SPREADS"
    if rvol is not None and rvol >= 2.5 and squeeze_break:
        return "SCALP"
    return "SWING"


def _style_window(style: str) -> tuple[int, int, float, float]:
    if style == "SCALP":
        return 1, 5, 0.50, 0.60
    if style == "SWING":
        return 14, 30, 0.55, 0.65
    return 14, 45, 0.25, 0.30


def _mid(contract: dict[str, Any]) -> float | None:
    bid = _num(contract.get("bid"))
    ask = _num(contract.get("ask"))
    if bid is None or ask is None:
        return None
    return (bid + ask) / 2.0


def _score_single(contract: dict[str, Any], low: float, high: float) -> float | None:
    delta = _num(contract.get("delta"))
    if delta is None:
        return None
    mag = abs(delta)
    if mag < low or mag > high:
        return None
    target = (low + high) / 2.0
    return abs(mag - target)


def select_best(
    contracts: list[dict[str, Any]],
    *,
    style: str,
    spot: float,
    right: str = "CALL",
    iv_rank: float | None = None,
    equity: float = 0.0,
    risk_pct: float = 0.01,
) -> dict[str, Any]:
    """Pick one liquid contract or spread. Returns ok False when nothing qualifies."""
    chosen_style = style if style in {"SCALP", "SWING", "SPREADS"} else "SWING"
    dte_lo, dte_hi, delta_lo, delta_hi = _style_window(chosen_style)
    want = "PUT" if str(right).upper() == "PUT" else "CALL"
    rejected = 0
    pool: list[dict[str, Any]] = []
    for raw in contracts:
        if not isinstance(raw, dict):
            continue
        if str(raw.get("right") or "").upper() != want and chosen_style != "SPREADS":
            continue
        dte = _num(raw.get("dte"))
        if dte is None or dte < dte_lo or dte > dte_hi:
            continue
        reason = liquidity_reason(raw)
        if reason:
            rejected += 1
            continue
        pool.append(raw)
    if chosen_style == "SPREADS":
        picked = _pick_spread(pool, spot, iv_rank, equity, risk_pct)
    else:
        picked = _pick_single(pool, chosen_style, delta_lo, delta_hi, spot, equity, risk_pct)
    if not picked:
        return {
            "ok": False,
            "style": chosen_style,
            "reason": "No contract passed the liquidity gate and style window.",
            "rejected": rejected,
            "paper_default": True,
        }
    picked["ok"] = True
    picked["style"] = chosen_style
    picked["rejected"] = rejected
    picked["paper_default"] = True
    return picked


def _max_contracts(premium: float, equity: float, risk_pct: float, stop_frac: float) -> int:
    if premium <= 0 or equity <= 0 or risk_pct <= 0 or stop_frac <= 0:
        return 0
    risk_cash = equity * risk_pct
    per = premium * 100.0 * stop_frac
    if per <= 0:
        return 0
    return max(0, int(risk_cash // per))


def _pick_single(
    pool: list[dict[str, Any]],
    style: str,
    delta_lo: float,
    delta_hi: float,
    spot: float,
    equity: float,
    risk_pct: float,
) -> dict[str, Any] | None:
    best = None
    best_score = None
    for contract in pool:
        score = _score_single(contract, delta_lo, delta_hi)
        if score is None:
            continue
        if best_score is None or score < best_score:
            best = contract
            best_score = score
    if best is None:
        return None
    mid = _mid(best)
    if mid is None or mid <= 0:
        return None
    stop_frac = 0.25 if style == "SCALP" else 0.35
    tp1 = 0.35 if style == "SCALP" else 0.50
    tp2 = 0.70 if style == "SCALP" else 1.00
    iv = _num(best.get("iv"))
    dte = _num(best.get("dte")) or 0
    move = expected_move(spot, iv, dte) if iv and iv > 0 else None
    right = str(best.get("right") or "CALL").upper()
    strike = _num(best.get("strike")) or 0
    breakeven = strike + mid if right == "CALL" else strike - mid
    reward = mid * tp1
    risk = mid * stop_frac
    return {
        "structure": right,
        "symbol": best.get("symbol"),
        "expiration": best.get("expiration"),
        "dte": dte,
        "strike": strike,
        "limit": round(mid, 4),
        "bid": _num(best.get("bid")),
        "ask": _num(best.get("ask")),
        "delta": _num(best.get("delta")),
        "gamma": _num(best.get("gamma")),
        "theta": _num(best.get("theta")),
        "vega": _num(best.get("vega")),
        "rho": _num(best.get("rho")),
        "iv": iv,
        "open_interest": _num(best.get("open_interest")),
        "volume": _num(best.get("volume")),
        "expected_move": move,
        "breakeven": breakeven,
        "stop_pct": -stop_frac,
        "tp1_pct": tp1,
        "tp2_pct": tp2,
        "max_contracts": _max_contracts(mid, equity, risk_pct, stop_frac),
        "risk_reward": (reward / risk) if risk else None,
    }


def _pick_spread(
    pool: list[dict[str, Any]],
    spot: float,
    iv_rank: float | None,
    equity: float,
    risk_pct: float,
) -> dict[str, Any] | None:
    """Credit spread when IV rank is above 50. Otherwise a debit spread."""
    credit = iv_rank is not None and iv_rank > 50
    calls = [row for row in pool if str(row.get("right") or "").upper() == "CALL"]
    puts = [row for row in pool if str(row.get("right") or "").upper() == "PUT"]
    book = puts if credit else calls
    short = None
    short_score = None
    for contract in book:
        score = _score_single(contract, 0.25, 0.30) if credit else _score_single(contract, 0.55, 0.65)
        if score is None:
            continue
        if short_score is None or score < short_score:
            short = contract
            short_score = score
    if short is None:
        return None
    short_strike = _num(short.get("strike"))
    short_mid = _mid(short)
    if short_strike is None or short_mid is None:
        return None
    wing = None
    wing_gap = None
    for contract in book:
        strike = _num(contract.get("strike"))
        if strike is None or strike == short_strike:
            continue
        if credit and str(short.get("right")).upper() == "PUT" and strike >= short_strike:
            continue
        if credit and str(short.get("right")).upper() == "CALL" and strike <= short_strike:
            continue
        if not credit and str(short.get("right")).upper() == "CALL" and strike <= short_strike:
            continue
        gap = abs(strike - short_strike)
        if wing_gap is None or gap < wing_gap:
            wing = contract
            wing_gap = gap
    if wing is None:
        return None
    wing_mid = _mid(wing)
    wing_strike = _num(wing.get("strike"))
    if wing_mid is None or wing_strike is None:
        return None
    width = abs(wing_strike - short_strike)
    if credit:
        premium = short_mid - wing_mid
        max_loss = width - premium
        structure = "BULL PUT CREDIT" if str(short.get("right")).upper() == "PUT" else "BEAR CALL CREDIT"
        breakeven = short_strike - premium if str(short.get("right")).upper() == "PUT" else short_strike + premium
    else:
        premium = short_mid - wing_mid
        max_loss = premium
        structure = "BULL CALL DEBIT" if str(short.get("right")).upper() == "CALL" else "BEAR PUT DEBIT"
        breakeven = short_strike + premium
    if premium <= 0 or max_loss <= 0:
        return None
    dte = _num(short.get("dte")) or 0
    iv = _num(short.get("iv"))
    contracts = _max_contracts(max_loss, equity, risk_pct, 1.0)
    return {
        "structure": structure,
        "symbol": short.get("symbol"),
        "expiration": short.get("expiration"),
        "dte": dte,
        "strike": short_strike,
        "wing_strike": wing_strike,
        "limit": round(premium, 4),
        "bid": _num(short.get("bid")),
        "ask": _num(short.get("ask")),
        "delta": _num(short.get("delta")),
        "iv": iv,
        "expected_move": expected_move(spot, iv, dte) if iv and spot else None,
        "breakeven": breakeven,
        "max_loss": max_loss,
        "max_contracts": contracts,
        "risk_reward": (premium / max_loss) if max_loss else None,
        "credit": credit,
    }


def parse_schwab_chain(payload: dict[str, Any], symbol: str) -> list[dict[str, Any]]:
    """Flatten a Schwab chain payload. Missing fields stay None."""
    rows: list[dict[str, Any]] = []
    if not isinstance(payload, dict):
        return rows
    for right, key in (("CALL", "callExpDateMap"), ("PUT", "putExpDateMap")):
        book = payload.get(key)
        if not isinstance(book, dict):
            continue
        for exp_key, strikes in book.items():
            if not isinstance(strikes, dict):
                continue
            expiration = str(exp_key).split(":")[0]
            dte = None
            if ":" in str(exp_key):
                try:
                    dte = int(str(exp_key).split(":")[1])
                except ValueError:
                    dte = None
            for strike_key, contracts in strikes.items():
                if not isinstance(contracts, list):
                    continue
                for item in contracts:
                    if not isinstance(item, dict):
                        continue
                    iv = _num(item.get("volatility"))
                    if iv is not None and iv > 3:
                        iv = iv / 100.0
                    rows.append(
                        {
                            "symbol": str(item.get("symbol") or symbol).upper(),
                            "right": right,
                            "expiration": str(item.get("expirationDate") or expiration)[:10],
                            "dte": dte if dte is not None else _num(item.get("daysToExpiration")),
                            "strike": _num(item.get("strikePrice")) or _num(strike_key),
                            "bid": _num(item.get("bid")),
                            "ask": _num(item.get("ask")),
                            "delta": _num(item.get("delta")),
                            "gamma": _num(item.get("gamma")),
                            "theta": _num(item.get("theta")),
                            "vega": _num(item.get("vega")),
                            "rho": _num(item.get("rho")),
                            "iv": iv,
                            "open_interest": _num(item.get("openInterest")),
                            "volume": _num(item.get("totalVolume")),
                        }
                    )
    return rows
