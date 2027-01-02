"""Multi-asset AI desk engine. Paper trading only.

Labels
  GBM:  1 when price touches close + 3.0 ATR before close - 1.5 ATR within the
        next 10 bars. A bar touching both counts as a loss. No class weights.
  Meta: trained on bars where a primary desk long condition is active
        (SMA10 > SMA30, a squeeze release, or Edge score >= 4). 1 when a long
        filled at the next open, with a 1.5 ATR stop, 3.0 ATR target and a
        10-bar time exit, ends positive after 20 bps of round-trip costs.
  LSTM: tanh(5-bar forward move / (ATR * sqrt 5)).

Validation uses expanding walk-forward folds. Training rows stop 10 bars
before each test fold, so no training label overlaps a test row.
A fold or window with one class falls back to a Laplace-smoothed constant.
"""

from __future__ import annotations

import hashlib
import json
import math
import os
import random
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path

from paper_trader import ai_features as F
from paper_trader import ai_models as M
from paper_trader import ai_telemetry as T
from paper_trader.indicators import sma, squeeze_marks

SCHEMA = 2
SCHEMA_HASH = hashlib.sha256(json.dumps([SCHEMA, F.FEATURES, F.SEQ_FEATURES, F.WARMUP]).encode()).hexdigest()[:16]
MIN_BARS = 80
MIN_TRAIN_BARS = 120
HORIZON = 10
PURGE = 10
SEQ_HORIZON = 5
GATE = 58.0
GATES = ("hmm", "gbm", "meta", "edge", "tide", "risk", "breaker")
BEAR, CHOP, BULL = M.REGIMES
PSI_FEATURES = ("edge_score", "range_used", "range_coil", "squeeze_mom", "rvol", "volume_z",
                "cvd_slope", "dist_ema8", "dist_ema21", "rsi14", "macd_hist")
_PSI_COLS = {n: F.FEATURES.index(n) for n in PSI_FEATURES}
_META_COLS = [F.FEATURES.index(n) for n in ("edge_score", "range_coil", "squeeze_mom", "rvol", "cvd_slope",
                                            "dist_ema21", "dist_ema50", "rsi14", "macd_hist", "internals")]
FRAME_PERIODS = {"39m": 2520, "78m": 1260, "195m": 504, "1D": 252, "1W": 52}


@dataclass
class AIDeskSignal:
    symbol: str
    asset_class: str
    bar_date: str | None = None
    is_closed_bar: bool = True
    status: str = "UNREAD"
    hmm_regime: str = "UNREAD"
    hmm_bull_prob: float | None = None
    gbm_win_prob: float | None = None
    meta_pass: bool = False
    meta_confidence: float | None = None
    lstm_seq_score: float | None = None
    ppo_size_multiplier: float = 0.0
    ppo_stop_atr_mult: float | None = None
    ppo_target_atr_mult: float | None = None
    rationale: list = field(default_factory=list)
    consensus: bool = False
    edge_fire: bool = False
    edge_score: int | None = None
    edge_checks: dict = field(default_factory=dict)
    gates: dict = field(default_factory=lambda: {g: False for g in GATES})
    model_state: str = "UNREAD"
    psi: float | None = None
    latency_ms: float = 0.0
    feature_hash: str | None = None
    model_version: str | None = None
    hmm_probs: dict = field(default_factory=dict)
    hmm_transitions: dict = field(default_factory=dict)
    atr: float | None = None
    close: float | None = None
    coil_ratio: float | None = None
    coil_state: str | None = None
    recommended_shares: float = 0.0
    expected_move: float | None = None
    lstm_breakout_prob: float | None = None
    ai_score: float | None = None
    features: dict = field(default_factory=dict)
    reason: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


_OPTIONAL = {"HAS_LGB": "lightgbm", "HAS_XGB": "xgboost", "HAS_HMM": "hmmlearn", "HAS_TORCH": "torch"}


def __getattr__(name):
    """HAS_* flags load on first use, so starting the desk never imports torch."""
    if name in _OPTIONAL:
        return M.lib(_OPTIONAL[name]) is not None
    raise AttributeError(name)


# ---------------------------------------------------------------- labels & splits

def triple_barrier(t: F.Table, i: int, entry=None, up=3.0, down=1.5, horizon=HORIZON):
    """Return (label, exit price) or None when the horizon is incomplete."""
    if i + horizon >= t.n:
        return None
    entry = t.c[i] if entry is None else entry
    atr = t.atr[i]
    hi, lo = entry + up * atr, entry - down * atr
    for k in range(i + 1, i + horizon + 1):
        if t.l[k] <= lo:
            return 0, min(lo, t.o[k])
        if t.h[k] >= hi:
            return 1, max(hi, t.o[k])
    return 0, t.c[i + horizon]


def purged_splits(index: list[int], folds=4, purge=PURGE, min_train=0.4):
    """Expanding walk-forward over positions of bar indices.

    Yields (train_positions, test_positions); every training bar index is more
    than `purge` bars before the first test bar index.
    """
    n = len(index)
    start = int(n * min_train)
    size = max(1, (n - start) // folds)
    for f in range(folds):
        a = start + f * size
        b = n if f == folds - 1 else a + size
        if a >= n:
            break
        train = [p for p in range(a) if index[p] < index[a] - purge]
        if train:
            yield train, list(range(a, b))


def _primary(t: F.Table):
    fast, slow = sma(t.c, 10), sma(t.c, 30)
    buys, _, _ = squeeze_marks(t.h, t.l, t.c)
    return [bool((slow[i] is not None and fast[i] > slow[i]) or i in buys or t.edge[i] >= 4) for i in range(t.n)]


def _meta_x(t, i, probs, gbm):
    return [t.rows[i][j] for j in _META_COLS] + [probs[0], probs[2], gbm]


def _ppo_state(t, i, probs, gbm, meta):
    return [1.0, probs[2], probs[0], (gbm - 0.3) * 3, (meta - 0.5) * 3, M.clamp((t.coil(i) - 1) * 3, -2, 2)]


def stop_band(coil):
    """Stop range in ATR: 1.5-1.75 when coiled, 1.75-2.0 when expanding."""
    centre = 1.5 + 0.5 * M.clamp((coil - 0.8) / 0.45, 0.0, 1.0)
    lo = M.clamp(centre - 0.125, 1.5, 1.75)
    return lo, lo + 0.25


def ppo_outputs(regime, coil, acts):
    a_size, a_stop, a_target = acts
    size = 0.75 + 0.25 * a_size if regime == BULL else 0.35 if regime == CHOP else 0.0
    lo, hi = stop_band(coil)
    return size, lo + (hi - lo) * a_stop, 3.0 + 0.5 * a_target


def _fit_pruned_gbm(X, y, index, rounds, seed):
    """Permutation importance on an inner purged split, then refit on kept features."""
    k = len(X[0])
    cut = int(len(X) * 0.7)
    tr = [p for p in range(cut) if index[p] < index[cut] - PURGE]
    va = list(range(cut, len(X)))
    keep = list(range(k))
    importance = {}
    if len(tr) >= 30 and len(va) >= 15:
        model = M.fit_gbm([X[p] for p in tr], [y[p] for p in tr], rounds, seed)
        if model["kind"] != "const":
            used = {node[0] for tree in model["trees"] for node in tree if isinstance(node, list)}
            Xv, yv = [list(X[p]) for p in va], [y[p] for p in va]
            base = M.logloss(yv, [M.predict(model, r) for r in Xv])
            rng = random.Random(seed)
            for j in range(k):
                gain = 0.0
                if j in used:
                    col = [r[j] for r in Xv]
                    for _ in range(2):
                        perm = col[:]
                        rng.shuffle(perm)
                        for r, v in zip(Xv, perm):
                            r[j] = v
                        gain += (M.logloss(yv, [M.predict(model, r) for r in Xv]) - base) / 2
                    for r, v in zip(Xv, col):
                        r[j] = v
                importance[j] = gain
            keep = [j for j in range(k) if importance[j] > 0]
    if not keep:  # nothing generalizes: fall back to the base rate
        return {"kind": "subset", "cols": [], "inner": M._const(y)}, importance
    inner = M.fit_gbm([[r[j] for j in keep] for r in X], y, rounds, seed)
    return {"kind": "subset", "cols": keep, "inner": inner}, importance


def fit_stack(X, y, index, trees, seed):
    """RF + LR base learners combined by a logistic model fit on purged out-of-fold outputs."""
    oof, oy = [], []
    for tr, te in purged_splits(index, folds=3):
        if len(tr) < 15:
            continue
        Xt, yt = [X[p] for p in tr], [y[p] for p in tr]
        rf, lr = M.fit_rf(Xt, yt, max(10, trees // 2), seed), M.fit_lr(Xt, yt)
        oof += [[M.predict(rf, X[p]), M.predict(lr, X[p])] for p in te]
        oy += [y[p] for p in te]
    if not X:
        return M._const([])
    top = M.fit_lr(oof, oy, l2=0.05) if len(oof) >= 15 else M._const(y)
    rf, lr = M.fit_rf(X, y, trees, seed), M.fit_lr(X, y)
    return {"kind": "stack", "rf": rf, "lr": lr, "top": top, "backend": rf["backend"], "oof": len(oof)}


def _seq(t, i):
    if i - M.SEQ_LEN + 1 < F.WARMUP:
        return None
    s = t.seq[i - M.SEQ_LEN + 1: i + 1]
    return None if None in s else s


def fit_sequence(t: F.Table, epochs=6, samples=160, seed=M.SEED):
    seqs, ys, ups = [], [], []
    for i in range(F.WARMUP, t.n - SEQ_HORIZON):
        s = _seq(t, i)
        if s is None:
            continue
        move = t.c[i + SEQ_HORIZON] - t.c[i]
        seqs.append(s)
        ys.append(math.tanh(move / (t.atr[i] * math.sqrt(SEQ_HORIZON))))
        ups.append(1 if move > 0 else 0)
    if len(seqs) < 30:
        return None
    # Calibrate on a held-out tail, then refit on everything.
    cut = int(len(seqs) * 0.75)
    calib = M._const(ups)
    if cut - PURGE >= 30:
        early = M.fit_lstm(seqs[:cut - PURGE], ys[:cut - PURGE], epochs, samples, seed)
        calib = M.fit_lr([[M.lstm_score(early, s)] for s in seqs[cut:]], ups[cut:], l2=0.05)
        if calib["kind"] == "lr" and calib["w"][0] < 0:
            calib = M._const(ups)
    model = M.fit_lstm(seqs, ys, epochs, samples, seed)
    model["calib"] = calib
    return model


def sequence_score(model, t: F.Table, i=None):
    i = t.n - 1 if i is None else i
    s = _seq(t, i)
    return None if s is None else M.lstm_score(model, s)


# ---------------------------------------------------------------- training core

def train(t: F.Table, fast=False, seed=M.SEED, with_lstm=True) -> dict:
    rounds, trees, folds = (40, 20, 3) if fast else (80, 50, 4)
    idx = [i for i in range(F.WARMUP, t.n - HORIZON) if t.rows[i] is not None]
    if len(idx) < 60:
        raise ValueError(f"Only {len(idx)} usable training rows")
    obs_idx = [i for i in range(t.n) if t.obs[i] is not None]
    hmm = M.fit_hmm([t.obs[i] for i in obs_idx])
    probs = dict(zip(obs_idx, M.hmm_filter(hmm, [t.obs[i] for i in obs_idx])))
    X = [t.rows[i] for i in idx]
    y = [triple_barrier(t, i)[0] for i in idx]
    primary = _primary(t)
    meta_y = {}
    for i in idx:
        if primary[i]:
            _, px = triple_barrier(t, i, entry=t.o[i + 1])
            meta_y[i] = 1 if px / t.o[i + 1] - 1 - 0.002 > 0 else 0

    oof, history = {}, []
    for tr, te in purged_splits(idx, folds):
        gbm, _ = _fit_pruned_gbm([X[p] for p in tr], [y[p] for p in tr], [idx[p] for p in tr], rounds, seed)
        first = idx[te[0]]
        fold_obs = [i for i in obs_idx if i < first - PURGE]
        fold_hmm = M.fit_hmm([t.obs[i] for i in fold_obs], iters=8) if len(fold_obs) >= 20 else hmm
        upto = [i for i in obs_idx if i <= idx[te[-1]]]
        fprobs = dict(zip(upto, M.hmm_filter(fold_hmm, [t.obs[i] for i in upto])))
        for p in te:
            oof[idx[p]] = (M.predict(gbm, X[p]), fprobs[idx[p]])
        if not fast:
            mtr = [idx[p] for p in tr if idx[p] in meta_y]
            mtr_oof = [i for i in mtr if i in oof]
            stack = None
            if len(mtr_oof) >= 20:
                stack = fit_stack([_meta_x(t, i, oof[i][1], oof[i][0]) for i in mtr_oof],
                                  [meta_y[i] for i in mtr_oof], mtr_oof, 20, seed)
            for p in te:
                i = idx[p]
                g, pr = oof[i]
                regime = M.REGIMES[max(range(3), key=pr.__getitem__)]
                meta = None if stack is None else bool(regime != BEAR and M.predict(stack, _meta_x(t, i, pr, g)) * 100 >= GATE)
                history.append({"date": t.dates[i], "regime": regime, "prob": round(g * 100, 2), "meta": meta, "fire": t.fire[i]})

    label = dict(zip(idx, y))
    oy, op = [label[i] for i in oof], [oof[i][0] for i in oof]
    gbm, importance = _fit_pruned_gbm(X, y, idx, rounds, seed)

    # The stacker sees only out-of-fold GBM probabilities.
    midx = [i for i in idx if i in meta_y and i in oof]
    stack = fit_stack([_meta_x(t, i, oof[i][1], oof[i][0]) for i in midx], [meta_y[i] for i in midx], midx, trees, seed)

    pidx = [i for i in oof if max(range(3), key=oof[i][1].__getitem__) != 0] or list(oof)
    states = [_ppo_state(t, i, oof[i][1], oof[i][0], M.predict(stack, _meta_x(t, i, oof[i][1], oof[i][0]))) for i in pidx]
    cache = {}

    def reward(k, acts):
        i = pidx[k]
        regime = M.REGIMES[max(range(3), key=oof[i][1].__getitem__)]
        size, stop, target = ppo_outputs(regime, t.coil(i), acts)
        key = (i, stop, target)
        if key not in cache:
            _, px = triple_barrier(t, i, entry=t.o[i + 1], up=target, down=stop)
            cache[key] = (px - t.o[i + 1] - 0.002 * t.o[i + 1]) / (stop * t.atr[i])
        r = cache[key] * size
        return r - 0.25 * r * r  # mean-variance utility in R units

    ppo = M.fit_ppo(states, reward, iters=8 if fast else 15, seed=seed)
    lstm = fit_sequence(t, 3 if fast else 6, 80 if fast else 160, seed) if with_lstm else None

    ref_idx = idx[:-T.PSI_WINDOW] if len(idx) >= T.PSI_WINDOW + T.PSI_MIN_REF else []
    ref = T.psi_reference(_psi_cols(t, ref_idx))

    digest = hashlib.sha256(json.dumps([SCHEMA_HASH, seed, t.dates[idx[0]], t.dates[-1], [round(v, 8) for v in t.c]]).encode()).hexdigest()[:10]
    return {
        "schema": SCHEMA, "schema_hash": SCHEMA_HASH, "version": f"ai{SCHEMA}-{t.dates[-1]}-{digest}",
        "trained_at": datetime.now(timezone.utc).isoformat(), "trained_through": t.dates[-1],
        "hmm": hmm, "gbm": gbm, "meta": stack, "lstm": lstm, "ppo": ppo, "psi_ref": ref,
        "health": {
            "samples": len(idx), "meta_samples": len(midx),
            "base_rate": round(sum(y) / len(y), 4),
            "wf_accuracy": round(sum((p >= 0.5) == bool(v) for p, v in zip(op, oy)) / len(oy), 4) if oy else None,
            "wf_auc": None if not oy or M.auc(oy, op) is None else round(M.auc(oy, op), 4),
            "features_kept": [F.FEATURES[j] for j in gbm["cols"]],
            "features_pruned": [n for j, n in enumerate(F.FEATURES) if j not in gbm["cols"]],
            "importance": {F.FEATURES[j]: round(v, 6) for j, v in importance.items()},
            "backends": {"hmm": hmm["backend"], "gbm": M.backend_of(gbm), "meta": stack["backend"],
                         "lstm": lstm["backend"] if lstm else "off", "ppo": ppo["backend"]},
        },
        "history": history,
    }


def score_at(model, t: F.Table, i: int, probs, with_lstm=True) -> dict:
    k = max(range(3), key=probs.__getitem__)
    regime = M.REGIMES[k]
    g = M.predict(model["gbm"], t.rows[i])
    m = M.predict(model["meta"], _meta_x(t, i, probs, g))
    coil = t.coil(i)
    size, stop, target = ppo_outputs(regime, coil, M.ppo_act(model["ppo"], _ppo_state(t, i, probs, g, m)))
    seq = sequence_score(model["lstm"], t, i) if with_lstm and model.get("lstm") else None
    return {"k": k, "regime": regime, "gbm": g * 100, "meta": m * 100,
            "meta_pass": regime != BEAR and m * 100 >= GATE, "size": size, "stop": stop,
            "target": target, "coil": coil, "seq": seq}


def _psi_cols(t, idx):
    cols = {n: [t.rows[i][j] for i in idx] for n, j in _PSI_COLS.items()}
    cols["ret_1"] = [t.seq[i][0] for i in idx]
    cols["atr_pct"] = [t.seq[i][2] for i in idx]
    return cols


def drift_at(model, t: F.Table, i: int):
    idx = [k for k in range(max(0, i - T.PSI_WINDOW + 1), i + 1) if t.rows[k] is not None]
    return T.drift(model.get("psi_ref") or {}, _psi_cols(t, idx))


def periods_for(asset_class, frame="1D"):
    crypto = str(asset_class).lower() == "crypto"
    if crypto:
        return {"39m": 365 * 1440 / 39, "78m": 365 * 1440 / 78, "195m": 365 * 1440 / 195, "1W": 52}.get(frame, 365)
    return FRAME_PERIODS.get(frame, 252)


def shares_for(equity, price, atr, stop_mult, size_mult):
    if not (equity and equity > 0 and price > 0 and atr > 0 and size_mult > 0):
        return 0.0
    return min(equity * 0.01 / (atr * stop_mult), equity * 0.18 / price) * size_mult


def _days_between(a, b):
    try:
        return (date.fromisoformat(b[:10]) - date.fromisoformat(a[:10])).days
    except ValueError:
        return 0


# ---------------------------------------------------------------- engine

class MultiAssetAIDeskEngine:
    def __init__(self, model_dir="./ai_models", name="default", auto_fit=True, seed=M.SEED):
        self.model_dir = Path(model_dir) if model_dir is not None else None
        self.name = re.sub(r"[^A-Za-z0-9_.-]", "_", str(name))
        self.auto_fit = auto_fit
        self.seed = seed
        self.model = None
        self._cache = {}
        self.load()

    @property
    def path(self):
        return None if self.model_dir is None else self.model_dir / f"{self.name}.json"

    @property
    def trained(self):
        return self.model is not None

    def load(self) -> bool:
        if self.path is None or not self.path.is_file():
            return False
        try:
            model = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return False
        if not isinstance(model, dict) or model.get("schema") != SCHEMA or model.get("schema_hash") != SCHEMA_HASH:
            return False
        self.model, self._cache = model, {}
        return True

    def save(self):
        if self.path is None or self.model is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(self.model), encoding="utf-8")
        tmp.replace(self.path)

    def fit_walk_forward(self, df, vix_bars=None, asset_class="equity", frame="1D", fast=False) -> dict:
        bars = F.to_bars(df)
        if len(bars) < MIN_TRAIN_BARS:
            return {"status": "INSUFFICIENT_DATA", "detail": f"Need {MIN_TRAIN_BARS} bars to train, got {len(bars)}"}
        bad = F.bad_bars(bars)
        if bad:
            return {"status": "INVALID_DATA", "detail": bad}
        try:
            model = train(F.Table(bars, vix_bars, periods_for(asset_class, frame)), fast=fast, seed=self.seed)
        except ValueError as exc:
            return {"status": "INSUFFICIENT_DATA", "detail": str(exc)}
        model["frame"] = frame
        self.model, self._cache = model, {}
        self.save()
        return {"status": "TRAINED", "model_version": model["version"], "purge_gap": PURGE, **model["health"]}

    def _infer(self, bars, vix, periods):
        key = (tuple(bars), tuple(vix), periods, self.model["version"])
        if key in self._cache:
            return self._cache[key]
        t = F.Table(bars, vix, periods, tail=T.PSI_WINDOW)
        i = t.n - 1
        out = None
        if t.rows[i] is not None:
            probs = M.hmm_filter(self.model["hmm"], [o for o in t.obs if o is not None])[-1]
            out = score_at(self.model, t, i, probs)
            out.update(probs=probs, psi=drift_at(self.model, t, i), row=t.rows[i], atr=t.atr[i], close=t.c[i],
                       edge=t.edge[i], parts=t.parts[i], fire=t.fire[i], vol=t.vol20[i])
        if len(self._cache) >= 4:
            self._cache = {}
        self._cache[key] = out
        return out

    def evaluate_symbol(self, symbol, asset_class, bars_df, is_closed_bar=True, breaker_tripped=False, *,
                        vix_bars=None, require_vix=False, quote_age_s=None, in_cash_hours=False,
                        options_read=False, schwab_chain=None, tide_ok=True, risk_ok=True,
                        equity=None, frame="1D", **_ignored) -> AIDeskSignal:
        t0 = time.perf_counter()
        bars = F.to_bars(bars_df)
        sig = AIDeskSignal(str(symbol), str(asset_class), bars[-1].date if bars else None, bool(is_closed_bar))

        def done():
            sig.latency_ms = round((time.perf_counter() - t0) * 1000, 3)
            return sig

        def unread(why, state="UNREAD"):
            sig.reason, sig.model_state, sig.rationale = why, state, [why]
            return done()

        if len(bars) < MIN_BARS:
            return unread(f"Need {MIN_BARS} closed bars, got {len(bars)}")
        bad = F.bad_bars(bars)
        if bad:
            return unread(bad)
        vix = F.vix_series(vix_bars)
        if require_vix or vix_bars is not None:
            vix = [v for v in vix if v[0] <= bars[-1].date[:10]]
            if len(vix) < 2:
                return unread("^VIX is missing")
            if _days_between(vix[-1][0], bars[-1].date) > 5:
                return unread(f"^VIX is stale (last {vix[-1][0]})")
        if in_cash_hours and (quote_age_s is None or not quote_age_s <= 120):
            return unread("Quote is older than 120 seconds during cash hours")
        if options_read or str(asset_class).lower() in ("option", "options"):
            chain = schwab_chain
            if not chain or (isinstance(chain, dict) and not (chain.get("ok", True) and chain.get("contracts"))):
                return unread("Schwab option chain is missing")
        if self.model is None:
            if not self.auto_fit:
                return unread("Model is not trained", "UNTRAINED")
            res = self.fit_walk_forward(bars, vix or None, asset_class, frame)
            if res["status"] != "TRAINED":
                return unread(res["detail"], "UNTRAINED")
        r = self._infer(bars, vix, periods_for(asset_class, frame))
        if r is None:
            return unread("Features are undefined on the latest bar (flat prices or no volume)")

        model, k = self.model, r["k"]
        drift = r["psi"] is not None and r["psi"] > T.PSI_LIMIT
        sig.model_state = "SHADOW_ADVISORY_ONLY" if drift else "READY"
        sig.status = "LOCKED" if is_closed_bar else "FORMING_PREVIEW"
        sig.hmm_regime = r["regime"]
        sig.hmm_probs = {n: round(p * 100, 2) for n, p in zip(M.REGIMES, r["probs"])}
        sig.hmm_transitions = {n: round(p * 100, 2) for n, p in zip(M.REGIMES, model["hmm"]["trans"][k])}
        sig.hmm_bull_prob = sig.hmm_probs[BULL]
        sig.gbm_win_prob = round(r["gbm"], 2)
        sig.meta_confidence = round(r["meta"], 2)
        sig.meta_pass = bool(r["meta_pass"])
        sig.ppo_stop_atr_mult, sig.ppo_target_atr_mult = round(r["stop"], 3), round(r["target"], 3)
        if r["seq"] is not None:
            sig.lstm_seq_score = round(r["seq"] * 100, 2)
            sig.lstm_breakout_prob = round(M.predict(model["lstm"]["calib"], [r["seq"]]) * 100, 2)
        sig.atr, sig.close, sig.coil_ratio = r["atr"], r["close"], round(r["coil"], 4)
        sig.coil_state = F.coil_state(r["coil"])
        sig.expected_move = r["close"] * r["vol"] * math.sqrt(HORIZON)
        sig.edge_score, sig.edge_checks, sig.edge_fire = r["edge"], dict(r["parts"]), bool(r["fire"])
        sig.psi = None if r["psi"] is None else round(r["psi"], 4)
        sig.model_version = model["version"]
        sig.features = {n: round(v, 6) for n, v in zip(F.FEATURES, r["row"])}
        sig.feature_hash = hashlib.sha256(json.dumps([SCHEMA_HASH, sig.bar_date, sig.features], sort_keys=True).encode()).hexdigest()[:16]
        seq_part = 50 + (sig.lstm_seq_score or 0) / 2
        sig.ai_score = round(0.35 * sig.gbm_win_prob + 0.3 * sig.meta_confidence + 0.2 * sig.hmm_bull_prob + 0.15 * seq_part, 2)

        gates = {"hmm": r["regime"] != BEAR, "gbm": r["gbm"] >= GATE, "meta": sig.meta_pass,
                 "edge": sig.edge_fire, "tide": bool(tide_ok), "risk": bool(risk_ok), "breaker": not breaker_tripped}
        sig.rationale = [
            f"HMM {r['regime']} ({r['probs'][k] * 100:.0f}%)",
            f"GBM win probability {r['gbm']:.1f}% (gate {GATE:.0f}%)",
            f"Meta-label {'PASS' if sig.meta_pass else 'BLOCK'} at {r['meta']:.1f}%",
            f"Edge {r['edge']}/7" + (" FIRE" if sig.edge_fire else ""),
        ]
        if drift:
            sig.rationale.append(f"Feature drift PSI {r['psi']:.2f} > {T.PSI_LIMIT}: advisory only")
        if not is_closed_bar:
            sig.meta_pass = sig.edge_fire = False
            sig.reason = "Forming bar preview, NOT locked"
            sig.rationale.insert(0, sig.reason)
            return done()
        sig.gates = gates
        sig.consensus = all(gates.values()) and not drift
        blocked = not (gates["hmm"] and gates["breaker"] and gates["tide"] and gates["risk"]) or drift
        sig.ppo_size_multiplier = 0.0 if blocked else round(r["size"], 3)
        sig.recommended_shares = round(shares_for(equity, r["close"], r["atr"], r["stop"], sig.ppo_size_multiplier), 6)
        failed = [g for g, ok in gates.items() if not ok]
        sig.reason = "Consensus" if sig.consensus else ("Blocked: " + ", ".join(failed) if failed else "Advisory only: feature drift")
        if breaker_tripped:
            sig.rationale.append("Circuit breaker tripped: size 0")
        return done()
