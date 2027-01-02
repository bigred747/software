import json
import sys
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from paper_trader import execution_guard as guard, market_calendar as cal, quotes, reconciler, risk_manager
from paper_trader.journal import Journal, journal_from_dict, journal_to_dict
from paper_trader.model import Bar, Params
from paper_trader.schwab_adapter import PaperBrokerAdapter, SchwabLiveBrokerAdapter, option_payload, parse_order
from paper_trader.zones import zone


def at(tz, *args):
    return datetime(*args, tzinfo=zone(tz))


OPEN = at("America/New_York", 2026, 12, 16, 11, 0)


@pytest.mark.parametrize("market,tz,hm,expect", [
    ("US_EQUITY", "America/New_York", (9, 29), False), ("US_EQUITY", "America/New_York", (9, 30), True),
    ("US_OPTION", "America/New_York", (16, 5), False), ("US_ETF_OPTION", "America/New_York", (16, 5), True),
    ("UK_LSE", "Europe/London", (8, 0), True), ("UK_LSE", "Europe/London", (16, 30), False),
    ("EU_XETRA", "Europe/Berlin", (17, 29), True), ("JP_TSE", "Asia/Tokyo", (12, 0), False),
    ("JP_TSE", "Asia/Tokyo", (15, 0), True), ("HK_HKEX", "Asia/Hong_Kong", (12, 30), False),
    ("CN_SSE", "Asia/Shanghai", (13, 0), True), ("SG_SGX", "Asia/Singapore", (16, 59), True),
    ("AU_ASX", "Australia/Sydney", (9, 59), False), ("US_FUTURE", "America/Chicago", (16, 30), False),
    ("US_FUTURE", "America/Chicago", (17, 0), True), ("FOREX", "America/New_York", (17, 0), False),
    ("FOREX", "America/New_York", (18, 0), True), ("NOPE", "UTC", (12, 0), False),
])
def test_sessions(market, tz, hm, expect):
    assert cal.check_session(market, at(tz, 2026, 12, 16, *hm))["open"] is expect


def test_weekends_and_crypto():
    sat = at("UTC", 2026, 12, 19, 12)
    assert cal.check_session("CRYPTO", sat)["open"]
    for m in ("US_EQUITY", "US_FUTURE", "FOREX", "UK_LSE"):
        assert not cal.check_session(m, sat)["open"]
    assert cal.check_session("US_FUTURE", at("America/Chicago", 2026, 12, 20, 17, 1))["open"]


def test_dst_gap_between_us_and_uk():
    # US is on summer time on 2026-03-16 while London is not.
    assert cal.check_session("UK_LSE", at("UTC", 2026, 3, 16, 9))["hours_denver"].startswith("2:00 AM")
    assert cal.check_session("UK_LSE", at("UTC", 2026, 4, 15, 9))["hours_denver"].startswith("1:00 AM")
    assert cal.check_session("US_EQUITY", at("UTC", 2026, 3, 16, 15))["hours_denver"].startswith("7:30 AM")
    assert cal.check_session("JP_TSE", at("UTC", 2026, 12, 16, 1))["hours_denver"].startswith("5:00 PM")


def test_holidays_and_early_close():
    assert set(cal.us_holidays(2026)) == {date(2026, *d) for d in
        [(1, 1), (1, 19), (2, 16), (4, 3), (5, 25), (6, 19), (7, 3), (9, 7), (11, 26), (12, 25)]}
    assert cal.us_holiday(date(2027, 3, 26)) == "Good Friday"
    assert not cal.check_session("US_EQUITY", at("America/New_York", 2027, 1, 1, 11))["open"]
    assert cal.check_session("US_EQUITY", at("America/New_York", 2026, 11, 27, 12, 59))["open"]
    assert not cal.check_session("US_EQUITY", at("America/New_York", 2026, 11, 27, 13, 0))["open"]
    assert cal.check_session("US_ETF_OPTION", at("America/New_York", 2026, 12, 24, 13, 10))["open"]
    assert not cal.check_session("US_EQUITY", at("America/New_York", 2026, 12, 16, 9, 32), 5, 5)["open"]
    assert cal.next_session_day("SPY", at("America/New_York", 2026, 12, 24, 18)) == "2026-12-28"


def test_units_and_occ():
    assert guard.whole_units(8.79) == 8 and guard.whole_units(0.9) == 0 and guard.whole_units("x") == 0
    occ = guard.occ_symbol("AMD", "2027-01-15", "CALL", 500)
    assert occ == "AMD   270115C00500000" and len(occ) == 21
    assert guard.parse_occ(occ)["strike"] == 500
    assert option_payload(occ, "buy", 1, 2.5)["orderType"] == "LIMIT"


def test_idempotency(tmp_path):
    led = guard.Ledger(tmp_path)
    key = guard.idem_key("PAPER", "spy", "buy", "auto", "2026-12-16")
    assert key == "2026-12-16|PAPER|SPY|BUY|AUTO"
    assert led.claim(key) == ""
    assert guard.Ledger(tmp_path).claim(key) == "SUBMITTED"
    led.mark(key, "REJECTED")
    assert led.claim(key) == ""


def q(**kw):
    return {"bid": 99.95, "ask": 100.0, "last": 100.0, "quote_time": OPEN.timestamp() - 1, **kw}


def opt(**kw):
    return {"symbol": "SPY   270115C00500000", "underlying": "SPY", "asset": "option", "side": "buy",
            "kind": "limit", "qty": 1, "limit": 2.0, "expiration": "2027-01-15", **kw}


def test_order_checks():
    oq = q(bid=1.95, ask=2.0)
    eq = {"symbol": "SPY", "side": "buy", "kind": "limit", "qty": 10, "limit": 100}
    assert guard.check_order(eq, q(), now=OPEN) == ""
    assert "Stale" in guard.check_order(eq, q(quote_time=OPEN.timestamp() - 6), now=OPEN)
    assert "missing" in guard.check_order(eq, q(quote_time=None), now=OPEN)
    assert "MAX_SINGLE" in guard.check_order({**eq, "qty": 30}, q(), now=OPEN)
    assert "MAX_OPEN" in guard.check_order(eq, q(), {"open_positions": 5}, now=OPEN)
    assert guard.check_order(opt(), oq, now=OPEN) == ""
    assert "LIMIT" in guard.check_order(opt(kind="market"), oq, now=OPEN)
    assert "spread" in guard.check_order(opt(), q(bid=1.5, ask=2.0), now=OPEN)
    assert "0-DTE" in guard.check_order(opt(expiration="2026-12-16"), oq, now=OPEN)
    assert guard.expiry_close_due("AAPL", "2026-12-16", at("America/New_York", 2026, 12, 16, 15, 31))
    assert not guard.expiry_close_due("AAPL", "2026-12-16", OPEN)


def test_paper_adapter():
    b = PaperBrokerAdapter()
    o = {"symbol": "SPY", "side": "buy", "kind": "market", "qty": 1}
    assert b.submit(o, q(), OPEN)["fill_price"] == 100.0
    with pytest.raises(ValueError):
        b.submit(o, q(ask=0), OPEN)
    with pytest.raises(ValueError):
        b.submit(o, q(), at("UTC", 2026, 12, 19, 12))


class FakeSchwab:
    def __init__(self, fail=False):
        self.sent, self.fail, self.equity = [], fail, 10000

    def __call__(self, method, url, token, body):
        if self.fail:
            return 400, "nope", ""
        if url.endswith("accountNumbers"):
            return 200, json.dumps([{"hashValue": "H"}]), ""
        if "/quotes" in url:
            return 200, json.dumps({"SPY": {"quote": {"bidPrice": 99.9, "askPrice": 100, "lastPrice": 100,
                                                      "quoteTime": OPEN.timestamp() * 1000}}}), ""
        if method == "POST":
            self.sent.append(json.loads(body))
            return 201, "", url + "/77"
        if url.endswith("/orders/77"):
            return 200, json.dumps({"status": "FILLED", "orderActivityCollection": [
                {"executionType": "FILL", "executionLegs": [{"quantity": 5, "price": 99.98}]}]}), ""
        return 200, json.dumps({"securitiesAccount": {"currentBalances": {"liquidationValue": self.equity},
            "positions": [{"instrument": {"symbol": "AAPL", "assetType": "EQUITY"}, "longQuantity": 3}]}}), ""


def test_live_flow(tmp_path, monkeypatch):
    led, fake = guard.Ledger(tmp_path), FakeSchwab()
    broker = SchwabLiveBrokerAdapter(fake, armed=lambda: True)
    o = {"symbol": "SPY", "asset": "equity", "side": "buy", "kind": "limit", "qty": 5, "limit": 100}
    monkeypatch.setenv("TRADING_MODE", "PAPER")
    with pytest.raises(ValueError, match="TRADING_MODE"):
        reconciler.execute_live(led, broker, o, confirmed=True, now=OPEN)
    monkeypatch.setenv("TRADING_MODE", "LIVE")
    with pytest.raises(ValueError):
        broker.submit({**o, "symbol": "ES"}, confirmed=True)
    row = reconciler.execute_live(led, broker, o, confirmed=True, strategy="auto", now=OPEN, background=False)
    assert led.load()["live_fills"] == [] and row["order_id"] == "77"
    reconciler.poll_order(led, broker, "77", tries=1)
    assert led.load()["live_fills"][0]["price"] == 99.98
    with pytest.raises(ValueError, match="Duplicate"):
        reconciler.execute_live(led, broker, o, confirmed=True, strategy="auto", now=OPEN, background=False)
    assert len(fake.sent) == 1
    trips = []
    assert reconciler.reconcile(led, broker, trips.append)["positions"][0]["symbol"] == "AAPL"
    fake.equity = 8000
    reconciler.reconcile(led, broker, trips.append)
    assert trips
    trips.clear()
    fake.fail = True
    for _ in range(3):
        reconciler.reconcile(led, broker, trips.append)
    assert trips == ["3 broker errors in a row"]
    assert parse_order({"status": "FILLED"})["fill_price"] is None


def bars(last=100.0):
    start = date(2026, 1, 1)
    out = [Bar((start + timedelta(days=i)).isoformat(), 100.0, 101.0, 99.0, 100.0, 1e6) for i in range(60)]
    out[-1] = Bar(out[-1].date, 100.0, max(101.0, last), min(99.0, last), last, 1e6)
    return out


@pytest.fixture
def desk(tmp_path):
    from paper_trader.server import Desk

    feed = {"bars": bars()}
    with patch.object(quotes, "load_bars", lambda s, refresh=False: feed["bars"]):
        d = Desk(tmp_path / "paper_state.json")
        d.journal = Journal("SPY", Params(), 60)
        d.strict_exec = True
        d.feed = feed
        yield d


def test_whole_units_and_fixed_size(desk):
    out = desk.place({"side": "buy", "kind": "market"})
    assert out["shares"] == int(out["shares"]) > 0
    assert out["book"]["fills"][0]["hmm_regime"]
    again = journal_from_dict(json.loads(json.dumps(journal_to_dict(desk.journal))))
    assert again.close_orders == desk.journal.close_orders
    halted = desk.halt()
    assert len(halted["trades"]) == 1 and halted["breaker"]["hmm_regime"]
    assert "hmm_regime" in halted["trades"][0]


def test_sub_unit_refused_and_logged(desk):
    desk.journal = Journal("ES", Params(cash=1000), 60)
    with pytest.raises(ValueError, match="whole unit"):
        desk.place({"side": "buy", "kind": "stop", "stop": 500})
    book = desk.snapshot()["book"]
    assert book["fills"] == [] and "whole unit" in book["rejections"][0]["reason"]


def test_resting_order_queued_while_closed(desk):
    with patch.object(desk, "_fill_window", lambda: (False, None, "Queued")):
        out = desk.place({"side": "buy", "kind": "limit", "limit": 105, "tif": "GTC"})
        assert out["last_action"] == "working" and out["shares"] == 0
        assert out["book"]["working"][0]["wait"] == "Queued"
        assert desk.snapshot()["shares"] == 0
    desk.reset({"symbol": "QQQ", "switch": True})
    desk.work_all()
    book = desk.snapshot()["book"]
    assert not book["working"] and book["fills"][0]["symbol"] == "SPY"


def test_real_closed_clock_accepts_limit(desk):
    closed = at("America/New_York", 2026, 12, 16, 20, 30)
    real = cal.check_session
    from paper_trader import session_guard
    with patch.object(session_guard, "sample_clock_skipped", lambda: False), \
            patch.object(cal, "check_session", lambda m, now=None, a=0, b=0: real(m, closed, a, b)), \
            patch.object(quotes, "buy_quote_block", lambda s, refresh=True: "stale"), \
            patch.object(desk, "_schwab_book", lambda: None):
        out = desk.place({"side": "buy", "kind": "limit", "limit": 95, "tif": "GTC"})
        assert out["last_action"] == "working"
        assert out["risk"]["resting_reasons"] == []


def test_ai_buy_and_kill(desk):
    out = desk.ai_buy("QQQ", 0.5, 2.0, 3.5, "ai latch")
    assert out["ai_fill"]["symbol"] == "QQQ" and desk.journal.symbol == "SPY"
    assert desk._read_shelf()["QQQ"]["summary"]["shares"] > 0
    desk.ai_buy("SPY", 1.0, 1.5, 3.0)
    desk.place({"side": "sell", "kind": "market"})
    with pytest.raises(ValueError, match="Duplicate"):
        desk.ai_buy("SPY", 1.0, 1.5, 3.0)
    desk.halt()
    with pytest.raises(ValueError):
        desk.ai_buy("IWM", 1.0, 1.5, 3.0)


def test_halt_without_quotes(desk):
    def down(s, refresh=False):
        raise ValueError("No market quote for SPY")
    with patch.object(quotes, "load_bars", down):
        out = desk.halt()
    assert out["breaker"]["tripped"]
    assert risk_manager.kill_state(desk.kill_path, out["breaker"]["day"])["armed"]


def test_options_auto_preflight(desk):
    desk.halt()
    with patch("paper_trader.schwab_client.option_chain", side_effect=AssertionError("scanned")):
        for _ in range(5):
            assert desk.options_auto({"buy": True, "symbols": ["SPY"]})["halted"]
    book = desk.snapshot()["book"]
    assert book["fills"] == [] and len(book["rejections"]) == 1 and book["rejections"][0]["count"] == 5


def test_daily_loss_trips(desk):
    desk.journal.fills.append({"at": int(time.time()), "symbol": "SPY", "side": "sell", "qty": 1, "price": 1, "pnl": -1500})
    desk._check_daily_loss()
    assert desk.breaker()["tripped"]


def test_loss_streak_cooldown():
    t = [{"exit_date": "2026-12-01", "pnl": -1}]
    assert guard.recent_trades(t, "2026-12-05") == t
    assert guard.recent_trades(t, "2026-12-20") == []
