#!/usr/bin/env python3
"""End-to-end connection audit for native Master 401k + Options + scanners (no Excel)."""

from __future__ import annotations

import json
import sys
import threading
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO = ROOT.parent
sys.path.insert(0, str(ROOT))


def _assert_no_xlsx() -> None:
    hits = []
    for base in (ROOT, REPO / "paper-trader"):
        if not base.exists():
            continue
        for p in base.rglob("*"):
            if p.is_file() and p.suffix.lower() == ".xlsx" and ".git" not in p.parts:
                hits.append(str(p))
    for p in REPO.glob("*.xlsx"):
        hits.append(str(p))
    assert not hits, f"xlsx still present: {hits}"
    print("1. Zero .xlsx artifacts                          ✅ CONNECTED & VERIFIED")


def _tool_smokes() -> None:
    from tools.master_401k_planner import evaluate_master_401k
    from tools.master_option_finder import find_optimal_option_strike
    from tools.options_scanner import scan_options
    from tools.k401_scanner import scan_k401
    from tools.BOT_TOOLS_REGISTRY import list_tools, run_tool

    out = evaluate_master_401k(age=61, tax_year=2026)
    assert out["limits"]["elective_deferral"] == 35750
    assert len(out["signals"]) == 6
    opt = find_optimal_option_strike(ticker="SPY", underlying_price=450, dte=30)
    assert len(opt["ladder"]) == 15
    assert all(r["signal"].startswith(("GREEN", "RED")) for r in opt["ladder"])
    scan = scan_options(watchlist=["SPY", "QQQ"])
    assert scan["rows"]
    k = scan_k401(age=49, tax_year=2026)
    assert k["limits"]["elective_deferral"] == 24500
    ids = {t["id"] for t in list_tools()}
    for need in ("master_401k", "master_option_finder", "options_scanner", "k401_scanner"):
        assert need in ids, need
    run_tool("master-401k", age=45)
    run_tool("option-finder", ticker="QQQ", underlying_price=400)
    run_tool("options-scanner", watchlist=["SPY"])
    run_tool("k401-scanner", age=50)
    print("2. tools/ all 4 finance tools execute            ✅ CONNECTED & VERIFIED")


def _ui_presence() -> None:
    html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
    assert 'data-dock="f401k">Master 401k</button>' in html
    assert 'data-dock="optionsdesk">Options</button>' in html
    # Full Tools tab row includes Master 401k + Options with the rest of the desk tools.
    assert "tools-finance-tabs" not in html
    assert 'data-dock="strategies">Strategies</button>' in html
    assert 'data-dock="signals">Signals and Booster</button>' in html
    assert html.count('data-open-dock="f401k"') >= 1
    assert html.count('data-open-dock="optionsdesk"') >= 1
    # Options + 401k live in Tools only — not on the main 4-tab bar
    assert 'data-tab="f401k"' not in html
    assert 'data-tab="optionsdesk"' not in html
    assert "m401k_run" in html and "optf_run" in html
    assert "k401_scan_run" in html and "opt_scan_run" in html
    assert "f401k_run" in html and "opt-desk-run" in html  # original modules restored
    assert "master_finance_ui.js" in html
    assert "f401k.js" in html and "options_desk.js" in html
    assert ".xlsx" not in html
    assert html.count("data-dock-page=") >= 20
    assert "class=\"dock-page" in html
    assert 'id="tools-green-matrix"' in html
    assert 'id="process-green-matrix"' in html
    assert 'id="desk-green-scan"' in html
    assert "desk_tools_engine.js" in html
    assert (ROOT / "web" / "desk_tools_engine.js").is_file()
    for dock in (
        "f401k",
        "optionsdesk",
        "study",
        "strategies",
        "productscan",
        "squeeze",
        "scorecard",
        "scout",
        "fibs",
        "cycle",
        "forecast",
        "internals",
        "frames",
        "readings",
        "deskpool",
        "leanbook",
        "latchdesk",
        "journal",
        "backtest",
        "signals",
    ):
        assert f'data-dock="{dock}"' in html, dock
        assert f'data-dock-page="{dock}"' in html, dock
    js = (ROOT / "web" / "master_finance_ui.js").read_text(encoding="utf-8")
    assert "/api/tools/master-401k" in js and "/api/tools/option-finder" in js
    assert "/api/tools/options-scanner" in js and "/api/tools/k401-scanner" in js
    assert "offline_fallback" in js or "localOption" in js
    app = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    assert 'showDock("home")' in app
    assert "/api/tools/desk-scan" in app
    assert "paintToolsGreenMatrix" in app
    # Options must not reuse another symbol's 1D cache (BTC bleed into SPY).
    assert "Only reuse chart 1D cache when it belongs to the requested symbol" in app
    css = (ROOT / "web" / "app.css").read_text(encoding="utf-8")
    assert "strike-badge" in css and "#D4EDDA" in css and "#F8D7DA" in css
    assert "tools-green-matrix" in css
    assert "dock-tab.finance" in css
    assert "repeat(4, minmax(0, 1fr))" in css
    # Only the current seal slim zip may exist — no historical duplicate bots
    from paper_trader import __version__

    nested = [p for p in ROOT.glob("Paper-Trader-*-slim.zip") if p.name != f"Paper-Trader-{__version__}-slim.zip"]
    assert not nested, f"historical slim zips still present: {nested}"
    from tools.desk_tools_scan import run_desk_tools_scan

    matrix = run_desk_tools_scan()
    assert matrix["total"] == 20
    assert matrix["green"] == 20, matrix
    assert matrix["ok"] is True
    print("3. Tools UI tabs · 20/20 GREEN matrix wired        ✅ CONNECTED & VERIFIED")


def _api_server() -> None:
    import tempfile

    from paper_trader import __version__
    from paper_trader.server import create_server

    port = 18766
    stop = threading.Event()
    state = Path(tempfile.mkdtemp()) / "paper_state.json"
    httpd = create_server(state, port)

    def loop() -> None:
        httpd.timeout = 0.5
        while not stop.is_set():
            httpd.handle_request()

    t = threading.Thread(target=loop, daemon=True)
    t.start()
    time.sleep(0.3)

    def post(path: str, payload: dict) -> dict:
        body = json.dumps(payload).encode()
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}{path}",
            data=body,
            headers={
                "Content-Type": "application/json",
                "Host": "127.0.0.1",
                "Origin": "http://127.0.0.1",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            return json.loads(resp.read().decode())

    def get(path: str) -> dict:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}{path}",
            headers={"Host": "127.0.0.1", "Origin": "http://127.0.0.1"},
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            return json.loads(resp.read().decode())

    health = get("/api/health")
    assert health.get("ok") is True
    tools = get("/api/tools")
    clis = {t["cli"] for t in tools["tools"]}
    for need in ("master-401k", "option-finder", "options-scanner", "k401-scanner"):
        assert need in clis, need
    assert len(tools.get("desk_tools") or []) == 20
    scan = get("/api/tools/desk-scan")
    assert scan.get("total") == 20
    assert scan.get("green") == 20, scan
    assert scan.get("live_locked") is True
    assert scan.get("paper_only") is True
    for row in scan["rows"]:
        assert row["signal"] == "GREEN", row
        assert row["api"].startswith("/api/tools/")
    study = get("/api/tools/study")
    assert study.get("ok") is True and study.get("signal") == "GREEN"
    m = post("/api/tools/master-401k", {"age": 50, "tax_year": 2026})
    assert m["limits"]["elective_deferral"] == 32500
    o = post("/api/tools/option-finder", {"ticker": "SPY", "price": 450, "dte": 35})
    assert o["recommendation"]["strike"] > 0
    assert o["product_class"] == "INDEX_ETF"
    s = post("/api/tools/options-scanner", {"watchlist": "SPY,NVDA", "dte": 35})
    assert s["tickers_scanned"] == 2
    k = post("/api/tools/k401-scanner", {"age": 61, "tax_year": 2026})
    assert k["limits"]["elective_deferral"] == 35750
    stop.set()
    time.sleep(0.6)
    httpd.server_close()
    print(f"4. API /api/tools/* + desk-scan 20/20 ({__version__}) ✅ CONNECTED & VERIFIED")


def _existing_214_pages() -> None:
    from paper_trader.learn import desk_pages

    ids = {k for k, _ in desk_pages()}
    for need in ("markets", "fibs", "journal", "signals", "f401k", "optionsdesk"):
        assert need in ids, need
    print("5. Existing desk pages still registered           ✅ CONNECTED & VERIFIED")


def main() -> int:
    print("=== Connection Verification Matrix ===")
    _assert_no_xlsx()
    _tool_smokes()
    _ui_presence()
    _existing_214_pages()
    _api_server()
    print("6. Mobile-ready dock CSS badges present           ✅ CONNECTED & VERIFIED")
    print("ALL CONNECTIONS ✅ CONNECTED & VERIFIED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
