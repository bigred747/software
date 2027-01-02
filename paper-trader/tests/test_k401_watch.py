import json
import re
import shutil
import subprocess
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from paper_trader import ext_k401 as k, k401_data as d, learn
from paper_trader.model import Bar
from paper_trader.samples import market_row
from tools.k401_scanner import scan_k401
from tools.master_401k_planner import DEFERRAL, evaluate_master_401k

ROOT = Path(__file__).resolve().parents[1]
TODAY = date(2027, 1, 4)


def bars(closes):
    start = TODAY - timedelta(days=len(closes) - 1)
    return [Bar((start + timedelta(days=i)).isoformat(), c, c, c, c, 1000) for i, c in enumerate(closes)]


@pytest.fixture
def desk(tmp_path, monkeypatch):
    sent = []
    monkeypatch.setattr(k.alert_dispatcher, "enqueue", lambda e, p: sent.append((e, p)))
    monkeypatch.setattr(k, "refresh_soon", lambda *a, **kw: None)
    monkeypatch.setattr(d, "today_ny", lambda: TODAY)
    return SimpleNamespace(state_path=tmp_path / "paper_state.json", sent=sent)


def post(desk, action, **body):
    return k.handle(desk, "POST", "/api/k401-watch/" + action, {}, body)


def test_list_and_catalog():
    assert len(k.ETFS) == 14
    assert all(market_row(t)["category"] == "etf" for t in k.TICKERS)
    assert {e["ticker"] for e in k.ETFS if e["sheltered"]} == {"JEPI", "JEPQ", "BND"}


def test_analyze_and_no_invented_ex_date():
    divs = [(TODAY - timedelta(days=n), 1.0) for n in (300, 210, 120, 30)]
    row = d.analyze(bars([100.0] * 400 + [94.0]), divs, today=TODAY)
    assert row["from_high_pct"] == -6.0 and row["change_pct"] == -6.0
    assert row["cross_date"] == TODAY.isoformat()
    assert row["ttm_yield"] == round(4 / 94 * 100, 2) and row["frequency"] == "Quarterly"
    assert row["next_ex"] is None and row["last_ex"] == divs[-1][0].isoformat()
    empty = d.analyze([], [], today=TODAY)
    assert empty["price"] is None and empty["last_ex"] is None and empty["signal"] == "Unread"


def test_parsers():
    stamp = int(datetime(2026, 12, 1, 15, tzinfo=timezone.utc).timestamp())
    payload = {"chart": {"result": [{"events": {"dividends": {"1": {"amount": 0.25, "date": stamp}}}}]}}
    assert d.parse_dividends(payload) == [(date(2026, 12, 1), 0.25)]
    s = d.parse_schwab({"VOO": {"fundamental": {"divExDate": "2027-01-07T00:00:00Z", "divFreq": 4}, "quote": {"lastPrice": 500}}}, ["VOO"])
    row = d.analyze([], [], s["VOO"], today=TODAY)
    assert row["next_ex"] == "2027-01-07" and row["source"] == "Schwab" and row["frequency"] == "Quarterly"


def test_alerts_deduped(desk, monkeypatch):
    row = d.analyze(bars([100.0] * 400 + [94.0]), [], {"ex_date": "2027-01-07"}, today=TODAY)
    monkeypatch.setattr(d, "fetch_schwab", lambda s: {})
    monkeypatch.setattr(d, "read_symbol", lambda t, s: dict(row) if t == "VOO" else d.analyze([], []))
    kinds = [a["kind"] for a in k.refresh(desk)]
    assert sorted(kinds) == ["cross", "dip", "exdiv"] + ["overlap"] * 4
    assert len(desk.sent) == 4
    assert k.refresh(desk) == []
    post(desk, "update", ticker="VTI", watch=False)
    post(desk, "update", ticker="VTI", watch=True)
    assert desk.sent[-1][0] == "k401_overlap"
    state = k.load(desk)
    state["sent"] = {}
    assert "exdiv" not in [a["kind"] for a in k.evaluate_alerts(state, TODAY - timedelta(days=1), 1e10)]


def test_failed_refresh_keeps_stale(desk, monkeypatch):
    monkeypatch.setattr(d, "fetch_schwab", lambda s: {})
    monkeypatch.setattr(d, "read_symbol", lambda t, s: d.analyze(bars([50.0] * 300), [], today=TODAY))
    k.refresh(desk)
    monkeypatch.setattr(d, "read_symbol", lambda t, s: d.analyze([], []))
    k.refresh(desk)
    assert k.load(desk)["market"]["VOO"]["stale"] is True


def test_state_and_bot_merge(desk, tmp_path, monkeypatch):
    watch = tmp_path / "learn_watch.json"
    learn.remember_symbols(watch, ["AAPL"])
    assert len(k.handle(desk, "GET", "/api/k401-watch", {}, {})["bot"]["symbols"]) == 14
    out = post(desk, "update", ticker="VOO", watch=False, drip=False, filter="core", banner_dismissed=True, projection={"years": 10})
    assert "VOO" not in out["bot"]["symbols"]
    learn.remember_symbols(watch, ["MSFT"])
    assert learn.read_watch(watch)[1] == ("MSFT",)
    assert "VTI" in learn.read_addon_watch(watch)
    seen = []

    def fake(symbol, refresh=False):
        seen.append(symbol)
        raise ValueError("stop")

    monkeypatch.setattr(learn.quotes, "load_bars", fake)
    w = learn.Watcher(tmp_path / "learn_state.json")
    w._saved["cursor"] = len(learn.WATCH) + 1
    w._once()
    assert seen == ["VTI"]
    saved = k.load(desk)
    assert saved["filter"] == "core" and saved["projection"]["years"] == 10 and saved["drip_off"] == ["VOO"]
    out = post(desk, "reset")
    assert out["paused"] == [] and out["drip_off"] == [] and len(out["bot"]["symbols"]) == 14
    for bad in ({"ticker": "XXX", "watch": True}, {"filter": "no"}, {"projection": {"years": 0}}, {"drip": "yes"}):
        with pytest.raises(ValueError):
            post(desk, "update", **bad)
    assert k.handle(desk, "GET", "/api/other", {}, {}) is None


def test_limits_consistent():
    assert evaluate_master_401k(age=40, tax_year=2027)["limits"]["elective_deferral"] == 25500
    scan = scan_k401(age=55, tax_year=2027)["limits"]
    assert scan["elective_deferral"] == 34000 and scan["secure_roth_fica_threshold"] == 155000
    assert "2026-66" in scan["label"]
    ui = (ROOT / "web" / "master_finance_ui.js").read_text(encoding="utf-8")
    for year, row in DEFERRAL.items():
        assert f'{year}: {{ None: {row["None"]}, "50+": {row["50+"]}, "60-63": {row["60-63"]} }}' in ui


@pytest.mark.skipif(not shutil.which("node"), reason="node missing")
def test_js_matches_python():
    script = """
    require('./web/f401k.js'); require('./web/ext_k401.js');
    const W = PaperK401Watch, lim = {};
    for (const y of [2026, 2027]) lim[y] = [40, 55, 61].map(a => PaperF401k.deferralCeiling({tax_year: y, age: a}));
    console.log(JSON.stringify({lim, etfs: W.ETFS, ov: W.OVERLAPS,
      on: W.projectFund(1000, 0, 10, 5, 4, 0, 'Quarterly', true), off: W.projectFund(1000, 0, 10, 5, 4, 0, 'Quarterly', false)}));
    """
    out = json.loads(subprocess.run(["node", "-e", script], cwd=ROOT, capture_output=True, text=True, check=True).stdout)
    assert out["etfs"] == k.ETFS
    assert [tuple(o) for o in out["ov"]] == k.OVERLAPS
    for year, row in DEFERRAL.items():
        assert out["lim"][str(year)] == list(row.values())
    assert out["on"]["total"] > out["off"]["total"] and out["off"]["cash"] > 0
    assert not re.search(r"style=", (ROOT / "web" / "ext_k401.js").read_text(encoding="utf-8"))
