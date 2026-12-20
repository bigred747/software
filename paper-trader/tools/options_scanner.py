#!/usr/bin/env python3
"""Live multi-ticker / multi-strike Options Scanner with GREEN/RED ranking.

Ranks by Expected Value (EV), Probability of Profit (POP %), Annualized ROC %,
IV Rank, and Liquidity Score. Uses master_option_finder product-class algorithms.
"""

from __future__ import annotations

import argparse
import json
from typing import Any

try:
    from tools.master_option_finder import (  # type: ignore
        TOOL_ID as FINDER_ID,
        find_optimal_option_strike,
        product_class,
    )
except ImportError:
    from master_option_finder import (  # type: ignore
        TOOL_ID as FINDER_ID,
        find_optimal_option_strike,
        product_class,
    )

TOOL_ID = "options_scanner"
TOOL_LABEL = "Options Scanner"

DEFAULT_WATCHLIST = ["SPY", "QQQ", "IWM", "NVDA", "AAPL", "TSLA", "TQQQ", "GLD"]

# Rough offline reference prices when desk market is unavailable
_REF_PX = {
    "SPY": 520.0,
    "QQQ": 450.0,
    "IWM": 210.0,
    "DIA": 390.0,
    "NVDA": 130.0,
    "TSLA": 250.0,
    "AAPL": 190.0,
    "MSFT": 420.0,
    "META": 500.0,
    "AMZN": 185.0,
    "TQQQ": 65.0,
    "SOXL": 35.0,
    "GLD": 220.0,
    "SLV": 28.0,
    "XLE": 90.0,
}


def _ref_price(ticker: str, prices: dict[str, float] | None) -> float:
    t = ticker.upper()
    if prices and t in prices and prices[t] > 0:
        return float(prices[t])
    return float(_REF_PX.get(t, 100.0))


def _ref_iv(ticker: str, iv_map: dict[str, float] | None) -> float:
    t = ticker.upper()
    if iv_map and t in iv_map:
        return float(iv_map[t])
    cls = product_class(t)
    if cls == "LEVERAGED":
        return 0.45
    if cls == "MEGA_TECH":
        return 0.32
    if cls == "INDEX_ETF":
        return 0.16
    return 0.22


def scan_options(
    *,
    watchlist: list[str] | None = None,
    prices: dict[str, float] | None = None,
    iv_map: dict[str, float] | None = None,
    iv_rank: float = 0.45,
    dte: int = 35,
    account_value: float = 250_000.0,
    max_risk_pct: float = 0.02,
    strategy_mode: str = "Cash-Secured Put",
    earnings_days: int = 60,
    ex_div_days: int = 90,
    strike_increment: float | None = None,
    green_only: bool = False,
    top_n: int = 40,
    chains: dict[str, list[dict[str, Any]]] | None = None,
    live_only: bool = False,
    right: str = "CALL",
) -> dict[str, Any]:
    """Scan watchlist; return ranked rows with GREEN/RED per strike/ticker."""
    tickers = [str(t).upper().strip() for t in (watchlist or DEFAULT_WATCHLIST) if str(t).strip()]
    if not tickers:
        tickers = list(DEFAULT_WATCHLIST)

    rows: list[dict[str, Any]] = []
    per_ticker: list[dict[str, Any]] = []

    for ticker in tickers:
        live_chain = None
        if live_only:
            px = float((prices or {}).get(ticker) or 0)
            live_chain = list((chains or {}).get(ticker) or [])
            if px <= 0 or not live_chain:
                per_ticker.append(
                    {
                        "ticker": ticker,
                        "product_class": product_class(ticker),
                        "price": px if px > 0 else None,
                        "iv": None,
                        "recommended_strike": None,
                        "pop": None,
                        "annualized_roc": None,
                        "green_signals_count": 0,
                        "signal": "RED: Avoid — Chain or price unread",
                        "delta_band": {},
                    }
                )
                rows.append(
                    {
                        "ticker": ticker,
                        "product_class": product_class(ticker),
                        "strike": None,
                        "option_type": str(right or "CALL").upper(),
                        "strategy_mode": strategy_mode,
                        "mid": None,
                        "spread_pct": None,
                        "open_interest": None,
                        "delta": None,
                        "pop": None,
                        "annualized_roc": None,
                        "liquidity_score": 0,
                        "expected_value": 0,
                        "iv_rank": iv_rank,
                        "signal": "RED: Avoid — Chain or price unread",
                        "reason": "Schwab chain or underlying price is unread. No contract was invented.",
                        "expiration": "",
                        "dte": None,
                        "ask": None,
                        "bid": None,
                        "buy_ok": False,
                    }
                )
                continue
        else:
            px = _ref_price(ticker, prices)
        iv = _ref_iv(ticker, iv_map)
        inc = float(strike_increment) if strike_increment else (1.0 if px < 50 else 5.0 if px < 500 else 10.0)
        result = find_optimal_option_strike(
            ticker=ticker,
            underlying_price=px,
            iv=iv,
            iv_rank=iv_rank,
            dte=dte,
            account_value=account_value,
            max_risk_pct=max_risk_pct,
            strategy_mode=strategy_mode,
            earnings_days=earnings_days,
            ex_div_days=ex_div_days,
            strike_increment=inc,
            chain=live_chain,
            right=right,
        )
        rec = result["recommendation"]
        green_n = result["green_signals_count"]
        ticker_signal = "GREEN: Optimal Strike" if green_n > 0 else "RED: Avoid — No Passing Strikes"
        per_ticker.append(
            {
                "ticker": ticker,
                "product_class": result["product_class"],
                "price": px,
                "iv": iv,
                "recommended_strike": rec["strike"],
                "pop": rec["pop"],
                "annualized_roc": rec["annualized_roc"],
                "green_signals_count": green_n,
                "signal": ticker_signal,
                "delta_band": result["delta_band"],
            }
        )
        for leg in result["ladder"]:
            if green_only and not str(leg.get("signal", "")).startswith("GREEN"):
                continue
            rows.append(
                {
                    "ticker": ticker,
                    "product_class": result["product_class"],
                    "strike": leg["strike"],
                    "option_type": leg["option_type"],
                    "strategy_mode": strategy_mode,
                    "mid": leg["mid"],
                    "spread_pct": leg["spread_pct"],
                    "open_interest": leg["open_interest"],
                    "delta": leg["delta"],
                    "pop": leg.get("pop", rec["pop"]),
                    "annualized_roc": leg["annualized_roc"],
                    "liquidity_score": leg.get("liquidity_score", 0),
                    "expected_value": leg.get("expected_value", 0),
                    "iv_rank": iv_rank,
                    "signal": leg["signal"],
                    "reason": leg["reason"],
                    "expiration": leg.get("expiration") or "",
                    "dte": leg.get("dte"),
                    "ask": leg.get("ask"),
                    "bid": leg.get("bid"),
                    "buy_ok": bool(leg.get("buy_ok")),
                }
            )

    # Rank: GREEN first, then EV, Ann ROC, liquidity, IVR
    def _rank_key(r: dict[str, Any]) -> tuple:
        green = 1 if str(r.get("signal", "")).startswith("GREEN") else 0
        return (
            green,
            float(r.get("expected_value") or 0),
            float(r.get("annualized_roc") or 0),
            float(r.get("liquidity_score") or 0),
            float(r.get("iv_rank") or 0),
            float(r.get("pop") or 0),
        )

    rows.sort(key=_rank_key, reverse=True)
    if top_n and top_n > 0:
        rows = rows[: int(top_n)]

    green_rows = sum(1 for r in rows if str(r.get("signal", "")).startswith("GREEN"))
    return {
        "tool": TOOL_ID,
        "finder": FINDER_ID,
        "strategy_mode": strategy_mode,
        "dte": dte,
        "watchlist": tickers,
        "tickers_scanned": len(tickers),
        "rows": rows,
        "per_ticker": per_ticker,
        "green_rows": green_rows,
        "red_rows": len(rows) - green_rows,
        "ranking": ["GREEN", "expected_value", "annualized_roc", "liquidity_score", "iv_rank", "pop"],
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=TOOL_LABEL)
    p.add_argument("--watchlist", default=",".join(DEFAULT_WATCHLIST))
    p.add_argument("--dte", type=int, default=35)
    p.add_argument("--mode", default="Cash-Secured Put")
    p.add_argument("--account", type=float, default=250000)
    p.add_argument("--risk", type=float, default=0.02)
    p.add_argument("--green-only", action="store_true")
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    wl = [x.strip() for x in args.watchlist.split(",") if x.strip()]
    result = scan_options(
        watchlist=wl,
        dte=args.dte,
        strategy_mode=args.mode,
        account_value=args.account,
        max_risk_pct=args.risk,
        green_only=args.green_only,
    )
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"{TOOL_LABEL} · {result['tickers_scanned']} tickers · GREEN {result['green_rows']} / {len(result['rows'])}")
        for row in result["rows"][:20]:
            print(
                f"  {row['ticker']:6} {row['strike']:>8.2f}  "
                f"POP {row['pop']:.0%}  ROC {row['annualized_roc']:.1%}  {row['signal']}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
