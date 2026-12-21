"""Multi-factor strike scoring from a real chain. Missing greeks stay unread.

Liquidity gate: open interest at least 250, daily volume at least 50, and
bid-ask spread no wider than 8% of mid. A passing contract is then scored
0-100 from volume and open interest, delta, gamma, theta, and vega.
This module never invents a chain, a greek, an IV rank, or a volatility.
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


def style_window(style: str) -> tuple[int, int, float, float]:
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


def vol_oi_ratio(contract: dict[str, Any]) -> float | None:
    oi = _num(contract.get("open_interest"))
    volume = _num(contract.get("volume"))
    if oi is None or volume is None or oi <= 0:
        return None
    return volume / oi


def strike_quality(
    contract: dict[str, Any],
    *,
    style: str,
    iv_rank: float | None = None,
    gamma_peak: float | None = None,
) -> dict[str, Any] | None:
    """Score one liquid contract from 0 to 100. Missing greeks return None."""
    if liquidity_reason(contract):
        return None
    delta = _num(contract.get("delta"))
    gamma = _num(contract.get("gamma"))
    theta = _num(contract.get("theta"))
    vega = _num(contract.get("vega"))
    mid = _mid(contract)
    oi = _num(contract.get("open_interest"))
    volume = _num(contract.get("volume"))
    bid = _num(contract.get("bid"))
    ask = _num(contract.get("ask"))
    if None in (delta, gamma, theta, vega, mid, oi, volume, bid, ask) or mid <= 0:
        return None
    spread = (ask - bid) / mid
    ratio = volume / oi if oi else 0.0
    depth = (
        min(1.0, oi / 1000.0)
        + min(1.0, volume / 500.0)
        + max(0.0, 1.0 - spread / MAX_SPREAD_FRAC)
        + min(1.0, ratio / 0.25)
    ) / 4.0
    _dte_lo, _dte_hi, delta_lo, delta_hi = style_window(style if style in {"SCALP", "SWING", "SPREADS"} else "SWING")
    target = (delta_lo + delta_hi) / 2.0
    delta_score = max(0.0, 1.0 - abs(abs(delta) - target) / 0.25)
    gamma_eff = abs(gamma) / mid
    peak = gamma_peak if gamma_peak and gamma_peak > 0 else gamma_eff
    gamma_score = min(1.0, gamma_eff / peak) if peak > 0 else 0.0
    burn = abs(theta) / mid
    burn_score = max(0.0, 1.0 - burn / 0.20)
    ratio_dt = abs(delta / theta) if theta else 0.0
    theta_score = (burn_score + min(1.0, ratio_dt / 15.0)) / 2.0
    vega_eff = abs(vega) / mid
    if iv_rank is None:
        vega_score = 0.5
        vega_note = "IV rank unread"
    elif iv_rank < 35 and style != "SPREADS":
        vega_score = min(1.0, vega_eff / 0.15)
        vega_note = "IV rank under 35 favors higher vega"
    elif iv_rank > 50 or style == "SPREADS":
        vega_score = 0.85 if style == "SPREADS" else max(0.0, 1.0 - vega_eff / 0.15)
        vega_note = "High IV rank favors a spread"
    else:
        vega_score = 0.6
        vega_note = "IV rank between 35 and 50"
    total = 100.0 * (0.25 * depth + 0.25 * delta_score + 0.20 * gamma_score + 0.15 * theta_score + 0.15 * vega_score)
    return {
        "score": round(total, 2),
        "depth": round(depth * 100.0, 2),
        "delta_score": round(delta_score * 100.0, 2),
        "gamma_score": round(gamma_score * 100.0, 2),
        "theta_score": round(theta_score * 100.0, 2),
        "vega_score": round(vega_score * 100.0, 2),
        "vol_oi": round(ratio, 4),
        "vega_note": vega_note,
        "iv_rank": iv_rank,
    }


def rank_contracts(
    contracts: list[dict[str, Any]],
    *,
    style: str,
    iv_rank: float | None = None,
) -> list[dict[str, Any]]:
    """Attach a strike score. Contracts that fail the gate or lack greeks stay unscored."""
    peak = 0.0
    for contract in contracts:
        mid = _mid(contract)
        gamma = _num(contract.get("gamma"))
        if mid and gamma is not None and not liquidity_reason(contract):
            peak = max(peak, abs(gamma) / mid)
    ranked: list[dict[str, Any]] = []
    for contract in contracts:
        row = dict(contract)
        scored = strike_quality(contract, style=style, iv_rank=iv_rank, gamma_peak=peak or None)
        if scored:
            row.update(scored)
        else:
            row["score"] = None
        ranked.append(row)
    ranked.sort(key=lambda item: (item.get("score") is None, -(item.get("score") or 0)))
    return ranked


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
    dte_lo, dte_hi, delta_lo, delta_hi = style_window(chosen_style)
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
        picked = _pick_single(pool, chosen_style, delta_lo, delta_hi, spot, equity, risk_pct, iv_rank)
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
    iv_rank: float | None = None,
) -> dict[str, Any] | None:
    ranked = rank_contracts(pool, style=style, iv_rank=iv_rank)
    best = None
    quality = None
    for contract in ranked:
        if _score_single(contract, delta_lo, delta_hi) is None:
            continue
        if contract.get("score") is None:
            continue
        best = contract
        quality = contract
        break
    if best is None or quality is None:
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
        "vol_oi": quality.get("vol_oi"),
        "score": quality.get("score"),
        "score_parts": {
            "depth": quality.get("depth"),
            "delta": quality.get("delta_score"),
            "gamma": quality.get("gamma_score"),
            "theta": quality.get("theta_score"),
            "vega": quality.get("vega_score"),
        },
        "expected_move": move,
        "breakeven": breakeven,
        "stop_pct": -stop_frac,
        "tp1_pct": tp1,
        "tp2_pct": tp2,
        "stop": round(mid * (1.0 - stop_frac), 4),
        "tp1": round(mid * (1.0 + tp1), 4),
        "tp2": round(mid * (1.0 + tp2), 4),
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
    ranked = rank_contracts(book, style="SPREADS" if credit else "SWING", iv_rank=iv_rank)
    for contract in ranked:
        band = (0.25, 0.30) if credit else (0.55, 0.65)
        if _score_single(contract, band[0], band[1]) is None or contract.get("score") is None:
            continue
        short = contract
        break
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
        "gamma": _num(short.get("gamma")),
        "theta": _num(short.get("theta")),
        "vega": _num(short.get("vega")),
        "open_interest": _num(short.get("open_interest")),
        "volume": _num(short.get("volume")),
        "vol_oi": short.get("vol_oi"),
        "score": short.get("score"),
        "iv": iv,
        "expected_move": expected_move(spot, iv, dte) if iv and spot else None,
        "breakeven": breakeven,
        "max_loss": max_loss,
        "stop": round(max_loss, 4),
        "tp1": round(premium * 0.50, 4),
        "tp2": round(premium * 0.80, 4),
        "max_contracts": contracts,
        "risk_reward": (premium / max_loss) if max_loss else None,
        "credit": credit,
    }


def _quoted(contract: dict[str, Any]) -> bool:
    bid = _num(contract.get("bid"))
    ask = _num(contract.get("ask"))
    strike = _num(contract.get("strike"))
    return bool(contract.get("expiration")) and strike is not None and strike > 0 and bid is not None and ask is not None and bid > 0 and ask >= bid


def _leg(contract: dict[str, Any], action: str, qty: int = 1) -> dict[str, Any]:
    return {
        "expiration": contract.get("expiration"),
        "strike": _num(contract.get("strike")),
        "right": str(contract.get("right") or "").upper(),
        "action": action,
        "qty": qty,
        "bid": _num(contract.get("bid")),
        "ask": _num(contract.get("ask")),
        "dte": _num(contract.get("dte")),
    }


def _same_expiry(rows: list[dict[str, Any]], expiration: str, right: str) -> list[dict[str, Any]]:
    want = str(right or "").upper()
    return [
        row
        for row in rows
        if str(row.get("expiration") or "") == expiration and str(row.get("right") or "").upper() == want and _quoted(row)
    ]


def pick_structure(contracts: list[dict[str, Any]], *, structure: str, spot: float) -> dict[str, Any]:
    """Choose the best real expiration and strikes for one Options structure.

    Uses only contracts that already have a bid and an ask. A missing chain stays unread.
    """
    name = str(structure or "").upper().strip()
    aliases = {
        "CALL": "LONG_CALL",
        "LONG_CALL": "LONG_CALL",
        "PUT": "LONG_PUT",
        "LONG_PUT": "LONG_PUT",
        "PUT_CREDIT": "PUT_CREDIT_SPREAD",
        "PUT_CREDIT_SPREAD": "PUT_CREDIT_SPREAD",
        "CALL_CREDIT": "CALL_CREDIT_SPREAD",
        "CALL_CREDIT_SPREAD": "CALL_CREDIT_SPREAD",
        "BUTTERFLY": "CALL_BUTTERFLY",
        "CALL_BUTTERFLY": "CALL_BUTTERFLY",
    }
    name = aliases.get(name, name)
    quoted = [row for row in contracts if isinstance(row, dict) and _quoted(row)]
    if spot <= 0 or not quoted:
        return {"ok": False, "structure": name, "reason": "Schwab option chain is unread. No strike was invented."}
    if name in {"LONG_CALL", "LONG_PUT"}:
        right = "CALL" if name == "LONG_CALL" else "PUT"
        picked = select_best(quoted, style="SWING", spot=spot, right=right)
        if not picked.get("ok"):
            pool = [row for row in quoted if str(row.get("right") or "").upper() == right]
            pool.sort(key=lambda row: (abs((_num(row.get("strike")) or 0) - spot), -(_num(row.get("dte")) or 0)))
            if not pool:
                return {"ok": False, "structure": name, "reason": picked.get("reason") or "No quoted contract."}
            best = pool[0]
            picked = {
                "ok": True,
                "structure": right,
                "expiration": best.get("expiration"),
                "dte": best.get("dte"),
                "strike": best.get("strike"),
                "bid": best.get("bid"),
                "ask": best.get("ask"),
                "score": best.get("score"),
            }
        picked["structure"] = name
        picked["legs"] = [_leg({"expiration": picked.get("expiration"), "strike": picked.get("strike"), "right": right, "bid": picked.get("bid"), "ask": picked.get("ask"), "dte": picked.get("dte")}, "buy")]
        picked["buy_only"] = False
        return picked
    if name in {"PUT_CREDIT_SPREAD", "CALL_CREDIT_SPREAD"}:
        right = "PUT" if name == "PUT_CREDIT_SPREAD" else "CALL"
        ranked = rank_contracts([row for row in quoted if str(row.get("right") or "").upper() == right], style="SPREADS")
        short = None
        for row in ranked:
            delta = abs(_num(row.get("delta")) or 0)
            if row.get("score") is None:
                continue
            if delta and not (0.15 <= delta <= 0.40):
                continue
            short = row
            break
        if short is None:
            candidates = [row for row in quoted if str(row.get("right") or "").upper() == right]
            if name == "PUT_CREDIT_SPREAD":
                candidates = [row for row in candidates if (_num(row.get("strike")) or 0) < spot]
            else:
                candidates = [row for row in candidates if (_num(row.get("strike")) or 0) > spot]
            candidates.sort(key=lambda row: abs((_num(row.get("strike")) or 0) - spot))
            short = candidates[0] if candidates else None
        if short is None:
            return {"ok": False, "structure": name, "reason": "No quoted " + right.lower() + " for the credit spread."}
        short_strike = _num(short.get("strike")) or 0
        wings = []
        for row in _same_expiry(quoted, str(short.get("expiration") or ""), right):
            strike = _num(row.get("strike")) or 0
            if name == "PUT_CREDIT_SPREAD" and strike < short_strike:
                wings.append(row)
            if name == "CALL_CREDIT_SPREAD" and strike > short_strike:
                wings.append(row)
        wings.sort(key=lambda row: abs((_num(row.get("strike")) or 0) - short_strike))
        if not wings:
            return {"ok": False, "structure": name, "reason": "The protective wing has no real bid and ask."}
        wing = wings[0]
        credit = (_num(short.get("bid")) or 0) - (_num(wing.get("ask")) or 0)
        if credit <= 0:
            return {"ok": False, "structure": name, "reason": "The credit is unread or not positive. No spread was invented."}
        return {
            "ok": True,
            "structure": name,
            "symbol": short.get("symbol"),
            "expiration": short.get("expiration"),
            "dte": short.get("dte"),
            "strike": short_strike,
            "wing_strike": wing.get("strike"),
            "credit": round(credit, 4),
            "score": short.get("score"),
            "buy_only": False,
            "legs": [_leg(short, "sell"), _leg(wing, "buy")],
        }
    if name == "CALL_BUTTERFLY":
        calls = [row for row in quoted if str(row.get("right") or "").upper() == "CALL"]
        by_exp: dict[str, list[dict[str, Any]]] = {}
        for row in calls:
            by_exp.setdefault(str(row.get("expiration") or ""), []).append(row)
        best = None
        for expiration, rows in by_exp.items():
            rows = sorted(rows, key=lambda row: _num(row.get("strike")) or 0)
            strikes = [_num(row.get("strike")) or 0 for row in rows]
            for index, body in enumerate(rows):
                body_strike = strikes[index]
                for left in range(index):
                    width = body_strike - strikes[left]
                    if width <= 0:
                        continue
                    right_strike = body_strike + width
                    if right_strike not in strikes:
                        continue
                    lower = rows[left]
                    upper = rows[strikes.index(right_strike)]
                    debit = (_num(lower.get("ask")) or 0) - 2 * (_num(body.get("bid")) or 0) + (_num(upper.get("ask")) or 0)
                    if debit <= 0 or debit >= width:
                        continue
                    score = abs(body_strike - spot) + debit
                    candidate = {
                        "ok": True,
                        "structure": name,
                        "symbol": body.get("symbol"),
                        "expiration": expiration,
                        "dte": body.get("dte"),
                        "strike": body_strike,
                        "wing_strike": width,
                        "debit": round(debit, 4),
                        "score": body.get("score"),
                        "buy_only": True,
                        "legs": [_leg(lower, "buy"), _leg(body, "sell", 2), _leg(upper, "buy")],
                        "_rank": score,
                    }
                    if best is None or candidate["_rank"] < best["_rank"]:
                        best = candidate
        if best is None:
            return {"ok": False, "structure": name, "reason": "No quoted call butterfly with a real debit."}
        best.pop("_rank", None)
        return best
    return {"ok": False, "structure": name, "reason": "That Options structure is not on this desk."}


def rank_structures(contracts: list[dict[str, Any]], *, spot: float) -> list[dict[str, Any]]:
    """Rank the readable Options structures. Rank 1 is the best real pick. Unread stays off the list."""
    names = ("LONG_CALL", "LONG_PUT", "PUT_CREDIT_SPREAD", "CALL_CREDIT_SPREAD", "CALL_BUTTERFLY")
    picks = []
    for name in names:
        picked = pick_structure(contracts, structure=name, spot=spot)
        if not picked.get("ok"):
            continue
        score = _num(picked.get("score"))
        picked["rank_score"] = score if score is not None else -1.0
        picks.append(picked)
    picks.sort(key=lambda row: (-float(row.get("rank_score") or -1), str(row.get("structure") or "")))
    top = picks[:3]
    for index, row in enumerate(top, start=1):
        row["rank"] = index
    return top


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
