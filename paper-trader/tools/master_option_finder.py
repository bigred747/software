#!/usr/bin/env python3
"""Master Option Finder — product-specific strike algorithms + GREEN/RED signals.

Classes:
  INDEX_ETF   — SPY/QQQ/IWM/DIA (BS/Bjerksund proxy + IVR-adjusted EM)
  MEGA_TECH   — NVDA/TSLA/AAPL/MSFT/META/AMZN (skew + earnings crush + ATR walls)
  LEVERAGED   — TQQQ/SOXL/GLD/SLV/XLE (wider buffers, tight liquidity, 21–45 DTE)
  DIVIDEND    — blue-chip / value (ex-div early-assignment guard)
"""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import asdict, dataclass
from typing import Any, Iterable

TOOL_ID = "master_option_finder"
TOOL_LABEL = "Master Option Finder"

SELLER_MODES = {"Covered Call", "Cash-Secured Put"}
CALL_MODES = {"Covered Call", "Bull Call Spread", "Long Call / Put"}

INDEX_ETFS = {"SPY", "QQQ", "IWM", "DIA"}
MEGA_TECH = {"NVDA", "TSLA", "AAPL", "MSFT", "META", "AMZN"}
LEVERAGED = {"TQQQ", "SOXL", "GLD", "SLV", "XLE"}
DIVIDEND_BLUE = {
    "JNJ", "PG", "KO", "PEP", "MRK", "PFE", "XOM", "CVX", "IBM", "VZ",
    "T", "MO", "PM", "HD", "WMT", "MCD", "ABBV", "UNH", "CAT", "BA",
}


@dataclass
class StrikeRow:
    strike: float
    option_type: str
    moneyness: str
    bid: float
    ask: float
    mid: float
    spread_pct: float
    open_interest: int
    volume: int
    delta: float
    theta: float
    iv: float
    breakeven: float
    annualized_roc: float
    signal: str
    reason: str
    product_class: str = ""
    pop: float = 0.0
    liquidity_score: float = 0.0
    expected_value: float = 0.0
    expiration: str = ""
    dte: int = 0
    buy_ok: bool = False


def product_class(ticker: str) -> str:
    t = str(ticker or "").upper().strip()
    if t in INDEX_ETFS:
        return "INDEX_ETF"
    if t in MEGA_TECH:
        return "MEGA_TECH"
    if t in LEVERAGED:
        return "LEVERAGED"
    if t in DIVIDEND_BLUE:
        return "DIVIDEND"
    return "GENERAL"


def expected_move(price: float, iv: float, dte: int, iv_rank: float = 0.45) -> float:
    """IV Rank-adjusted expected move: Price * IV * sqrt(DTE/365) * IVR scale."""
    base = float(price) * float(iv) * math.sqrt(max(dte, 1) / 365.0)
    # Mild IVR tilt: high IVR → slightly wider EM; low IVR → tighter
    scale = 0.90 + 0.20 * max(0.0, min(1.0, float(iv_rank)))
    return base * scale


def delta_band(cls: str, seller: bool) -> tuple[float, float]:
    if cls == "INDEX_ETF":
        return (0.16, 0.25) if seller else (0.60, 0.70)
    if cls == "MEGA_TECH":
        return (0.20, 0.30) if seller else (0.55, 0.65)
    if cls == "LEVERAGED":
        return (0.15, 0.22) if seller else (0.55, 0.65)
    if cls == "DIVIDEND":
        return (0.20, 0.30) if seller else (0.55, 0.65)
    return (0.16, 0.30) if seller else (0.55, 0.70)


def max_spread_pct(cls: str) -> float:
    return 0.04 if cls == "LEVERAGED" else 0.05


def _snap(strike: float, increment: float) -> float:
    inc = max(increment, 0.01)
    return round(strike / inc) * inc


def _norm_cdf(x: float) -> float:
    """Abramowitz–Stegun approximation for N(x)."""
    # logistic is fine for ranking; tighten with erf-like poly
    t = 1.0 / (1.0 + 0.2316419 * abs(x))
    d = 0.3989423 * math.exp(-0.5 * x * x)
    p = d * t * (0.3193815 + t * (-0.3565638 + t * (1.781478 + t * (-1.821256 + t * 1.330274))))
    return 1.0 - p if x > 0 else p


def _approx_delta(spot: float, strike: float, iv: float, dte: int, option_type: str, r: float = 0.045) -> float:
    """Black-Scholes call/put delta proxy (European); good enough for strike ranking."""
    t = max(dte, 1) / 365.0
    sigma = max(float(iv), 1e-4)
    if t <= 0 or spot <= 0 or strike <= 0:
        return 0.5 if option_type == "CALL" else -0.5
    d1 = (math.log(spot / strike) + (r + 0.5 * sigma * sigma) * t) / (sigma * math.sqrt(t))
    call_delta = _norm_cdf(d1)
    call_delta = min(0.99, max(0.01, call_delta))
    if option_type == "CALL":
        return call_delta
    return call_delta - 1.0  # put delta


def _moneyness(spot: float, strike: float, option_type: str) -> str:
    if abs(strike - spot) / max(spot, 1e-9) <= 0.005:
        return "ATM"
    itm = (option_type == "CALL" and strike < spot) or (option_type == "PUT" and strike > spot)
    return "ITM" if itm else "OTM"


def _liquidity_score(spread_pct: float, oi: int, volume: int, max_spread: float) -> float:
    spread_ok = max(0.0, 1.0 - spread_pct / max(max_spread, 1e-6))
    oi_ok = min(1.0, oi / 2000.0)
    vol_ok = min(1.0, volume / 800.0)
    return round(0.45 * spread_ok + 0.35 * oi_ok + 0.20 * vol_ok, 4)


def _signal(
    *,
    cls: str,
    seller: bool,
    spread_pct: float,
    oi: int,
    delta: float,
    earnings_days: int,
    ex_div_days: int,
    dte: int,
    strike: float,
    mid: float,
    dividend_amount: float,
    account_value: float,
    max_risk_pct: float,
) -> tuple[str, str]:
    lo, hi = delta_band(cls, seller)
    abs_d = abs(delta)
    max_sp = max_spread_pct(cls)
    size_ok = (strike * 100) <= (account_value * max_risk_pct * 10)
    delta_ok = lo <= abs_d <= hi
    earnings_ok = earnings_days > dte
    # Ex-div early assignment: safe if ex-div outside DTE OR extrinsic > dividend
    extrinsic = max(0.0, mid)  # approx; synthetic mid ≈ time value for OTM
    exdiv_ok = ex_div_days > dte or extrinsic > max(float(dividend_amount), 0.01)
    # Leveraged: enforce DTE window preference on GREEN
    dte_ok = True if cls != "LEVERAGED" else (21 <= dte <= 45)

    if (
        spread_pct <= max_sp + 1e-9
        and oi >= 500
        and delta_ok
        and earnings_ok
        and exdiv_ok
        and size_ok
        and dte_ok
    ):
        return (
            "GREEN: Optimal Strike",
            f"Tight Spread | High OI | {abs_d:.2f} Δ in {lo:.2f}–{hi:.2f} ({cls}) | Events Clear",
        )

    if spread_pct > max_sp:
        fail = "Wide Spread"
    elif oi < 500:
        fail = "Low Liquidity"
    elif not earnings_ok:
        fail = "Earnings Risk"
    elif not exdiv_ok:
        fail = "Ex-Div Assignment Risk"
    elif not dte_ok:
        fail = "DTE Outside 21–45 Window"
    elif not delta_ok:
        fail = f"Delta Outside {lo:.2f}–{hi:.2f} Band"
    elif not size_ok:
        fail = "Capital Exceeds Account Max Risk %"
    else:
        fail = "Failed Institutional Checks"

    reason_bits = [
        f"Spread > {max_sp:.0%}" if spread_pct > max_sp else "OK Spread",
        "OI < 500" if oi < 500 else "OI OK",
        "Earnings Inside DTE" if not earnings_ok else "Earnings OK",
        "Ex-Div Trap" if not exdiv_ok else "Ex-Div OK",
        f"Δ {abs_d:.2f} vs {lo:.2f}–{hi:.2f}" if not delta_ok else f"Δ Fit {abs_d:.2f}",
        "Size Over Risk" if not size_ok else "Size OK",
    ]
    return f"RED: Avoid — {fail}", "RED: " + " / ".join(reason_bits)


def _target_strike(
    *,
    cls: str,
    seller: bool,
    opt_type: str,
    spot: float,
    move: float,
    iv_rank: float,
    atr: float,
    skew_25d: float,
    strike_increment: float,
) -> float:
    """Product-class optimal strike relative to expected-move / ATR walls."""
    # Skew: positive put skew → push put strikes further OTM for sellers
    skew_adj = 1.0 + max(-0.15, min(0.25, skew_25d)) if opt_type == "PUT" else 1.0 - max(-0.15, min(0.15, skew_25d * 0.5))
    atr_wall = max(atr, move * 0.35)

    if cls == "INDEX_ETF":
        # 1.0 SD target for credit; mild ITM for debit
        factor = 1.0 * skew_adj
        if seller:
            raw = spot - factor * move if opt_type == "PUT" else spot + factor * move
        else:
            raw = spot - 0.25 * move if opt_type == "CALL" else spot + 0.25 * move
    elif cls == "MEGA_TECH":
        # Outside EM + ATR support/resistance; earnings crush widens seller buffer when IVR high
        crush = 1.0 + 0.15 * max(0.0, iv_rank - 0.50)
        factor = (1.05 if seller else 0.20) * skew_adj * crush
        wall = max(move, atr_wall)
        if seller:
            raw = spot - factor * wall if opt_type == "PUT" else spot + factor * wall
        else:
            raw = spot - 0.10 * wall if opt_type == "CALL" else spot + 0.10 * wall
    elif cls == "LEVERAGED":
        factor = 1.15 * skew_adj
        if seller:
            raw = spot - factor * move if opt_type == "PUT" else spot + factor * move
        else:
            raw = spot - 0.20 * move if opt_type == "CALL" else spot + 0.20 * move
    elif cls == "DIVIDEND":
        factor = 0.95 * skew_adj
        if seller:
            raw = spot - factor * move if opt_type == "PUT" else spot + factor * move
        else:
            raw = spot - 0.15 * move if opt_type == "CALL" else spot + 0.15 * move
    else:
        factor = 0.85
        if seller:
            raw = spot - factor * move if opt_type == "PUT" else spot + factor * move
        else:
            raw = spot - 0.15 * move if opt_type == "CALL" else spot + 0.15 * move

    return _snap(raw, strike_increment)


def find_optimal_option_strike(
    *,
    ticker: str = "SPY",
    underlying_price: float = 450.0,
    iv: float = 0.18,
    iv_rank: float = 0.45,
    dte: int = 35,
    account_value: float = 250_000.0,
    max_risk_pct: float = 0.02,
    strategy_mode: str = "Cash-Secured Put",
    earnings_days: int = 60,
    ex_div_days: int = 90,
    dividend_amount: float = 0.0,
    atr: float | None = None,
    skew_25d: float = 0.05,
    strike_increment: float = 5.0,
    chain: Iterable[dict[str, Any]] | None = None,
    right: str = "CALL",
) -> dict[str, Any]:
    """Select optimal strike and score a ±15% ladder with GREEN/RED signals."""
    spot = float(underlying_price)
    cls = product_class(ticker)
    move = expected_move(spot, iv, dte, iv_rank)
    upper = spot + move
    lower = spot - move
    atr_val = float(atr) if atr is not None else move * 0.55

    mode = strategy_mode if strategy_mode in (
        "Covered Call",
        "Cash-Secured Put",
        "Bull Call Spread",
        "Bear Put Spread",
        "Long Call / Put",
    ) else "Cash-Secured Put"
    seller = mode in SELLER_MODES

    want_right = str(right or "CALL").upper()
    if want_right not in {"CALL", "PUT"}:
        want_right = "CALL"
    if mode == "Bear Put Spread":
        opt_type = "PUT"
    elif mode == "Cash-Secured Put":
        opt_type = "PUT"
    elif mode == "Long Call / Put":
        opt_type = want_right
    elif mode in CALL_MODES:
        opt_type = "CALL"
    else:
        opt_type = "PUT"

    lo, hi = delta_band(cls, seller)
    target_abs_delta = (lo + hi) / 2.0

    rec = _target_strike(
        cls=cls,
        seller=seller,
        opt_type=opt_type,
        spot=spot,
        move=move,
        iv_rank=iv_rank,
        atr=atr_val,
        skew_25d=float(skew_25d),
        strike_increment=strike_increment,
    )

    live_chain = chain is not None
    if live_chain:
        rows_in = list(chain)
    else:
        rows_in = []
        for i in range(-7, 8):
            k = _snap(spot + i * strike_increment, strike_increment)
            theo = max(0.05, move * 0.55 * math.exp(-abs(k - spot) / max(move, 0.01)))
            # Realistic synthetic spreads: tight near ATM / 1-SD, wider far wings
            edge = min(0.09, 0.010 + 0.005 * abs(i))
            if cls == "LEVERAGED":
                edge = min(0.06, 0.012 + 0.003 * abs(i))
            delta = _approx_delta(spot, k, iv, dte, opt_type)
            rows_in.append(
                {
                    "strike": k,
                    "type": opt_type,
                    "bid": max(0.01, theo * (1.0 - edge / 2)),
                    "ask": theo * (1.0 + edge / 2),
                    "oi": max(80, 2800 - abs(i) * 180),
                    "volume": max(40, 900 - abs(i) * 50),
                    "delta": delta,
                    "theta": -(theo / max(dte, 1)),
                    "iv": iv,
                }
            )

    ladder: list[StrikeRow] = []
    max_sp = max_spread_pct(cls)
    for raw in rows_in:
        k = float(raw.get("strike", 0))
        typ = str(raw.get("type") or opt_type).upper()
        bid = float(raw.get("bid", 0))
        ask = float(raw.get("ask", 0))
        mid = (bid + ask) / 2.0 if (bid or ask) else float(raw.get("mid", 0) or 0)
        if mid <= 0 and bid and ask:
            mid = (bid + ask) / 2.0
        spread = ((ask - bid) / mid) if mid else 0.0
        oi = int(raw.get("oi") or raw.get("open_interest") or 0)
        vol = int(raw.get("volume") or 0)
        delta = float(
            raw.get("delta") if raw.get("delta") is not None else _approx_delta(spot, k, iv, dte, typ)
        )
        theta = float(raw.get("theta") if raw.get("theta") is not None else -(mid / max(dte, 1)))
        row_iv = float(raw.get("iv") if raw.get("iv") is not None else iv)
        expiration = str(raw.get("expiration") or "")
        try:
            row_dte = int(raw.get("dte") if raw.get("dte") is not None else dte)
        except (TypeError, ValueError):
            row_dte = int(dte)
        be = k + mid if typ == "CALL" else k - mid
        roc = (mid / k) * (365 / max(row_dte, 1)) if k else 0.0
        abs_d = abs(delta)
        pop = (1.0 - abs_d) if seller else abs_d
        liq = _liquidity_score(spread, oi, vol, max_sp)
        # Simple EV: premium * POP - (1-POP) * capital_at_risk fraction
        capital = k * 100 if seller else mid * 100
        ev = (mid * 100 * pop) - ((1.0 - pop) * capital * 0.15)
        sig, reason = _signal(
            cls=cls,
            seller=seller,
            spread_pct=spread,
            oi=oi,
            delta=delta,
            earnings_days=int(earnings_days),
            ex_div_days=int(ex_div_days),
            dte=int(row_dte),
            strike=k,
            mid=mid,
            dividend_amount=float(dividend_amount),
            account_value=float(account_value),
            max_risk_pct=float(max_risk_pct),
        )
        if live_chain and (ask <= 0 or not expiration):
            sig = "RED: Avoid — Ask or expiration unread"
            reason = "RED: Schwab ask or expiration unread. No contract was invented."
        ladder.append(
            StrikeRow(
                strike=round(k, 2),
                option_type=typ,
                moneyness=_moneyness(spot, k, typ),
                bid=round(bid, 4),
                ask=round(ask, 4),
                mid=round(mid, 4),
                spread_pct=round(spread, 6),
                open_interest=oi,
                volume=vol,
                delta=round(delta, 4),
                theta=round(theta, 6),
                iv=round(row_iv, 4),
                breakeven=round(be, 4),
                annualized_roc=round(roc, 6),
                signal=sig,
                reason=reason,
                product_class=cls,
                pop=round(pop, 4),
                liquidity_score=liq,
                expected_value=round(ev, 2),
                expiration=expiration,
                dte=int(row_dte),
                buy_ok=bool(live_chain and ask > 0 and expiration and typ in {"CALL", "PUT"}),
            )
        )

    dist = abs(rec - spot) / max(spot, 1e-9)
    mid_prem = max(
        0.05,
        spot * iv * math.sqrt(max(dte, 1) / 365.0) * 0.4 * (0.55 if seller else 0.95)
        * (1.1 if dist < 0.02 else 0.85 if dist < 0.05 else 0.55),
    )
    breakeven = rec + mid_prem if opt_type == "CALL" else rec - mid_prem
    pop = (1 - target_abs_delta) if seller else target_abs_delta
    if seller:
        max_profit = mid_prem * 100
        max_loss = max(0.0, rec * 100 - mid_prem * 100)
    elif mode in {"Bull Call Spread", "Bear Put Spread"}:
        max_profit = max(0.0, (strike_increment * 2 - mid_prem) * 100)
        max_loss = mid_prem * 100
    else:
        max_profit = mid_prem * 100 * 2
        max_loss = mid_prem * 100
    roc = (max_profit / max_loss) if max_loss else 0.0
    ann_roc = roc * (365 / max(dte, 1))

    green_count = sum(1 for r in ladder if r.signal.startswith("GREEN"))
    best_roc = max((r.annualized_roc for r in ladder), default=0.0)

    return {
        "tool": TOOL_ID,
        "ticker": ticker.upper(),
        "product_class": cls,
        "delta_band": {"low": lo, "high": hi, "target": target_abs_delta},
        "strategy_mode": mode,
        "option_type": opt_type,
        "mode_class": "SELLER" if seller else "BUYER",
        "inputs": {
            "underlying_price": spot,
            "iv": iv,
            "iv_rank": iv_rank,
            "dte": dte,
            "account_value": account_value,
            "max_risk_pct": max_risk_pct,
            "earnings_days": earnings_days,
            "ex_div_days": ex_div_days,
            "dividend_amount": dividend_amount,
            "atr": atr_val,
            "skew_25d": skew_25d,
            "strike_increment": strike_increment,
            "max_spread_pct": max_sp,
        },
        "expected_move": {
            "one_sd": round(move, 4),
            "upper": round(upper, 4),
            "lower": round(lower, 4),
            "atr_wall": round(atr_val, 4),
        },
        "recommendation": {
            "strike": round(rec, 2),
            "est_mid": round(mid_prem, 4),
            "breakeven": round(breakeven, 4),
            "pop": round(pop, 4),
            "max_profit": round(max_profit, 2),
            "max_loss": round(max_loss, 2),
            "roc": round(roc, 6),
            "annualized_roc": round(ann_roc, 6),
            "target_abs_delta": target_abs_delta,
            "algorithm": cls,
        },
        "ladder": [asdict(r) for r in ladder],
        "green_signals_count": green_count,
        "best_ladder_annualized_roc": round(best_roc, 6),
        "chain_source": ("live" if chain else "unread") if live_chain else "synthetic_fallback",
        "expiration": next((r.expiration for r in ladder if r.expiration), ""),
        "dte": next((r.dte for r in ladder if r.dte), int(dte)),
        "paper_only": True,
        "live_locked": True,
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=TOOL_LABEL)
    p.add_argument("--ticker", default="SPY")
    p.add_argument("--price", type=float, default=450.0)
    p.add_argument("--iv", type=float, default=0.18)
    p.add_argument("--dte", type=int, default=35)
    p.add_argument("--mode", default="Cash-Secured Put")
    p.add_argument("--account", type=float, default=250000)
    p.add_argument("--risk", type=float, default=0.02)
    p.add_argument("--earnings-days", type=int, default=60)
    p.add_argument("--ex-div-days", type=int, default=90)
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    result = find_optimal_option_strike(
        ticker=args.ticker,
        underlying_price=args.price,
        iv=args.iv,
        dte=args.dte,
        strategy_mode=args.mode,
        account_value=args.account,
        max_risk_pct=args.risk,
        earnings_days=args.earnings_days,
        ex_div_days=args.ex_div_days,
    )
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        rec = result["recommendation"]
        print(f"{TOOL_LABEL} · {result['ticker']} · {result['product_class']} · {result['strategy_mode']}")
        print(
            f"1-SD move ${result['expected_move']['one_sd']:.2f} "
            f"[{result['expected_move']['lower']:.2f} … {result['expected_move']['upper']:.2f}]"
        )
        print(f"Recommended strike ${rec['strike']:.2f} · POP {rec['pop']:.0%} · Ann ROC {rec['annualized_roc']:.1%}")
        print(f"GREEN strikes: {result['green_signals_count']} / {len(result['ladder'])}")
        for row in result["ladder"]:
            print(f"  {row['strike']:>8.2f}  {row['signal']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
