"""Phase D — precision gate unit tests."""

from __future__ import annotations

from paper_trader.precision import (
    PRECISION_FLOOR,
    anti_extension_ok,
    log_outcome,
    process_memory_summary,
    score_setup,
    session_event_guard,
)
import paper_trader.precision as precision


def _full_context(**extra):
    base = {
        "edge_fire": True,
        "best_ready": True,
        "fire5": True,
        "tide_clear": True,
        "lane_open": True,
        "confirm_lock": True,
        "internals_supportive": True,
        "big4_bull": True,
        "sizing_ok": True,
        "spread_ok": True,
        "session_ok": True,
        "margin_ok": True,
        "not_extended": True,
        "learn_win_rate": 0.7,
        "shadow_expectancy": 0.05,
        "schwab_connected": True,
        "shadow_healthy": True,
        "refresh_ok": True,
        "safe_ok": True,
        "breaker_clear": True,
        "hour_denver": 10.0,
        "weekday": 2,
    }
    base.update(extra)
    return base


def test_floor_pass_and_reject():
    assert PRECISION_FLOOR == 95
    good = score_setup(_full_context())
    assert good["score"] >= 95
    assert good["reject"] is False
    assert good["live_locked"] is True
    weak = score_setup(
        {
            "edge_fire": False,
            "confirm_lock": False,
            "learn_win_rate": 0.1,
            "schwab_connected": False,
            "shadow_healthy": False,
            "refresh_ok": False,
            "safe_ok": False,
            "breaker_clear": False,
            "sizing_ok": False,
            "spread_ok": False,
            "session_ok": False,
            "margin_ok": False,
            "not_extended": False,
        }
    )
    assert weak["score"] < 95
    assert weak["reject"] is True


def test_anti_extension_and_auction_guard():
    assert anti_extension_ok(100, vwap=100, atr=1)["ok"] is True
    assert anti_extension_ok(110, vwap=100, atr=1)["ok"] is False
    assert session_event_guard(7.5, 1)["ok"] is False  # ~07:30 auction
    assert session_event_guard(10.0, 1)["ok"] is True


def test_log_and_summary(tmp_path, monkeypatch):
    log = tmp_path / "precision_log.jsonl"
    monkeypatch.setattr(precision, "LOG_PATH", log)
    row = score_setup(_full_context())
    log_outcome({**row, "paper_pnl": 12.0, "shadow_pnl": 10.0})
    summary = process_memory_summary()
    assert summary["n"] == 1
    assert summary["live_locked"] is True
