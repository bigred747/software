"""Tests for the AI engine, telemetry, backtester and desk service (stdlib data only)."""

import json
import math
import random
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend import ai_desk_engine as E
from backend import ai_telemetry as T
from backend import ai_walkforward_backtest as BT
from paper_trader import ai_features as F
from paper_trader import ai_models as M
from paper_trader import ext_ai, risk_manager
from paper_trader.backtest import run_backtest
from paper_trader.model import Bar, Params


def make_bars(n=260, seed=1, drift=0.001, vol=0.015, start=date(2024, 1, 1)):
    rng, px, out = random.Random(seed), 100.0, []
    for i in range(n):
        o = px * (1 + rng.gauss(0, 0.002))
        c = o * math.exp(rng.gauss(drift + 0.003 * math.sin(i / 15), vol))
        h = max(o, c) * (1 + rng.uniform(0.001, 0.012))
        l = min(o, c) * (1 - rng.uniform(0.001, 0.012))
        out.append(Bar((start + timedelta(days=i)).isoformat(), o, h, l, c, rng.uniform(5e5, 2e6)))
        px = c
    return out


def make_vix(bars):
    return [Bar(b.date, 18, 19, 17, 18 + math.sin(i), 0.0) for i, b in enumerate(bars)]


@pytest.fixture(scope="module")
def trained(tmp_path_factory):
    bars = make_bars()
    eng = E.MultiAssetAIDeskEngine(tmp_path_factory.mktemp("m"))
    assert eng.fit_walk_forward(bars, fast=True)["status"] == "TRAINED"
    return eng, bars


# ---------------------------------------------------------------- engine

def test_features_have_no_lookahead():
    bars = make_bars(340)
    vix = make_vix(bars)
    full, part = F.Table(bars, vix), F.Table(bars[:300], vix)
    for i in range(300):
        assert full.rows[i] == part.rows[i]
        assert full.obs[i] == part.obs[i]
        assert full.fire[i] == part.fire[i]


def test_hmm_filter_is_causal(trained):
    eng, bars = trained
    obs = [o for o in F.Table(bars).obs if o]
    assert M.hmm_filter(eng.model["hmm"], obs[:100]) == M.hmm_filter(eng.model["hmm"], obs)[:100]
    means = [m[0] for m in eng.model["hmm"]["mu"]]
    assert means == sorted(means)


def test_purge_gap():
    idx = [i for i in range(30, 400) if i % 3]
    splits = list(E.purged_splits(idx))
    assert len(splits) == 4
    for tr, te in splits:
        assert idx[te[0]] - idx[tr[-1]] > 10


def test_label_barrier():
    bars = make_bars(60)
    t = F.Table(bars)
    i = 40
    t.h[i + 1], t.l[i + 1] = t.c[i] + 3.1 * t.atr[i], t.c[i]
    assert E.triple_barrier(t, i)[0] == 1
    t.l[i + 1] = t.c[i] - 1.6 * t.atr[i]
    assert E.triple_barrier(t, i)[0] == 0
    assert E.triple_barrier(t, 55) is None


def test_persistence_and_schema(trained, tmp_path):
    eng, bars = trained
    again = E.MultiAssetAIDeskEngine(eng.model_dir, auto_fit=False)
    a, b = eng.evaluate_symbol("X", "etf", bars), again.evaluate_symbol("X", "etf", bars)
    assert a.model_version == b.model_version and a.gbm_win_prob == b.gbm_win_prob
    assert a.feature_hash == b.feature_hash
    bad = dict(eng.model, schema_hash="other")
    (tmp_path / "default.json").write_text(json.dumps(bad))
    cold = E.MultiAssetAIDeskEngine(tmp_path, auto_fit=False)
    res = cold.evaluate_symbol("X", "etf", bars)
    assert res.status == "UNREAD" and res.model_state == "UNTRAINED"


def test_deterministic(trained):
    eng, bars = trained
    other = E.MultiAssetAIDeskEngine(None)
    other.fit_walk_forward([b.__dict__ for b in bars], fast=True)
    assert other.model["history"] == eng.model["history"]


def test_fail_closed(trained):
    eng, bars = trained
    vix = make_vix(bars)
    assert eng.evaluate_symbol("X", "etf", bars, require_vix=True).status == "UNREAD"
    assert eng.evaluate_symbol("X", "etf", bars, vix_bars=vix[:100], require_vix=True).status == "UNREAD"
    assert eng.evaluate_symbol("X", "etf", bars, in_cash_hours=True, quote_age_s=121).status == "UNREAD"
    assert eng.evaluate_symbol("X", "etf", bars, options_read=True).status == "UNREAD"
    ok = eng.evaluate_symbol("X", "etf", bars, vix_bars=vix, require_vix=True, in_cash_hours=True, quote_age_s=5)
    assert ok.status == "LOCKED" and set(ok.gates) == set(E.GATES)
    assert -100 <= ok.lstm_seq_score <= 100 and 1.5 <= ok.ppo_stop_atr_mult <= 2 and 3 <= ok.ppo_target_atr_mult <= 3.5
    nan = bars[:-1] + [Bar(bars[-1].date, 1, 1, 1, float("nan"), 10)]
    assert eng.evaluate_symbol("X", "etf", nan).status == "UNREAD"


def test_preview_never_gates(trained):
    eng, bars = trained
    p = eng.evaluate_symbol("X", "etf", bars, is_closed_bar=False)
    assert p.status == "FORMING_PREVIEW" and not p.consensus and not any(p.gates.values())
    assert p.ppo_size_multiplier == 0 and not p.meta_pass


def test_single_class_and_flat():
    assert M.fit_gbm([[1.0], [2.0]], [0, 0])["kind"] == "const"
    assert M.predict(E.fit_stack([[1.0]] * 50, [0] * 50, list(range(50)), 10, 1), [1.0]) < 0.1
    flat = [Bar(b.date, 10, 10, 10, 10, 100) for b in make_bars(150)]
    assert E.MultiAssetAIDeskEngine(None).fit_walk_forward(flat)["status"] == "INSUFFICIENT_DATA"


def test_learners_learn():
    rng = random.Random(0)
    X = [[rng.random(), rng.random()] for _ in range(300)]
    y = [int(r[0] > 0.5) for r in X]
    for fit in (M.fit_gbm, M.fit_rf, M.fit_lr):
        m = fit(X, y)
        assert M.auc(y, [M.predict(m, r) for r in X]) > 0.9
    pol = M.fit_ppo([[1.0, rng.random()] for _ in range(100)], lambda i, a: a[0] - a[1], heads=2)
    up, down = M.ppo_act(pol, [1.0, 0.5])
    assert up > 0.6 and down < 0.4
    seqs = [[[v] * 2 for _ in range(15)] for v in [rng.uniform(-1, 1) for _ in range(60)]]
    ys = [s[0][0] * 0.8 for s in seqs]
    net = M.fit_lstm(seqs, ys, epochs=8)
    assert M.lstm_score(net, [[1.0, 1.0]] * 15) > M.lstm_score(net, [[-1.0, -1.0]] * 15)


def test_ppo_bounds():
    assert E.ppo_outputs(E.BEAR, 1, [1, 1, 1])[0] == 0
    assert E.ppo_outputs(E.CHOP, 1, [1, 1, 1])[0] == 0.35
    assert E.ppo_outputs(E.BULL, 0.5, [0, 0, 0]) == (0.75, 1.5, 3.0)
    assert E.ppo_outputs(E.BULL, 2, [1, 1, 1]) == (1.0, 2.0, 3.5)


def test_exported_trees_match_library():
    lgb, np = M.lib("lightgbm"), M.lib("numpy")
    if lgb is None:
        pytest.skip("pure mode")
    rng = random.Random(0)
    X = [[rng.random() for _ in range(3)] for _ in range(200)]
    y = [int(r[0] + rng.random() > 1) for r in X]
    b = lgb.train({"objective": "binary", "verbose": -1, "num_threads": 1}, lgb.Dataset(np.array(X), label=y), 10)
    trees = [M._flatten(t["tree_structure"], M._lgb_node) for t in b.dump_model()["tree_info"]]
    m = {"kind": "gbm", "base": 0.0, "trees": trees}
    assert all(abs(M.predict(m, r) - p) < 1e-6 for r, p in zip(X, b.predict(np.array(X))))


# ---------------------------------------------------------------- telemetry

def test_audit_chain(tmp_path):
    log = T.AuditLog(tmp_path / "logs" / "a.jsonl")
    for k in range(3):
        log.append({"symbol": "X", "gbm_win_prob": k}, now=datetime(2026, 1, 2, 3, tzinfo=timezone.utc))
    assert log.verify()
    lines = log.path.read_text().splitlines()
    assert json.loads(lines[0])["denver_date"] == "2026-01-01"
    log.path.write_text("\n".join([lines[0], lines[2]]) + "\n")
    assert not log.verify()


def test_psi():
    rng = random.Random(3)
    ref = {f"f{k}": [rng.gauss(0, 1) for _ in range(400)] for k in range(7)}
    r = T.psi_reference(ref)
    assert T.drift(r, {k: [rng.gauss(0, 1) for _ in range(60)] for k in ref}) < T.PSI_LIMIT
    assert T.drift(r, {k: [rng.gauss(2, 1) for _ in range(60)] for k in ref}) > T.PSI_LIMIT
    assert T.psi(ref["f0"], ref["f0"]) == pytest.approx(0)


def test_drift_forces_shadow(trained):
    eng, bars = trained
    shadow = E.MultiAssetAIDeskEngine(None)
    ref = T.psi_reference({n: [1000 + (i * 37) % 200 for i in range(200)] for n in E.PSI_FEATURES})
    shadow.model = dict(eng.model, psi_ref=ref)
    s = shadow.evaluate_symbol("X", "etf", bars)
    assert s.model_state == "SHADOW_ADVISORY_ONLY" and not s.consensus and s.ppo_size_multiplier == 0


# ---------------------------------------------------------------- backtester

def test_baseline_matches_original_without_costs():
    bars = make_bars(400, seed=5)
    t = F.Table(bars)
    p = Params()
    buy, sell = BT._signals(t, p)
    sim = BT.simulate(t, 0, {}, buy, sell, {}, p, slip=0.0)
    orig = run_backtest(bars, p)
    assert orig.trades
    assert [(x["entry_date"], x["exit_date"], x["reason"]) for x in sim["trades"]] == \
        [(x.entry_date, x.exit_date, x.reason) for x in orig.trades]


def _stub(trained):
    eng, _ = trained
    seen = []

    def trainer(t):
        seen.append(t.dates[-1])
        return eng.model
    return trainer, seen


def test_walkforward_uses_only_past(trained, monkeypatch):
    bars = make_bars(330, seed=5)
    trainer, seen = _stub(trained)
    monkeypatch.setattr(E, "score_at", lambda m, t, i, p, with_lstm=True: {
        "regime": E.BULL, "gbm": 70.0, "meta_pass": True, "size": 1.0, "stop": 1.5, "target": 3.0})
    monkeypatch.setattr(E, "drift_at", lambda *a: 0.0)
    rep = BT.run_walkforward(bars, "X", bars[200].date, trainer=trainer, window=200)
    assert seen and all(f["train_end"] < f["apply_from"] for f in rep["refits"])
    modes = {m["id"]: m for m in rep["modes"]}
    assert {"baseline", "ai", "trend", "atr_stop", "trailing", "timeout", "combined"} <= set(modes)
    ai = modes["ai"]
    assert ai["trade_list"] and len(ai["curve"]) == 130
    by_date = {b.date: b for b in bars}
    for tr in ai["trade_list"]:
        assert tr["entry"] == pytest.approx(by_date[tr["entry_date"]].open * 1.0005, rel=1e-6)
    json.dumps(rep, allow_nan=False)


def test_backtest_block_counts():
    bars = make_bars(400, seed=5)
    t, p = F.Table(bars), Params()
    buy, sell = BT._signals(t, p)
    reads = {i: {"regime": E.BULL, "gbm": 40.0, "meta_pass": True, "ms": 0.1} for i in range(400)}
    sim = BT.simulate(t, 30, {"ai": True}, buy, sell, reads, p)
    assert not sim["trades"] and sim["counts"]["gbm"] == sum(1 for i in range(30, 400) if buy[i])


def test_saved_report():
    rep = BT.load_saved()
    assert rep["symbol"] == "XRP-USD" and rep["start"] == "2025-01-01" and rep["end"] == "2026-12-01"


# ---------------------------------------------------------------- service

CLOSED = datetime(2024, 9, 21, 15, tzinfo=timezone.utc)  # Saturday


@pytest.fixture
def desk(tmp_path, monkeypatch, trained):
    bars = make_bars(260)
    d = SimpleNamespace(state_path=tmp_path / "paper_state.json", kill_path=tmp_path / "risk_kill.json",
                        week_path=tmp_path / "w.json", loss_path=tmp_path / "l.json",
                        journal=SimpleNamespace(symbol="SPY"), tripped=False, bought=[], alerts=[])
    d.breaker = lambda: {"tripped": d.tripped}
    d.ai_buy = lambda *a: d.bought.append(a) or {"ok": True}
    d.data = {"as_of": int(CLOSED.timestamp())}
    monkeypatch.setattr(ext_ai, "now_utc", lambda: CLOSED)
    monkeypatch.setattr(ext_ai, "load_daily", lambda s, refresh=False: (make_vix(bars) if s == "^VIX" else bars, d.data["as_of"]))
    monkeypatch.setattr(ext_ai, "account", lambda desk: {"equity": 10000.0, "shares": 0, "trades": []})
    monkeypatch.setattr(ext_ai.session_guard, "paper_order_block", lambda *a, **k: "")
    monkeypatch.setattr(ext_ai.alert_dispatcher, "enqueue", lambda e, p: d.alerts.append(e))
    monkeypatch.setattr(F, "tide_read", lambda board: {"ready": True, "on": False, "why": "off"})
    d.svc = ext_ai.service(d)
    d.svc.engine("SPY").model = trained[0].model
    return d


def call(d, method, path, **kw):
    return ext_ai.handle(d, method, "/api/ai/" + path, kw if method == "GET" else {}, kw if method == "POST" else {})


def force(monkeypatch, desk, **over):
    desk.svc.engine("SPY")._cache = {}
    base = {"k": 2, "regime": E.BULL, "gbm": 70.0, "meta": 70.0, "meta_pass": True, "size": 0.9,
            "stop": 1.6, "target": 3.2, "coil": 1.0, "seq": 0.2, **over}
    monkeypatch.setattr(E, "score_at", lambda *a, **k: dict(base))
    monkeypatch.setattr(E, "drift_at", lambda *a: 0.0)
    real = E.MultiAssetAIDeskEngine._infer
    monkeypatch.setattr(E.MultiAssetAIDeskEngine, "_infer", lambda self, *a: dict(real(self, *a), fire=True, edge=7))


def test_signal_nonblocking_and_status(desk):
    first = call(desk, "GET", "signal", symbol="SPY")
    assert first["status"] == "UNREAD" and first["model_state"] == "TRAINING"
    desk.svc.drain()
    st = call(desk, "GET", "status", symbol="SPY")
    assert st["signal"]["status"] == "LOCKED" and st["health"]["samples"] > 0 and st["ai_auto"] is False
    assert call(desk, "GET", "history", symbol="SPY")["rows"][-1]["date"] == st["signal"]["bar_date"]
    assert desk.svc.audit.verify() and desk.svc.audit.path.exists()
    assert ext_ai.fill_stamp(desk, "SPY")["feature_hash"] == st["signal"]["feature_hash"]
    assert ext_ai.cached(desk, "NONE") is None and ext_ai.fill_stamp(desk, "NONE")["hmm_regime"] is None
    assert "SPY" in call(desk, "POST", "batch", symbols=["SPY", "bad sym"])["signals"]
    assert ext_ai.handle(desk, "GET", "/api/other", {}, {}) is None


def test_train_endpoint(desk, monkeypatch):
    real = E.train
    monkeypatch.setattr(E, "train", lambda t, fast=False, seed=0: real(t, fast=True, seed=seed))
    assert call(desk, "POST", "train", symbol="QQQ")["model_state"] == "TRAINING"
    desk.svc.drain()
    assert (desk.svc.models / "QQQ.json").exists()
    rows = desk.svc.history("QQQ")
    desk.svc._merge_history("QQQ", [dict(rows[0], prob=-1)])
    assert desk.svc.history("QQQ") == rows


def test_order_paths(desk, monkeypatch):
    force(monkeypatch, desk)
    with pytest.raises(ValueError):
        call(desk, "POST", "order", symbol="SPY", confirmed="true")
    assert call(desk, "POST", "order", symbol="SPY", confirmed=True)["ok"]
    assert desk.bought[0][:4] == ("SPY", 0.9, 1.6, 3.2)
    force(monkeypatch, desk, gbm=60.0)
    assert not call(desk, "POST", "order", symbol="SPY", confirmed=True, mode="latch")["ok"]
    force(monkeypatch, desk)
    assert call(desk, "POST", "order", symbol="SPY", confirmed=True, mode="latch")["ok"]
    monkeypatch.setattr(F, "tide_read", lambda board: {"ready": False, "on": False, "why": "unread"})
    assert "tide" in call(desk, "POST", "order", symbol="SPY", confirmed=True)["error"]
    monkeypatch.setattr(F, "tide_read", lambda board: {"ready": True, "on": False, "why": ""})
    monkeypatch.setattr(ext_ai, "account", lambda d: {"equity": 0.0})
    assert "risk" in call(desk, "POST", "order", symbol="SPY", confirmed=True)["error"]
    assert len(desk.bought) == 2
    del desk.ai_buy
    assert not call(desk, "POST", "order", symbol="SPY", confirmed=True)["ok"]


def test_missing_vix_stale_and_chain(desk, monkeypatch):
    monkeypatch.setattr(ext_ai, "load_chain", lambda d, s: {"ok": False, "contracts": []})
    assert "Schwab" in desk.svc._refresh_options("SPY")["reason"]
    open_now = datetime(2024, 9, 16, 15, tzinfo=timezone.utc)
    monkeypatch.setattr(ext_ai, "now_utc", lambda: open_now)
    desk.data["as_of"] = int(open_now.timestamp()) - 500
    assert "120" in desk.svc.refresh("SPY")["reason"]
    desk.data["as_of"] = int(open_now.timestamp())
    assert desk.svc.refresh("SPY")["status"] == "LOCKED"
    assert desk.svc.cache["SPY"]["preview"]["status"] == "FORMING_PREVIEW"
    monkeypatch.setattr(desk.svc, "vix", lambda: [])
    assert "VIX" in desk.svc.refresh("SPY")["reason"]


def test_auto_and_halt(desk, monkeypatch):
    force(monkeypatch, desk)
    with pytest.raises(ValueError):
        call(desk, "POST", "auto", enabled=True)
    assert call(desk, "POST", "auto", enabled=True, confirmed=True)["ai_auto"]
    desk.svc.refresh("SPY")
    assert not desk.bought  # AI Auto never buys on its own
    assert ext_ai.on_halt(desk) == E.BULL and not desk.svc.auto
    desk.tripped = True
    with pytest.raises(ValueError):
        call(desk, "POST", "auto", enabled=True, confirmed=True)
    assert not call(desk, "POST", "order", symbol="SPY", confirmed=True)["ok"]
    assert call(desk, "GET", "signal", symbol="SPY")["ppo_size_multiplier"] == 0
    desk.tripped = False
    risk_manager.set_kill(True, "x", desk.kill_path, ext_ai.desk_day())
    assert desk.svc.halted() and desk.kill_path.exists()


def test_alerts(desk, monkeypatch):
    force(monkeypatch, desk)
    desk.svc.refresh("SPY")
    force(monkeypatch, desk, k=0, regime=E.BEAR, meta_pass=False, size=0.0)
    monkeypatch.setattr(E, "drift_at", lambda *a: 0.9)
    desk.svc.refresh("SPY")
    desk.svc.refresh("SPY")
    assert desk.alerts == ["ai_regime", "ai_drift"]


def test_frames_and_backtest_job(desk, monkeypatch):
    def frame(s, f):
        raise ValueError("no feed")
    monkeypatch.setattr(ext_ai, "load_frame", frame)
    call(desk, "GET", "frames", symbol="SPY")
    desk.svc.drain()
    rows = {r["frame"]: r for r in call(desk, "GET", "frames", symbol="SPY")["rows"]}
    assert list(rows) == list(ext_ai.FRAMES) and rows["1D"]["status"] == "LOCKED" and rows["39m"]["status"] == "UNREAD"
    monkeypatch.setattr(BT, "run_for_symbol", lambda *a, progress=None: {"symbol": a[0]})
    job = call(desk, "POST", "backtest", preset="xrp")["job"]
    for _ in range(100):
        res = call(desk, "GET", "backtest", job=job)
        if res["status"] != "running":
            break
        time.sleep(0.02)
    assert res["report"]["symbol"] == "XRP-USD"


def test_http_halt_blocks_ai(tmp_path, monkeypatch, trained):

    import threading
    from urllib.request import Request, urlopen
    from paper_trader import quotes, server
    from paper_trader.journal import Journal
    from paper_trader.model import Params as P

    bars = make_bars(260)
    monkeypatch.setattr(quotes, "load_bars", lambda s, refresh=False: bars)
    monkeypatch.setattr(ext_ai, "now_utc", lambda: CLOSED)
    monkeypatch.setattr(ext_ai, "load_daily", lambda s, refresh=False: (make_vix(bars) if s == "^VIX" else bars, int(CLOSED.timestamp())))
    monkeypatch.setattr(ext_ai.alert_dispatcher, "enqueue", lambda e, p: {})
    monkeypatch.setattr(F, "tide_read", lambda board: {"ready": True, "on": False, "why": "off"})
    srv = server.create_server(tmp_path / "paper_state.json", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    d = srv.desk
    d.journal = Journal("SPY", P(), 260)
    d.svc = ext_ai.service(d)
    d.svc.engine("SPY").model = trained[0].model
    force(monkeypatch, d)

    def post(path, **body):
        req = Request(f"http://127.0.0.1:{srv.server_address[1]}{path}", json.dumps(body).encode(),
                      {"Content-Type": "application/json"})
        return json.load(urlopen(req, timeout=30))

    try:
        out = post("/api/ai/order", symbol="SPY", confirmed=True)
        assert out["ok"], out
        assert out["result"]["ai_fill"]["hmm_regime"] == E.BULL
        assert post("/api/ai/auto", enabled=True, confirmed=True)["ai_auto"]
        post("/api/paper/halt", confirmed=True)
        assert not d.svc.auto
        saved = json.loads(Path(d.breaker_path).read_text())
        assert saved["hmm_regime"] == E.BULL and d.breaker()["tripped"]
        assert not post("/api/ai/order", symbol="SPY", confirmed=True)["ok"]
    finally:
        srv.shutdown()
        srv.server_close()


def test_view_cache_and_refusal_dedupe(desk, monkeypatch):
    force(monkeypatch, desk)
    sig = desk.svc.refresh("SPY")
    call(desk, "GET", "signal", symbol="SPY")
    assert ("SPY", sig["bar_date"]) in desk.svc.views
    t0 = time.perf_counter()
    for _ in range(50):
        call(desk, "GET", "signal", symbol="SPY")
    assert (time.perf_counter() - t0) / 50 < 0.005
    desk.tripped = True
    assert call(desk, "GET", "signal", symbol="SPY")["ppo_size_multiplier"] == 0
    for _ in range(3):
        call(desk, "POST", "order", symbol="SPY", confirmed=True)
    assert desk.svc.audit.path.read_text().count("order_refused") == 1
    assert isinstance(E.HAS_LGB, bool)
