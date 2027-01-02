import json
import math
import shutil
import subprocess
from pathlib import Path

import pytest

from paper_trader import alert_dispatcher, ext_flow
from paper_trader.model import Bar
from paper_trader.strategy_board import strategy_snapshot

ROOT = Path(__file__).resolve().parents[1]


def walk(n=600):
    bars, c = [], 100.0
    for i in range(n):
        o = c
        c = o * (1 + 0.012 * math.sin(i / 25) + 0.01 * math.sin(i * 1.7))
        bars.append(Bar(f"d{i:04d}", o, max(o, c) * 1.005, min(o, c) * 0.995, c, 100.0))
    return bars


def row(bars):
    return next(r for r in strategy_snapshot(bars)["rows"] if r["id"] == "rungdesk")


def test_registered_and_ranked():
    got = row(walk())
    assert got["name"] == "Rung Desk" and got["ready"] and got["trades"] > 0
    assert got["rungs"] == 5
    assert not row(walk(50))["ready"]


def test_no_lookahead():
    bars = walk()
    full, part = ext_flow.rung_plan(bars), ext_flow.rung_plan(bars[:333])
    assert part["enter"] == full["enter"][:333]
    assert part["exit"] == full["exit"][:333]
    flat = next(i for i in range(130, 600) if full["exit"][i])
    first = next(i for i in range(flat, 600) if full["enter"][i])
    assert row(bars[: first + 1])["call"] == "BUY"


@pytest.mark.skipif(not shutil.which("node"), reason="node missing")
def test_matches_js_engine():
    bars = walk()
    script = "const F=require('./web/ext_flow_engine.js');const p=F.rungPlan(JSON.parse(require('fs').readFileSync(0,'utf8')));console.log(JSON.stringify([p.enter,p.exit]))"
    data = json.dumps([{"open": b.open, "high": b.high, "low": b.low, "close": b.close} for b in bars])
    enter, leave = json.loads(subprocess.run(["node", "-e", script], input=data, capture_output=True, text=True, cwd=ROOT, check=True).stdout)
    plan = ext_flow.rung_plan(bars)
    assert plan["enter"] == enter and plan["exit"] == leave
    subprocess.run(["node", "tests/flow_engine.test.js"], cwd=ROOT, check=True, capture_output=True)


def test_alert_route(monkeypatch):
    sent = []
    monkeypatch.setattr(alert_dispatcher, "enqueue", lambda event, payload: sent.append(payload) or {"queued": True})
    body = {"symbol": "SPY", "frame": "1D", "side": "bull", "confirmed": "2026-01-02", "high": 10, "low": 9}
    assert ext_flow.handle(None, "GET", "/api/other", {}, {}) is None
    assert ext_flow.handle(None, "POST", "/api/flow/alert", {}, body)["queued"]
    assert ext_flow.handle(None, "POST", "/api/flow/alert", {}, body)["duplicate"]
    assert len(sent) == 1
    with pytest.raises(ValueError):
        ext_flow.handle(None, "POST", "/api/flow/alert", {}, {**body, "side": "x"})
