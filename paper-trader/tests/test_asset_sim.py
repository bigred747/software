"""Phase C — multi-asset paper sim unit tests (no network)."""

from __future__ import annotations

from datetime import datetime

from paper_trader.asset_sim import (
    classify_symbol,
    future_spec,
    margin_check,
    option_paper_premium,
    session_ok,
    simulate_fill,
)
from paper_trader.zones import zone


DENVER = zone("America/Denver")


def test_classify_equity_etf_future_option():
    assert classify_symbol("AAPL").kind == "equity"
    assert classify_symbol("SPY").kind == "etf"
    assert classify_symbol("/MES").kind == "future"
    assert classify_symbol("AAPL240119C00150000").kind == "option"


def test_future_spec_and_margin():
    spec = future_spec("/ES")
    assert spec and spec["tick_size"] == 0.25
    assert spec["live_locked"] is True
    m = margin_check("/MES", 1, 500)
    assert m["ok"] is False
    m2 = margin_check("/MES", 1, 5000)
    assert m2["ok"] is True


def test_session_rth_and_globex():
    friday_rth = datetime(2026, 3, 13, 10, 0, tzinfo=DENVER)
    assert session_ok("SPY", friday_rth)["ok"] is True
    friday_night = datetime(2026, 3, 13, 18, 0, tzinfo=DENVER)
    assert session_ok("SPY", friday_night)["ok"] is False
    assert session_ok("/NQ", friday_rth)["ok"] is True


def test_simulate_cash_vs_risk():
    cash = simulate_fill("SPY", "buy", 0, 100.0, sizing="cash", equity=10_000)
    risk = simulate_fill("SPY", "buy", 0, 100.0, sizing="risk_1pct", equity=10_000, atr=2.0)
    assert cash["ok"] and cash["qty"] > risk["qty"]
    assert cash["live_locked"] is True
    assert risk["live_locked"] is True


def test_option_premium_stub():
    prem = option_paper_premium(100, 95, "C", days=7)
    assert prem > 5.0
