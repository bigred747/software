#!/usr/bin/env python3
"""401(k) Portfolio & Compliance Scanner — fee drag, drift, match, pacing.

Flags high expense ratios (ER > 0.25%), asset-class drift (> 5% off target),
uncaptured employer match, and early paycheck cap-out / true-up risk.
Emits GREEN/RED signals aligned with the Master 401k six-card banner.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from typing import Any

try:
    from tools.master_401k_planner import (  # type: ignore
        evaluate_master_401k,
        catchup_tier,
        DEFERRAL,
        ADDITIONS_415C,
    )
except ImportError:
    from master_401k_planner import (  # type: ignore
        evaluate_master_401k,
        catchup_tier,
        DEFERRAL,
        ADDITIONS_415C,
    )

TOOL_ID = "k401_scanner"
TOOL_LABEL = "401k Fund / Fee / Match Scanner"

ER_FLAG = 0.0025  # 0.25%
DRIFT_FLAG = 0.05  # 5%

DEFAULT_HOLDINGS = [
    {"name": "Large Cap Index", "ticker": "FXAIX", "weight": 0.40, "target": 0.40, "er": 0.00015, "asset_class": "US Equity"},
    {"name": "Intl Index", "ticker": "FTIHX", "weight": 0.15, "target": 0.15, "er": 0.0006, "asset_class": "Intl Equity"},
    {"name": "Small Cap", "ticker": "FSSNX", "weight": 0.10, "target": 0.15, "er": 0.00025, "asset_class": "US Equity"},
    {"name": "Bond Index", "ticker": "FXNAX", "weight": 0.20, "target": 0.15, "er": 0.00025, "asset_class": "Fixed Income"},
    {"name": "Target Date 2055", "ticker": "FFFHX", "weight": 0.10, "target": 0.05, "er": 0.0065, "asset_class": "Blend"},
    {"name": "Stable Value", "ticker": "SVF", "weight": 0.05, "target": 0.10, "er": 0.0040, "asset_class": "Cash"},
]


@dataclass
class HoldingFlag:
    name: str
    ticker: str
    weight: float
    target: float
    drift: float
    er: float
    asset_class: str
    signal: str
    reason: str


def scan_k401(
    *,
    holdings: list[dict[str, Any]] | None = None,
    age: int = 45,
    birth_year: int = 1981,
    tax_year: int = 2026,
    salary: float = 120_000.0,
    pay_periods: int = 26,
    paychecks_remaining: int = 12,
    pretax_pct: float = 0.06,
    roth_pct: float = 0.04,
    match_rate: float = 0.50,
    match_cap_pct: float = 0.06,
    prior_year_fica: float = 140_000.0,
    catchup_roth_share: float = 1.0,
    ytd_employee_deferral: float = 12_000.0,
    ytd_all_sources: float = 15_000.0,
    pretax_balance: float = 250_000.0,
    roth_balance: float = 75_000.0,
    match_balance: float = 40_000.0,
    expected_return: float = 0.07,
    retire_age: int = 65,
    er_threshold: float = ER_FLAG,
    drift_threshold: float = DRIFT_FLAG,
) -> dict[str, Any]:
    """Scan plan holdings + IRS compliance; return GREEN/RED fund and banner signals."""
    rows_in = holdings if holdings is not None else [dict(h) for h in DEFAULT_HOLDINGS]
    flags: list[HoldingFlag] = []
    high_er: list[str] = []
    drift_hits: list[str] = []
    weight_sum = 0.0
    target_sum = 0.0
    fee_drag = 0.0

    for raw in rows_in:
        name = str(raw.get("name") or raw.get("ticker") or "Fund")
        ticker = str(raw.get("ticker") or "").upper()
        w = float(raw.get("weight") or 0)
        t = float(raw.get("target") if raw.get("target") is not None else w)
        er = float(raw.get("er") or raw.get("expense_ratio") or 0)
        ac = str(raw.get("asset_class") or raw.get("assetClass") or "")
        drift = abs(w - t)
        weight_sum += w
        target_sum += t
        fee_drag += w * er
        reasons: list[str] = []
        if er > er_threshold:
            reasons.append(f"ER {er:.2%} > {er_threshold:.2%}")
            high_er.append(ticker or name)
        if drift > drift_threshold:
            reasons.append(f"Drift {drift:.1%} off target {t:.0%}")
            drift_hits.append(ticker or name)
        if reasons:
            sig = f"RED: Avoid — {reasons[0]}"
            reason = "RED: " + " / ".join(reasons)
        else:
            sig = "GREEN: Optimal Strike" if False else "GREEN: Holding OK"
            # Prefer compliance wording for 401k
            sig = "GREEN: Fund Clear"
            reason = f"ER {er:.3%} · drift {drift:.1%} · within bands"
        flags.append(
            HoldingFlag(
                name=name,
                ticker=ticker,
                weight=round(w, 4),
                target=round(t, 4),
                drift=round(drift, 4),
                er=round(er, 6),
                asset_class=ac,
                signal=sig,
                reason=reason,
            )
        )

    # Compliance via Master 401k engine (same 6 banner signals)
    plan = evaluate_master_401k(
        age=age,
        birth_year=birth_year,
        tax_year=tax_year,
        salary=salary,
        pay_periods=pay_periods,
        paychecks_remaining=paychecks_remaining,
        pretax_pct=pretax_pct,
        roth_pct=roth_pct,
        match_rate=match_rate,
        match_cap_pct=match_cap_pct,
        prior_year_fica=prior_year_fica,
        catchup_roth_share=catchup_roth_share,
        ytd_employee_deferral=ytd_employee_deferral,
        ytd_all_sources=ytd_all_sources,
        pretax_balance=pretax_balance,
        roth_balance=roth_balance,
        match_balance=match_balance,
        expected_return=expected_return,
        retire_age=retire_age,
        target_weights=[float(h.get("target") if h.get("target") is not None else h.get("weight") or 0) for h in rows_in],
    )

    # Override / enrich signal 6 with fee-drag + weight sum
    weights_ok = abs(weight_sum - 1.0) < 1e-3 or abs(target_sum - 1.0) < 1e-3
    fee_ok = fee_drag <= er_threshold + 1e-9 or not high_er
    # Weighted avg ER under 0.25% AND no single high-ER fund preferred for GREEN
    portfolio_ok = weights_ok and len(high_er) == 0 and len(drift_hits) == 0

    banner = list(plan["signals"])
    # Replace signal 6 detail with fee/drift scan outcome
    for i, s in enumerate(banner):
        if int(s.get("id") or 0) == 6:
            banner[i] = {
                "id": 6,
                "name": "Portfolio Target Weights (= 100%) & Low Fee-Drag Scan",
                "status": "GREEN" if portfolio_ok else "RED",
                "detail": (
                    f"Weights {weight_sum:.0%} · fee-drag {fee_drag:.3%} · "
                    f"high-ER {len(high_er)} · drift {len(drift_hits)}"
                ),
            }

    # Match capture explicit flag
    deferral_pct = pretax_pct + roth_pct
    match_captured = deferral_pct + 1e-9 >= match_cap_pct
    # Early cap-out / true-up: if remaining paychecks would overshoot headroom badly
    headroom = plan["paycheck"]["headroom"]
    per_pay = plan["paycheck"]["pretax"] + plan["paycheck"]["roth"]
    early_capout = paychecks_remaining > 0 and per_pay * paychecks_remaining > headroom * 1.05

    fund_signals = [
        {
            "id": "fee_drag",
            "name": "Expense Ratio / Fee Drag",
            "status": "GREEN" if len(high_er) == 0 else "RED",
            "detail": (
                f"Weighted ER {fee_drag:.3%} · flagged funds: {', '.join(high_er) or 'none'}"
            ),
        },
        {
            "id": "drift",
            "name": "Asset-Class Drift (>5%)",
            "status": "GREEN" if len(drift_hits) == 0 else "RED",
            "detail": f"Drift hits: {', '.join(drift_hits) or 'none'}",
        },
        {
            "id": "match",
            "name": "Employer Match Capture",
            "status": "GREEN" if match_captured else "RED",
            "detail": f"Deferral {deferral_pct:.2%} vs match cap {match_cap_pct:.2%}",
        },
        {
            "id": "trueup",
            "name": "Paycheck Cap-Out / True-Up Risk",
            "status": "GREEN" if not early_capout else "RED",
            "detail": (
                "Pacing within headroom"
                if not early_capout
                else f"Projected deferral exceeds headroom ${headroom:,.0f} — true-up risk"
            ),
        },
    ]

    year = 2027 if int(tax_year) >= 2027 else 2026
    tier = catchup_tier(int(age))

    return {
        "tool": TOOL_ID,
        "tax_year": year,
        "catchup_tier": tier,
        "limits": {
            "elective_deferral": DEFERRAL[year][tier],
            "section_415c": ADDITIONS_415C[year][tier],
            "secure_roth_fica_threshold": plan["limits"]["secure_roth_fica_threshold"],
            "year": year,
            "source": plan["limits"]["source"],
            "label": plan["limits"]["label"],
            "er_threshold": er_threshold,
            "drift_threshold": drift_threshold,
        },
        "portfolio": {
            "weight_sum": round(weight_sum, 4),
            "target_sum": round(target_sum, 4),
            "fee_drag": round(fee_drag, 6),
            "high_er_funds": high_er,
            "drift_funds": drift_hits,
        },
        "holdings": [asdict(f) for f in flags],
        "fund_signals": fund_signals,
        "signals": banner,  # 6 top banner cards (signal 6 enriched)
        "compliance": plan,
        "all_green": all(s["status"] == "GREEN" for s in banner)
        and all(s["status"] == "GREEN" for s in fund_signals),
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=TOOL_LABEL)
    p.add_argument("--age", type=int, default=45)
    p.add_argument("--tax-year", type=int, default=2026)
    p.add_argument("--salary", type=float, default=120000)
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    result = scan_k401(age=args.age, tax_year=args.tax_year, salary=args.salary)
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"{TOOL_LABEL} · {result['tax_year']} · fee-drag {result['portfolio']['fee_drag']:.3%}")
        for s in result["signals"]:
            print(f"  [{s['status']}] {s['id']}. {s['name']}: {s['detail']}")
        for h in result["holdings"]:
            print(f"  {h['ticker'] or h['name']:8} {h['signal']}")
        print("ALL GREEN" if result["all_green"] else "ATTENTION NEEDED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
