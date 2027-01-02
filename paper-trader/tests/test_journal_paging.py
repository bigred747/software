import json
import sys
import time
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from paper_trader import ai_telemetry as T, ext_journal as J, quotes
from paper_trader.journal import Journal, clean_fill
from paper_trader.model import Bar, Params


@pytest.fixture
def desk(tmp_path):
    from paper_trader.server import Desk

    bars = [Bar((date(2026, 1, 1) + timedelta(days=i)).isoformat(), 100.0, 101.0, 99.0, 100.0, 1e6) for i in range(60)]
    with patch.object(quotes, "load_bars", lambda s, refresh=False: bars):
        d = Desk(tmp_path / "paper_state.json")
        d.journal = Journal("SPY", Params(), 60)
        d.strict_exec = True
        yield d


def get(desk, **q):
    return J.handle(desk, "GET", "/api/journal", {"fresh": "1", **q}, {})


def fill(i, side="buy", pnl=0.0, **kw):
    return {"at": 1_800_000_000 + i, "symbol": "SPY", "side": side, "qty": 1, "price": 100, "pnl": pnl, "reason": "ticket", **kw}


def test_paging_filter_search(desk):
    desk.journal.fills = [fill(i) for i in range(230)]
    desk.ledger.refuse("QQQ", "buy", "Kill switch is on.")
    first = get(desk)
    assert len(first["rows"]) == 50 and first["total"] == 231
    assert len(get(desk, limit="999")["rows"]) == 200
    assert get(desk, filter="fills", offset="200")["rows"][-1]["at"] == 1_800_000_000
    assert get(desk, filter="refused")["total"] == 1
    assert get(desk, q="kill")["rows"][0]["kind"] == "refused"
    for bad in ({"limit": "x"}, {"offset": "-1"}, {"filter": "nope"}):
        with pytest.raises(ValueError):
            get(desk, **bad)


def test_summary():
    s = J.summarize([fill(1, risk=50), fill(2, "sell", 100), fill(3, risk=50), fill(4, "sell", -50)], [])
    assert (s["win_rate"], s["net_pnl"], s["profit_factor"], s["avg_r"]) == (50, 50, 2, 0.5)
    assert J.summarize([], [])["win_rate"] is None


def test_risk_recorded_and_reads_skip_desk_lock(desk):
    desk.place({"side": "buy", "kind": "market"})
    assert clean_fill(desk.journal.fills[0])["risk"] > 0
    with desk.lock:
        assert get(desk)["total"] == 1


def test_refusals_logged_once_per_day(desk):
    desk.halt()
    assert desk.is_kill_switch_active()
    for _ in range(4):
        desk.options_auto({"buy": True, "symbols": ["SPY"]})
        desk._record_option_fire(source="auto", symbol="AMD", status="refused", detail="Kill switch is on.")
    log = T.AuditLog(desk.state_path.parent / "desk_state" / "logs" / "ai_decision_audit.jsonl")
    T._REFUSED.clear()
    desk._record_option_fire(source="auto", symbol="AMD", status="refused", detail="Kill switch is on.")
    rows = [json.loads(x) for x in log.path.read_text().splitlines()]
    assert len([r for r in rows if r["event"] == "order_refused"]) == 2 and log.verify()


def test_prune_backs_up_and_runs_once(desk):
    now = int(time.time())
    spam = {"at": now, "symbol": "AMD", "label": "AMD", "status": "refused", "reason": "option auto · refused · Kill switch is on."}
    good = {"at": now, "symbol": "AMD", "price": 2.0, "side": "buy"}
    desk.options_path.write_text(json.dumps({"fires": [spam] * 40, "fills": [good, dict(spam, price=None)]}))
    out = J.prune_refusals(desk)
    assert out["removed"] == 40
    book = json.loads(desk.options_path.read_text())
    assert book["fills"] == [good] and book["fires"][0]["count"] == 40
    assert len(json.loads(desk.options_path.with_name("options_book.json.bak").read_text())["fires"]) == 40
    assert J.prune_refusals(desk)["skipped"]


def test_clear_log_sticks(desk):
    from paper_trader import ext_exec, options_book

    old = {"at": 1797904000, "symbol": "AMD", "label": "AMD 2027-01-15 500 CALL", "side": "buy",
           "status": "refused", "count": 6, "reason": "option auto buy · rank 1 fired · refused · Kill switch is on."}
    good = {"at": 1797904000, "symbol": "AMD", "price": 2.0, "side": "buy"}
    desk.options_path.write_text(json.dumps({"cash": 500, "fires": [old], "fills": [good]}))
    desk.ledger.refuse("SPY", "buy", "nope")
    stale = desk._load_options()
    assert J.handle(desk, "GET", "/api/journal", {"filter": "refused"}, {})["total"] == 2
    out = ext_exec.handle(desk, "POST", "/api/exec/rejections/clear", {}, {})
    assert out["cleared"] == 2 and out["rejections"] == []
    assert J.handle(desk, "GET", "/api/journal", {"filter": "refused"}, {})["total"] == 0
    options_book.save_book(desk.options_path, stale)
    assert ext_exec.status(desk)["rejections"] == []
    desk._save_options(stale)
    saved = json.loads(desk.options_path.read_text())
    assert saved["fires"] == [] and saved["fills"] == [good] and saved["cash"] == 500
    for _ in range(2):
        desk._record_option_fire(source="auto buy", symbol="AMD", status="refused", detail="Kill switch is on.")
        assert len(desk.refusal_rows()) == 1
        desk.clear_refusals()


def test_clear_log_keeps_unreadable_book_and_survives_locked_file(desk):
    from paper_trader import execution_guard as G

    desk.options_path.write_text("{broken")
    with pytest.raises(ValueError):
        desk.clear_refusals()
    assert desk.options_path.read_text() == "{broken"
    desk.options_path.unlink()
    desk.ledger.refuse("SPY", "buy", "nope")
    with patch.object(Path, "replace", side_effect=PermissionError), patch.object(G.time, "sleep"):
        assert desk.clear_refusals() == 1
    assert desk.refusal_rows() == []
