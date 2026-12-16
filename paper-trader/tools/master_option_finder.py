#!/usr/bin/env python3
"""Master Option Finder — callable tool mirroring the workbook strike engine.

Expected-move bounds, delta-targeted strike selection, liquidity / earnings /
sizing gates, and GREEN/RED per-strike signals.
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


def expected_move(price: float, iv: float, dte: int) -> float:
    return float(price) * float(iv) * math.sqrt(max(dte, 1) / 365.0)


def _snap(strike: float, increment: float) -> float:
    inc = max(increment, 0.01)
    return round(strike / inc) * inc


def _approx_delta(spot: float, strike: float, iv: float, dte: int, option_type: str) -> float:
    vol = max(spot * iv * math.sqrt(max(dte, 1) / 365.0), 1e-6)
    x = (spot - strike) / vol
    # logistic proxy for N(d1)
    call_delta = 1.0 / (1.0 + math.exp(-x))
    call_delta = min(0.99, max(0.01, call_delta))
    if option_type == "CALL":
        return call_delta
    return -call_delta


def _moneyness(spot: float, strike: float, option_type: str) -> str:
    if abs(strike - spot) / max(spot, 1e-9) <= 0.005:
        return "ATM"
    itm = (option_type == "CALL" and strike < spot) or (option_type == "PUT" and strike > spot)
    return "ITM" if itm else "OTM"


def _signal(
    *,
    spread_pct: float,
    oi: int,
    delta: float,
    earnings_days: int,
    dte: int,
    strike: float,
    account_value: float,
    max_risk_pct: float,
) -> tuple[str, str]:
    abs_d = abs(delta)
    size_ok = (strike * 100) <= (account_value * max_risk_pct * 10)
    if (
        spread_pct <= 0.05
        and oi >= 500
        and 0.15 <= abs_d <= 0.70
        and earnings_days > dte
        and size_ok
    ):
        return (
            "GREEN: Optimal Strike",
            f"Tight Spread | High OI | {abs_d:.2f} Delta Fit | Earnings Clear",
        )
    if spread_pct > 0.05:
        fail = "Wide Spread"
    elif oi < 500:
        fail = "Low Liquidity"
    elif earnings_days <= dte:
        fail = "Earnings Risk"
    else:
        fail = "Delta/Size Out of Range"
    reason_bits = [
        "Spread > 5%" if spread_pct > 0.05 else "OK Spread",
        "OI < 500" if oi < 500 else "OI OK",
        "Earnings Inside DTE" if earnings_days <= dte else "Earnings OK",
        (
            "Delta Out of Band"
            if abs_d < 0.15 or abs_d > 0.70
            else ("Size Over Risk Budget" if not size_ok else "Check Size/Δ")
        ),
    ]
    return f"RED: Avoid — {fail}", "RED: " + " / ".join(reason_bits)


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
    strike_increment: float = 5.0,
    chain: Iterable[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Select optimal strike and score a ±15% ladder with GREEN/RED signals.

    ``chain`` (optional): iterable of dicts with keys strike, bid, ask, oi,
    volume, delta, theta, iv, type — when omitted, a synthetic ladder is built
    from spot/IV (offline / fallback path).
    """
    spot = float(underlying_price)
    move = expected_move(spot, iv, dte)
    upper = spot + move
    lower = spot - move
    mode = strategy_mode if strategy_mode in (
        "Covered Call",
        "Cash-Secured Put",
        "Bull Call Spread",
        "Bear Put Spread",
        "Long Call / Put",
    ) else "Cash-Secured Put"
    seller = mode in SELLER_MODES
    # Long Call / Put defaults to CALL leg for selector; debit puts use Bear Put path
    if mode == "Bear Put Spread":
        opt_type = "PUT"
    elif mode in CALL_MODES or mode == "Long Call / Put":
        opt_type = "CALL" if mode != "Cash-Secured Put" else "PUT"
        if mode == "Long Call / Put":
            opt_type = "CALL"
    else:
        opt_type = "PUT" if mode == "Cash-Secured Put" else "CALL"

    target_abs_delta = 0.25 if seller else 0.60

    if seller:
        if opt_type == "PUT":
            rec = _snap(max(lower, spot - 0.85 * move), strike_increment)
        else:
            rec = _snap(min(upper, spot + 0.85 * move), strike_increment)
    else:
        if opt_type == "CALL":
            rec = _snap(spot - 0.15 * move, strike_increment)
        else:
            rec = _snap(spot + 0.15 * move, strike_increment)

    # Build ladder strikes −7…+7 increments (~±15% when increment≈spot*0.02)
    if chain:
        rows_in = list(chain)
    else:
        rows_in = []
        for i in range(-7, 8):
            k = _snap(spot + i * strike_increment, strike_increment)
            theo = max(0.05, move * 0.55 * math.exp(-abs(k - spot) / max(move, 0.01)))
            delta = _approx_delta(spot, k, iv, dte, opt_type)
            rows_in.append(
                {
                    "strike": k,
                    "type": opt_type,
                    "bid": max(0.01, theo * 0.98),
                    "ask": theo * 1.02,
                    "oi": max(100, 2500 - abs(i) * 150),
                    "volume": max(50, 800 - abs(i) * 40),
                    "delta": delta,
                    "theta": -(theo / max(dte, 1)),
                    "iv": iv,
                }
            )

    ladder: list[StrikeRow] = []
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
        delta = float(raw.get("delta") if raw.get("delta") is not None else _approx_delta(spot, k, iv, dte, typ))
        theta = float(raw.get("theta") if raw.get("theta") is not None else -(mid / max(dte, 1)))
        row_iv = float(raw.get("iv") if raw.get("iv") is not None else iv)
        be = k + mid if typ == "CALL" else k - mid
        roc = (mid / k) * (365 / max(dte, 1)) if k else 0.0
        sig, reason = _signal(
            spread_pct=spread,
            oi=oi,
            delta=delta,
            earnings_days=int(earnings_days),
            dte=int(dte),
            strike=k,
            account_value=float(account_value),
            max_risk_pct=float(max_risk_pct),
        )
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
            )
        )

    # Premium / P&L heuristics for recommended strike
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
            "strike_increment": strike_increment,
        },
        "expected_move": {
            "one_sd": round(move, 4),
            "upper": round(upper, 4),
            "lower": round(lower, 4),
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
        },
        "ladder": [asdict(r) for r in ladder],
        "green_signals_count": green_count,
        "best_ladder_annualized_roc": round(best_roc, 6),
        "chain_source": "live" if chain is not None else "synthetic_fallback",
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
    )
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        rec = result["recommendation"]
        print(f"{TOOL_LABEL} · {result['ticker']} · {result['strategy_mode']}")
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
