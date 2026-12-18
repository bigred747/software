"""Phase C — sizing prefs unit tests."""

from __future__ import annotations

from pathlib import Path

import paper_trader.sizing as sizing


def test_default_cash_and_set_modes(tmp_path, monkeypatch):
    prefs = tmp_path / "sizing_prefs.json"
    monkeypatch.setattr(sizing, "PREFS_PATH", prefs)
    got = sizing.get_sizing()
    assert got["mode"] == "cash"
    assert got["live_locked"] is True
    updated = sizing.set_sizing("risk_1pct")
    assert updated["mode"] == "risk_1pct"
    assert prefs.is_file()
    buy = sizing.size_buy(10_000, 50.0, atr=1.0, symbol="SPY")
    assert buy["shares"] > 0
    assert buy["shares"] < 10_000 / 50.0
    sizing.set_sizing("cash")
