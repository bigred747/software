"""Phase C — sizing prefs unit tests. Cash all-in is banned."""

from __future__ import annotations

import paper_trader.sizing as sizing


def test_default_atr_vol_and_set_modes(tmp_path, monkeypatch):
    prefs = tmp_path / "sizing_prefs.json"
    monkeypatch.setattr(sizing, "PREFS_PATH", prefs)
    got = sizing.get_sizing()
    assert got["mode"] == "atr_vol"
    assert got["live_locked"] is True
    assert got.get("cash_all_in_banned") is True
    updated = sizing.set_sizing("risk_1pct")
    assert updated["mode"] == "risk_1pct"
    assert prefs.is_file()
    buy = sizing.size_buy(10_000, 50.0, atr=1.0, symbol="SPY")
    assert buy["shares"] > 0
    assert buy["shares"] < 10_000 / 50.0
    assert buy["cash_all_in"] is False
    assert buy["notional_pct"] <= 18.0 + 1e-9
    # Selecting cash coerces to atr_vol — all-in is impossible.
    cash = sizing.set_sizing("cash")
    assert cash["mode"] == "atr_vol"
    assert cash.get("cash_all_in_banned") is True


def test_shares_for_buy_caps_risk_and_notional(tmp_path, monkeypatch):
    prefs = tmp_path / "sizing_prefs.json"
    monkeypatch.setattr(sizing, "PREFS_PATH", prefs)
    sizing.set_sizing("atr_vol", stop_atr_mult=1.5)
    risk = sizing.shares_for_buy(10_000, 100.0, atr=2.0, mode="atr_vol")
    coerced = sizing.shares_for_buy(10_000, 100.0, atr=2.0, mode="cash")
    assert risk > 0
    assert abs(risk - coerced) < 1e-9  # cash mode coerces to atr_vol
    assert risk <= (10_000 * 0.18) / 100.0
    # Tiny ATR must still hit notional cap, never approach full cash.
    tiny = sizing.shares_for_buy(10_000, 100.0, atr=0.001, mode="atr_vol")
    assert tiny <= (10_000 * 0.18) / 100.0 + 1e-9
    assert tiny < 10_000 / 100.0


def test_max_risk_hard_capped_at_one_percent(tmp_path, monkeypatch):
    prefs = tmp_path / "sizing_prefs.json"
    monkeypatch.setattr(sizing, "PREFS_PATH", prefs)
    sizing.set_sizing("risk_2pct", stop_atr_mult=1.5)
    shares = sizing.shares_for_buy(10_000, 100.0, atr=2.0, mode="risk_2pct")
    # 1% of 10k / (ATR*1.5=3) = 33.333…, and notional cap 18 shares.
    assert shares <= (10_000 * 0.01) / 3.0 + 1e-6
    assert shares <= (10_000 * 0.18) / 100.0 + 1e-6
