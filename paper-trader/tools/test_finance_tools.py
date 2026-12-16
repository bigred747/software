#!/usr/bin/env python3
"""Smoke tests for Master 401k Planner + Master Option Finder tools."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.BOT_TOOLS_REGISTRY import list_tools, run_tool
from tools.master_401k_planner import evaluate_master_401k
from tools.master_option_finder import find_optimal_option_strike


def test_401k_signals() -> None:
    out = evaluate_master_401k(age=49, tax_year=2026)
    assert out["limits"]["elective_deferral"] == 24500
    out50 = evaluate_master_401k(age=50, tax_year=2026)
    assert out50["limits"]["elective_deferral"] == 32500
    out61 = evaluate_master_401k(age=61, tax_year=2026)
    assert out61["limits"]["elective_deferral"] == 35750
    out27 = evaluate_master_401k(age=61, tax_year=2027)
    assert out27["limits"]["elective_deferral"] == 37250
    assert out27["limits"]["section_415c"] == 86750
    assert len(out["signals"]) == 6
    assert all(s["status"] in {"GREEN", "RED", "AMBER"} for s in out["signals"])
    # Roth catch-up RED when age>=50, FICA>150k, catch-up not 100% Roth
    bad = evaluate_master_401k(age=55, prior_year_fica=160_000, catchup_roth_share=0.0)
    s5 = next(s for s in bad["signals"] if s["id"] == 5)
    assert s5["status"] == "RED"
    print("master_401k_planner OK")


def test_option_finder() -> None:
    out = find_optimal_option_strike(ticker="SPY", underlying_price=450, iv=0.2, dte=30)
    assert out["recommendation"]["strike"] > 0
    assert len(out["ladder"]) == 15
    assert all(r["signal"].startswith(("GREEN", "RED")) for r in out["ladder"])
    assert "one_sd" in out["expected_move"]
    # Earnings inside DTE forces RED
    risky = find_optimal_option_strike(earnings_days=5, dte=30)
    assert all(r["signal"].startswith("RED") for r in risky["ladder"])
    print("master_option_finder OK")


def test_registry() -> None:
    tools = list_tools()
    ids = {t["id"] for t in tools}
    assert "master_401k_planner" in ids
    assert "master_option_finder" in ids
    payload = run_tool("master_401k_planner", age=45, tax_year=2026)
    assert payload["tool"] == "master_401k_planner"
    # JSON serializable
    json.dumps(payload)
    json.dumps(run_tool("option-finder", ticker="QQQ", underlying_price=400))
    print("registry OK")


if __name__ == "__main__":
    test_401k_signals()
    test_option_finder()
    test_registry()
    print("ALL FINANCE TOOL SMOKES PASSED")
