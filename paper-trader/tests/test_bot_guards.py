import math
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from paper_trader import bot_guards as G, ext_ai, ext_guards as X, quotes, risk_manager
from paper_trader.journal import Journal
from paper_trader.learn import desk_day
from paper_trader.model import Bar, Params
from paper_trader.options_book import OPTION_PRODUCTS


def mt(*a):
    return datetime(*a, tzinfo=G.DENVER_TZ)


def bars(symbol="SPY", refresh=False):
    drift = 0.05 + (sum(map(ord, symbol)) % 7) / 50
    out = []
    for i in range(120):
        c = 100 + drift * i + 3 * math.sin(i / 5)
        out.append(Bar((date(2026, 1, 1) + timedelta(days=i)).isoformat(), c, c + 1, c - 1, c, 1e6))
    return out


@pytest.fixture
def desk(tmp_path):
    from paper_trader.server import Desk

    with patch.object(quotes, "load_bars", bars):
        d = Desk(tmp_path / "paper_state.json")
        d.journal = Journal("SPY", Params(), 60)
        d.strict_exec = True
        yield d


def clock(moment):
    real = G.now_denver
    return patch.object(G, "now_denver", lambda now=None: real(now or moment))


def refused(desk):
    return [r for r in desk._load_options().get("fires") or [] if r["status"] == "refused"]


ORDER = {"symbol": "SPY", "expiration": "2099-01-16", "strike": 100, "right": "CALL", "side": "buy",
         "contracts": 1, "kind": "market", "source": "auto buy · rank 1"}


@pytest.mark.parametrize("when,expect", [
    ((2026, 12, 16, 7, 29), False), ((2026, 12, 16, 7, 30), True), ((2026, 12, 16, 13, 59), True),
    ((2026, 12, 16, 14, 0), False), ((2026, 12, 16, 14, 10), False), ((2026, 12, 16, 17, 47), False),
    ((2026, 7, 15, 7, 30), True), ((2026, 7, 15, 14, 0), False),
    ((2026, 12, 19, 10, 0), False), ((2027, 1, 1, 10, 0), False), ((2026, 11, 27, 11, 30), False),
])
def test_denver_hours(when, expect):
    assert G.is_us_options_market_open(mt(*when)) is expect


def test_after_hours_never_scans_or_submits(desk):
    with clock(mt(2026, 12, 16, 17, 47)), \
            patch("paper_trader.schwab_client.option_chain", side_effect=AssertionError("scanned")):
        for _ in range(7):
            out = desk.options_auto({"buy": True, "symbols": ["SPY", "AMD"]})
            assert out["halted"] and out["detail"] == G.CLOSED_NOTE
        with pytest.raises(ValueError, match="options hours"):
            desk.options_order(ORDER)
        with pytest.raises(ValueError, match="options hours"):
            desk.options_order({"symbol": "AMD", "structure": "PUT_CREDIT_SPREAD", "side": "sell",
                                "source": "auto buy · rank 1"})
    assert [r["symbol"] for r in refused(desk)] == ["SPY", "AMD"]
    assert not desk._load_options()["working"]


def test_close_during_scan_blocks_submission(desk):
    answers = iter(["", ""])
    pick = {"ok": True, "structure": "CALL", "expiration": "2099-01-16", "strike": 100, "rank": 1}
    real = desk.option_block
    with clock(mt(2026, 12, 16, 14, 1)), \
            patch.object(desk, "option_block", lambda s="": next(answers, real(s))), \
            patch("paper_trader.schwab_auth.connection_status", lambda: {"connected": True}), \
            patch("paper_trader.schwab_client.option_chain", lambda s: {"ok": True, "spot": 100, "contracts": []}), \
            patch("paper_trader.options_engine.rank_structures", lambda c, spot: [pick]):
        out = desk.options_auto({"buy": True, "symbols": ["SPY"]})
    assert G.CLOSED_NOTE in out["detail"] and len(refused(desk)) == 1


def test_refusals_once_per_ticker_per_day(desk):
    risk_manager.set_kill(True, "x", path=desk.kill_path, day=desk_day())
    with clock(mt(2026, 12, 16, 10, 0)):
        for strike in (100, 105, 110):
            with pytest.raises(ValueError, match="Kill switch"):
                desk.options_order(dict(ORDER, strike=strike))
        desk.set_master_kill(True)
        with pytest.raises(ValueError, match="Master"):
            desk.options_order(ORDER)
    assert len(refused(desk)) == 1 and "count" not in refused(desk)[0]
    with clock(mt(2026, 12, 17, 0, 1)):
        with pytest.raises(ValueError):
            desk.options_order(ORDER)
    state = G.load_state(desk.guard_dir)
    assert state["refusal_cache_date"] == "2026-12-17" and state["logged_refusals"] == {"SPY": "MASTER_KILL"}


def test_master_kill_persists_until_turned_off(desk):
    from paper_trader.server import Desk

    desk.place({"side": "buy", "kind": "limit", "limit": 50, "tif": "GTC"})
    book = desk._load_options()
    book["working"] = [{"id": 1, "symbol": "SPY", "side": "buy"}, {"id": 2, "symbol": "SPY", "side": "sell"}]
    desk._save_options(book)
    out = X.handle(desk, "POST", "/api/guards/master-kill", {}, {"enabled": True})
    assert out["master_kill_switch"] and out["canceled"] == 2
    assert [r["id"] for r in desk._load_options()["working"]] == [2]

    again = Desk(desk.state_path)
    with clock(mt(2027, 6, 1, 10, 0)):
        assert again.kill_reason() == G.MASTER_NOTE and again.option_block("manual") == G.MASTER_NOTE
    assert ext_ai.service(desk).halted()
    with pytest.raises(ValueError, match="Master"):
        desk.place({"side": "buy", "kind": "market"})
    with pytest.raises(ValueError, match="Master"):
        desk.options_order(dict(ORDER, source="manual"))
    with pytest.raises(ValueError, match="Confirm"):
        X.handle(desk, "POST", "/api/guards/master-kill", {}, {"enabled": False})
    X.handle(desk, "POST", "/api/guards/master-kill", {}, {"enabled": False, "confirmed": True})
    assert desk.kill_reason() == "" and not ext_ai.service(desk).halted()


def test_master_kill_allows_sells(desk):
    desk.place({"side": "buy", "kind": "market"})
    desk.set_master_kill(True)
    assert desk.place({"side": "sell", "kind": "market"})["shares"] == 0


def test_unreadable_state_fails_closed(desk):
    path = G.state_path(desk.guard_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{oops")
    assert desk.master_kill_on() and not G.is_auto_entry("manual")
    desk.set_master_kill(False)
    assert not desk.master_kill_on()


def test_monthly_update_and_cooldown(desk):
    queued = []
    with patch.object(ext_ai.Service, "retrain", lambda self, s: queued.append(s) or True):
        with clock(mt(2026, 12, 1, 9, 0)):
            assert X.trigger_monthly_update(desk, background=False)["status"] == "updated"
            assert X.trigger_monthly_update(desk, background=False)["status"] == "skipped"
        state = G.load_state(desk.guard_dir)
        assert state["last_monthly_update"] == "2026-12-01" and queued[0] == "SPY"
        report = state["monthly_report"]
        assert report["refit"] == len(OPTION_PRODUCTS) and sorted(desk.option_watchlist()) == sorted(OPTION_PRODUCTS)
        assert desk.option_watchlist() == report["option_watchlist"]
        with clock(mt(2026, 12, 28, 9, 0)):
            assert X.trigger_monthly_update(desk, background=False)["status"] == "skipped"
            assert X.trigger_monthly_update(desk, force=True, background=False)["status"] == "updated"
        with clock(mt(2027, 1, 25, 9, 0)):
            assert X.trigger_monthly_update(desk, background=False)["status"] == "updated"


def test_failed_monthly_update_is_not_recorded(desk):
    def down(s, refresh=False):
        raise ValueError("down")
    with patch.object(quotes, "load_bars", down):
        assert X.trigger_monthly_update(desk, background=False)["status"] == "failed"
    assert G.load_state(desk.guard_dir)["last_monthly_update"] is None
