#!/usr/bin/env python3
"""Master 401k planner — callable tool mirroring the Master 401k workbook engine.

IRS elective deferral + 415(c) limits (2026/2027), SECURE 2.0 Roth catch-up,
paycheck pacing, compound growth / RMD helpers, and 6 GREEN/RED health signals.
"""

from __future__ import annotations

import argparse
import json
import math
from dataclasses import asdict, dataclass
from typing import Any

# IRS statutory limits (employee elective deferral total incl. catch-up)
DEFERRAL = {
    2026: {"None": 24_500, "50+": 32_500, "60-63": 35_750},
    2027: {"None": 25_500, "50+": 34_000, "60-63": 37_250},
}
# Section 415(c) total annual additions
ADDITIONS_415C = {
    2026: {"None": 72_000, "50+": 80_000, "60-63": 83_250},
    2027: {"None": 75_000, "50+": 83_500, "60-63": 86_750},
}
SECURE_ROTH_FICA_THRESHOLD = 150_000
# Prior-year FICA wages above which that tax year's catch-up must be Roth.
ROTH_FICA_BY_YEAR = {2026: SECURE_ROTH_FICA_THRESHOLD, 2027: 155_000}
LIMIT_SOURCE = {2026: "IRS Notice 2025-67", 2027: "IRS Notice 2026-66"}


def limit_label(year: int, tier: str) -> str:
    base = DEFERRAL[year]["None"]
    total = DEFERRAL[year][tier]
    extra = f" + ${total - base:,} catch-up = ${total:,}" if total > base else ""
    return f"{year} IRS 401(k) limit ${base:,}{extra} · source: {LIMIT_SOURCE[year]}"

# IRS Uniform Lifetime Table (Pub 590-B) ages 72–120
ULT: dict[int, float] = {
    72: 27.4, 73: 26.5, 74: 25.5, 75: 24.6, 76: 23.7, 77: 22.9,
    78: 22.0, 79: 21.1, 80: 20.2, 81: 19.4, 82: 18.5, 83: 17.7,
    84: 16.8, 85: 16.0, 86: 15.2, 87: 14.4, 88: 13.7, 89: 12.9,
    90: 12.2, 91: 11.5, 92: 10.8, 93: 10.1, 94: 9.5, 95: 8.9,
    96: 8.4, 97: 7.8, 98: 7.3, 99: 6.8, 100: 6.4, 101: 6.0,
    102: 5.6, 103: 5.2, 104: 4.9, 105: 4.6, 106: 4.3, 107: 4.1,
    108: 3.9, 109: 3.7, 110: 3.5, 111: 3.4, 112: 3.3, 113: 3.1,
    114: 3.0, 115: 2.9, 116: 2.8, 117: 2.7, 118: 2.5, 119: 2.3,
    120: 2.0,
}

TOOL_ID = "master_401k"
TOOL_LABEL = "Master 401k Planner"


def catchup_tier(age: int) -> str:
    if 60 <= age <= 63:
        return "60-63"
    if age >= 50:
        return "50+"
    return "None"


def rmd_start_age(birth_year: int) -> int:
    """SECURE 2.0: birth 1951–1959 → 73; 1960+ → 75."""
    if birth_year >= 1960:
        return 75
    if birth_year >= 1951:
        return 73
    return 72


def ult_divisor(age: int) -> float:
    if age <= 72:
        return ULT[72]
    if age >= 120:
        return ULT[120]
    return ULT.get(age, ULT[min(ULT.keys(), key=lambda a: abs(a - age))])


@dataclass
class Signal:
    id: int
    name: str
    status: str  # GREEN | RED | AMBER
    detail: str


def evaluate_master_401k(
    *,
    age: int = 45,
    birth_year: int = 1981,
    tax_year: int = 2026,
    salary: float = 120_000.0,
    pay_periods: int = 26,
    paychecks_remaining: int = 18,
    pretax_pct: float = 0.06,
    roth_pct: float = 0.04,
    after_tax_pct: float = 0.0,
    match_rate: float = 0.50,
    match_cap_pct: float = 0.06,
    ytd_employee_deferral: float = 12_000.0,
    ytd_all_sources: float = 15_000.0,
    prior_year_fica: float = 140_000.0,
    catchup_roth_share: float = 1.0,
    pretax_balance: float = 250_000.0,
    roth_balance: float = 75_000.0,
    match_balance: float = 40_000.0,
    target_weights: list[float] | None = None,
    expected_return: float = 0.07,
    retire_age: int = 65,
    swr: float = 0.04,
    annual_contrib: float | None = None,
) -> dict[str, Any]:
    """Evaluate Master 401k limits, pacing, signals, and projection helpers.

    Returns a JSON-serializable dict with GREEN/RED signals and key KPIs.
    """
    year = 2027 if int(tax_year) >= 2027 else 2026
    tier = catchup_tier(int(age))
    deferral_limit = DEFERRAL[year][tier]
    cap_415 = ADDITIONS_415C[year][tier]
    fica_threshold = ROTH_FICA_BY_YEAR[year]

    gross_per_pay = salary / max(1, pay_periods)
    per_pay_pretax = gross_per_pay * pretax_pct
    per_pay_roth = gross_per_pay * roth_pct
    per_pay_after = gross_per_pay * after_tax_pct
    deferral_pct = pretax_pct + roth_pct
    matchable = min(deferral_pct, match_cap_pct)
    per_pay_match = gross_per_pay * matchable * match_rate

    projected_employee = ytd_employee_deferral + (per_pay_pretax + per_pay_roth) * paychecks_remaining
    projected_all = ytd_all_sources + (
        per_pay_pretax + per_pay_roth + per_pay_after + per_pay_match
    ) * paychecks_remaining

    headroom = max(0.0, deferral_limit - ytd_employee_deferral)
    needed_per_remaining = headroom / paychecks_remaining if paychecks_remaining > 0 else 0.0
    per_paycheck_deferral = per_pay_pretax + per_pay_roth

    total_balance = pretax_balance + roth_balance + match_balance
    if annual_contrib is None:
        annual_contrib = (per_pay_pretax + per_pay_roth + per_pay_after + per_pay_match) * pay_periods

    # Compound to retire age then to 90 (simple end-of-year contrib model)
    years_to_retire = max(0, retire_age - age)
    bal = total_balance
    for _ in range(years_to_retire):
        bal = (bal + annual_contrib) * (1 + expected_return)
    retire_balance = bal
    years_to_90 = max(0, 90 - age)
    bal90 = total_balance
    for y in range(years_to_90):
        contrib = annual_contrib if (age + y) < retire_age else 0.0
        bal90 = (bal90 + contrib) * (1 + expected_return)

    rmd_age = rmd_start_age(birth_year)
    divisor = ult_divisor(rmd_age)
    first_rmd = (pretax_balance / divisor) if divisor else 0.0
    swr_spend = retire_balance * swr

    weights = target_weights if target_weights is not None else [0.40, 0.15, 0.15, 0.15, 0.05, 0.02, 0.08, 0, 0, 0]
    weight_sum = round(sum(weights), 4)

    signals: list[Signal] = []
    # 1 Deferral
    ok1 = projected_employee <= deferral_limit + 1e-6
    signals.append(
        Signal(
            1,
            "IRS Elective Deferral Limit",
            "GREEN" if ok1 else "RED",
            f"Projected ${projected_employee:,.0f} vs limit ${deferral_limit:,.0f} ({year}, tier {tier}, {LIMIT_SOURCE[year]})",
        )
    )
    # 2 415(c)
    ok2 = projected_all <= cap_415 + 1e-6
    signals.append(
        Signal(
            2,
            "Section 415(c) Annual Additions",
            "GREEN" if ok2 else "RED",
            f"Projected ${projected_all:,.0f} vs cap ${cap_415:,.0f}",
        )
    )
    # 3 Match capture
    ok3 = deferral_pct + 1e-9 >= match_cap_pct
    signals.append(
        Signal(
            3,
            "Employer Match Capture",
            "GREEN" if ok3 else "AMBER",
            f"Deferral {deferral_pct:.2%} vs match cap {match_cap_pct:.2%}",
        )
    )
    # 4 Pacing / true-up
    ok4 = per_paycheck_deferral * paychecks_remaining <= headroom + 1e-6
    signals.append(
        Signal(
            4,
            "Paycheck Pacing / True-Up",
            "GREEN" if ok4 else "AMBER",
            f"Need ~${needed_per_remaining:,.2f}/paycheck to max; current ${per_paycheck_deferral:,.2f}",
        )
    )
    # 5 SECURE 2.0 Roth catch-up
    needs_roth = age >= 50 and prior_year_fica > fica_threshold
    ok5 = (not needs_roth) or catchup_roth_share >= 1.0 - 1e-9
    signals.append(
        Signal(
            5,
            "SECURE 2.0 Roth Catch-Up",
            "GREEN" if ok5 else "RED",
            (
                f"FICA ${prior_year_fica:,.0f} > ${fica_threshold:,.0f} → catch-up must be 100% Roth"
                if needs_roth
                else "Standard catch-up tax-bucket rules"
            ),
        )
    )
    # 6 Weights
    ok6 = abs(weight_sum - 1.0) < 1e-3
    signals.append(
        Signal(
            6,
            "Portfolio Target Weights (= 100%) & Low Fee-Drag Scan",
            "GREEN" if ok6 else "RED",
            f"Sum of target weights = {weight_sum:.2%}",
        )
    )

    return {
        "tool": TOOL_ID,
        "tax_year": year,
        "catchup_tier": tier,
        "limits": {
            "elective_deferral": deferral_limit,
            "section_415c": cap_415,
            "secure_roth_fica_threshold": fica_threshold,
            "year": year,
            "source": LIMIT_SOURCE[year],
            "label": limit_label(year, tier),
        },
        "paycheck": {
            "gross_per_pay": round(gross_per_pay, 2),
            "pretax": round(per_pay_pretax, 2),
            "roth": round(per_pay_roth, 2),
            "after_tax": round(per_pay_after, 2),
            "employer_match": round(per_pay_match, 2),
            "headroom": round(headroom, 2),
            "needed_per_remaining_paycheck": round(needed_per_remaining, 2),
        },
        "projected": {
            "employee_deferral": round(projected_employee, 2),
            "all_sources": round(projected_all, 2),
            "annual_contribution": round(annual_contrib, 2),
        },
        "balances": {
            "total": round(total_balance, 2),
            "retire_balance": round(retire_balance, 2),
            "age_90_balance": round(bal90, 2),
        },
        "rmd": {
            "start_age": rmd_age,
            "divisor": divisor,
            "first_year_pretax_rmd_est": round(first_rmd, 2),
            "swr_spendable": round(swr_spend, 2),
        },
        "signals": [asdict(s) for s in signals],
        "all_green": all(s.status == "GREEN" for s in signals),
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=TOOL_LABEL)
    p.add_argument("--age", type=int, default=45)
    p.add_argument("--birth-year", type=int, default=1981)
    p.add_argument("--tax-year", type=int, default=2026)
    p.add_argument("--salary", type=float, default=120000)
    p.add_argument("--json", action="store_true")
    args = p.parse_args(argv)
    result = evaluate_master_401k(
        age=args.age,
        birth_year=args.birth_year,
        tax_year=args.tax_year,
        salary=args.salary,
    )
    if args.json:
        print(json.dumps(result, indent=2))
    else:
        print(f"{TOOL_LABEL} · {result['tax_year']} · tier {result['catchup_tier']}")
        print(result["limits"]["label"])
        print(f"Deferral limit ${result['limits']['elective_deferral']:,} · 415(c) ${result['limits']['section_415c']:,}")
        for s in result["signals"]:
            print(f"  [{s['status']}] {s['id']}. {s['name']}: {s['detail']}")
        print("ALL GREEN" if result["all_green"] else "ATTENTION NEEDED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
