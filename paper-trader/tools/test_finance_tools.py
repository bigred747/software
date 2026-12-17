#!/usr/bin/env python3
"""Smoke tests for Master 401k / Option Finder / scanners tools."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.BOT_TOOLS_REGISTRY import list_tools, run_tool
from tools.master_401k_planner import evaluate_master_401k
from tools.master_option_finder import find_optimal_option_strike, product_class
from tools.options_scanner import scan_options
from tools.k401_scanner import scan_k401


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
    bad = evaluate_master_401k(age=55, prior_year_fica=160_000, catchup_roth_share=0.0)
    s5 = next(s for s in bad["signals"] if s["id"] == 5)
    assert s5["status"] == "RED"
    print("master_401k OK")


def test_option_finder() -> None:
    assert product_class("SPY") == "INDEX_ETF"
    assert product_class("NVDA") == "MEGA_TECH"
    assert product_class("TQQQ") == "LEVERAGED"
    assert product_class("JNJ") == "DIVIDEND"
    out = find_optimal_option_strike(ticker="SPY", underlying_price=450, iv=0.2, dte=30)
    assert out["product_class"] == "INDEX_ETF"
    assert out["recommendation"]["strike"] > 0
    assert len(out["ladder"]) == 15
    assert all(r["signal"].startswith(("GREEN", "RED")) for r in out["ladder"])
    assert "one_sd" in out["expected_move"]
    risky = find_optimal_option_strike(earnings_days=5, dte=30)
    assert all(r["signal"].startswith("RED") for r in risky["ladder"])
    tech = find_optimal_option_strike(ticker="NVDA", underlying_price=130, iv=0.4, dte=35)
    assert tech["product_class"] == "MEGA_TECH"
    print("master_option_finder OK")


def test_scanners() -> None:
    opt = scan_options(watchlist=["SPY", "NVDA", "TQQQ"], dte=35)
    assert opt["tickers_scanned"] == 3
    assert opt["rows"]
    assert all(r["signal"].startswith(("GREEN", "RED")) for r in opt["rows"])
    k = scan_k401(age=50, tax_year=2026)
    assert len(k["signals"]) == 6
    assert k["holdings"]
    assert any(h["signal"].startswith(("GREEN", "RED")) for h in k["holdings"])
    print("options_scanner + k401_scanner OK")


def test_registry() -> None:
    tools = list_tools()
    ids = {t["id"] for t in tools}
    assert "master_401k" in ids
    assert "master_option_finder" in ids
    assert "options_scanner" in ids
    assert "k401_scanner" in ids
    payload = run_tool("master_401k", age=45, tax_year=2026)
    assert payload["tool"] == "master_401k"
    json.dumps(payload)
    json.dumps(run_tool("option-finder", ticker="QQQ", underlying_price=400))
    json.dumps(run_tool("options-scanner", watchlist=["SPY"]))
    json.dumps(run_tool("k401-scanner", age=49))
    print("registry OK")


if __name__ == "__main__":
    test_401k_signals()
    test_option_finder()
    test_scanners()
    test_registry()
    print("ALL FINANCE TOOL SMOKES PASSED")
