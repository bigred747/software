"""Model implementations for the AI desk engine.

Every model is stored as plain JSON-able dicts and scored in pure Python.
Optional libraries (hmmlearn, LightGBM, XGBoost, scikit-learn, PyTorch) only
do the fitting; their fitted parameters are exported into the same format.
Set PAPER_AI_PURE=1 to force the pure-Python fitters.
"""

from __future__ import annotations

import importlib
import json
import logging
import math
import os
import random
import warnings
from bisect import bisect_left

SEED = 1729
_LIBS: dict = {}
dot = getattr(math, "sumprod", None) or (lambda a, b: sum(map(float.__mul__, a, b)))


def pure() -> bool:
    return os.environ.get("PAPER_AI_PURE", "").strip().lower() in ("1", "true", "yes")


def lib(name: str):
    if pure():
        return None
    if name not in _LIBS:
        try:
            _LIBS[name] = importlib.import_module(name)
        except Exception:
            _LIBS[name] = None
    return _LIBS[name]


def sigmoid(z):
    if z >= 0:
        return 1.0 / (1.0 + math.exp(-min(z, 40.0)))
    e = math.exp(max(z, -40.0))
    return e / (1.0 + e)


def logit(p):
    p = min(1 - 1e-6, max(1e-6, p))
    return math.log(p / (1 - p))


def clamp(x, lo, hi):
    return lo if x < lo else hi if x > hi else x


def mean_std(rows):
    n, k = len(rows), len(rows[0])
    mu = [sum(r[j] for r in rows) / n for j in range(k)]
    sd = [math.sqrt(sum((r[j] - mu[j]) ** 2 for r in rows) / n) for j in range(k)]
    return mu, [s if s > 1e-12 else 1.0 for s in sd]


def scale(row, mu, sd):
    return [clamp((x - m) / s, -5.0, 5.0) for x, m, s in zip(row, mu, sd)]


# ================================================================ HMM
# Observations: [trend t-stat, log annualized vol, log coil].
# trend t-stat = 20-bar log return / (60-bar vol * sqrt 20).
REGIMES = ("BEAR_LIQUIDATION", "HIGH_VOL_CHOP", "BULL_TREND")
_ANCHOR = (-1.3, 0.0, 1.3)
_BAND = ((-2.0, -0.9), (-0.3, 0.3), (0.9, 2.0))
_PRIOR_W = 60.0


def _emission(model, x):
    out = []
    for mu, var, norm in zip(model["mu"], model["var"], model["norm"]):
        z = sum((a - m) ** 2 / s for a, m, s in zip(x, mu, var))
        out.append(norm - 0.5 * z * model["temper"])
    top = max(out)
    return [math.exp(max(-60.0, e - top)) for e in out]


def hmm_step(model, alpha, x):
    t = model["trans"]
    like = _emission(model, x)
    nxt = [(alpha[0] * t[0][j] + alpha[1] * t[1][j] + alpha[2] * t[2][j]) * like[j] for j in range(3)]
    total = sum(nxt) or 1.0
    return [a / total for a in nxt]


def hmm_filter(model, obs):
    """Causal forward filter: state at t depends on obs[..t] only."""
    alpha, out = list(model["start"]), []
    for x in obs:
        alpha = hmm_step(model, alpha, x)
        out.append(alpha)
    return out


def _finish_hmm(mu, var, trans, backend):
    order = sorted(range(3), key=lambda k: mu[k][0])
    mu = [list(mu[k]) for k in order]
    var = [list(var[k]) for k in order]
    trans = [[trans[a][b] for b in order] for a in order]
    temper = 0.35  # overlapping 20-bar windows are not independent evidence
    for k in range(3):
        mu[k][0] = clamp(mu[k][0], *_BAND[k])
        var[k] = [clamp(var[k][0], 0.5, 1.5), max(var[k][1], 0.09), max(var[k][2], 0.04)]
        row = [max(0.0, p) + (8.0 if j == k else 0.5) / 100 for j, p in enumerate(trans[k])]
        row = [0.5 * p / sum(row) + 0.5 * (0.94 if j == k else 0.03) for j, p in enumerate(row)]
        trans[k] = row
    norm = [-0.5 * temper * sum(math.log(s) for s in v) for v in var]
    return {"mu": mu, "var": var, "norm": norm, "trans": trans, "start": [1 / 3] * 3, "temper": temper, "backend": backend}


def _hmm_init(obs):
    lv = sum(x[1] for x in obs) / len(obs)
    mu = [[_ANCHOR[0], lv + 0.2, 0.15], [_ANCHOR[1], lv + 0.1, 0.05], [_ANCHOR[2], lv - 0.1, -0.05]]
    var = [[0.8, 0.15, 0.08] for _ in range(3)]
    trans = [[0.94 if i == j else 0.03 for j in range(3)] for i in range(3)]
    return mu, var, trans


def _hmm_lib(obs, iters):
    mod, np = lib("hmmlearn.hmm"), lib("numpy")
    if mod is None or np is None:
        return None
    mu, var, trans = _hmm_init(obs)
    logging.getLogger("hmmlearn").setLevel(logging.ERROR)
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            g = mod.GaussianHMM(n_components=3, covariance_type="diag", n_iter=iters, init_params="",
                                params="tmc", means_prior=np.array(mu), means_weight=_PRIOR_W,
                                covars_prior=0.1, covars_weight=20.0, min_covar=0.04, random_state=SEED)
            g.startprob_ = np.array([1 / 3] * 3)
            g.transmat_ = np.array(trans)
            g.means_ = np.array(mu)
            g.covars_ = np.array(var)
            g.fit(np.array(obs))
        m2, v2, t2 = g.means_.tolist(), g._covars_.tolist(), g.transmat_.tolist()
        flat = [x for r in m2 + v2 + t2 for x in r]
        if not all(math.isfinite(x) for x in flat):
            return None
        return _finish_hmm(m2, v2, t2, "hmmlearn")
    except Exception:
        return None


def fit_hmm(obs, iters=15):
    fitted = _hmm_lib(obs, iters)
    if fitted:
        return fitted
    mu, var, trans = _hmm_init(obs)
    prior = [list(m) for m in mu]
    n = len(obs)
    temper = 0.35
    for _ in range(iters):
        model = {"mu": mu, "var": var, "temper": temper,
                 "norm": [-0.5 * temper * sum(math.log(s) for s in v) for v in var]}
        like = [_emission(model, x) for x in obs]
        alpha, norm_c = [], []
        prev = [1 / 3] * 3
        for i in range(n):
            a = [(prev[j] if i == 0 else prev[0] * trans[0][j] + prev[1] * trans[1][j] + prev[2] * trans[2][j]) * like[i][j] for j in range(3)]
            s = sum(a) or 1.0
            prev = [x / s for x in a]
            alpha.append(prev)
            norm_c.append(s)
        beta = [1.0, 1.0, 1.0]
        gamma = [None] * n
        counts = [[0.0] * 3 for _ in range(3)]
        gamma[n - 1] = alpha[n - 1]
        for i in range(n - 1, 0, -1):
            nb = [like[i][j] * beta[j] / norm_c[i] for j in range(3)]
            pa = alpha[i - 1]
            beta = [0.0, 0.0, 0.0]
            for a in range(3):
                for b in range(3):
                    f = trans[a][b] * nb[b]
                    counts[a][b] += pa[a] * f
                    beta[a] += f
            g = [pa[a] * beta[a] for a in range(3)]
            s = sum(g) or 1.0
            gamma[i - 1] = [x / s for x in g]
        for k in range(3):
            w = sum(g[k] for g in gamma)
            for d in range(3):
                total = sum(g[k] * x[d] for g, x in zip(gamma, obs))
                m = (total + _PRIOR_W * prior[k][d]) / (w + _PRIOR_W)
                if d == 0:
                    m = clamp(m, *_BAND[k])
                mu[k][d] = m
                ss = sum(g[k] * (x[d] - m) ** 2 for g, x in zip(gamma, obs))
                base = (0.8, 0.15, 0.08)[d]
                var[k][d] = (ss + 20 * base) / (w + 20)
            var[k] = [clamp(var[k][0], 0.5, 1.5), max(var[k][1], 0.09), max(var[k][2], 0.04)]
            row = [counts[k][j] + (20.0 if j == k else 1.0) for j in range(3)]
            trans[k] = [r / sum(row) for r in row]
    return _finish_hmm(mu, var, trans, "pure-python")


# ================================================================ trees
# A tree is a flat list of nodes: [feature, threshold, left, right] or a float leaf.
# x <= threshold goes left.

def tree_value(tree, x):
    node = tree[0]
    while node.__class__ is list:
        node = tree[node[2] if x[node[0]] <= node[1] else node[3]]
    return node


def _bins(X, nbins=12):
    cuts = []
    for j in range(len(X[0])):
        col = sorted(r[j] for r in X)
        n = len(col)
        cand = sorted({col[min(n - 1, (n * q) // nbins)] for q in range(1, nbins)})
        cuts.append([c for c in cand if c < col[-1]])
    B = [[bisect_left(cuts[j], v) for j, v in enumerate(r)] for r in X]
    return cuts, B


def _grow(B, cuts, idx, g, h, depth, feats, leaf, min_leaf, lam, min_gain=0.0):
    tree = [0.0]

    def build(slot, rows, d):
        G = sum(g[i] for i in rows)
        H = sum(h[i] for i in rows)
        tree[slot] = leaf(G, H)
        if d == 0 or len(rows) < 2 * min_leaf:
            return
        parent = G * G / (H + lam)
        best, bj, bb = min_gain, -1, -1
        for j in feats:
            nb = len(cuts[j])
            if not nb:
                continue
            hg, hh, hc = [0.0] * (nb + 1), [0.0] * (nb + 1), [0] * (nb + 1)
            for i in rows:
                b = B[i][j]
                hg[b] += g[i]
                hh[b] += h[i]
                hc[b] += 1
            gl = hl = 0.0
            cl = 0
            for b in range(nb):
                gl += hg[b]
                hl += hh[b]
                cl += hc[b]
                if cl < min_leaf or len(rows) - cl < min_leaf:
                    continue
                gain = gl * gl / (hl + lam) + (G - gl) ** 2 / (H - hl + lam) - parent
                if gain > best:
                    best, bj, bb = gain, j, b
        if bj < 0:
            return
        left = [i for i in rows if B[i][bj] <= bb]
        right = [i for i in rows if B[i][bj] > bb]
        at = len(tree)
        tree[slot] = [bj, cuts[bj][bb], at, at + 1]
        tree.extend([0.0, 0.0])
        build(at, left, d - 1)
        build(at + 1, right, d - 1)

    build(0, idx, depth)
    return tree


def _flatten(root, conv):
    tree = [0.0]

    def put(slot, node):
        item = conv(node)
        if isinstance(item, float):
            tree[slot] = item
            return
        f, t, lft, rgt = item
        at = len(tree)
        tree[slot] = [int(f), float(t), at, at + 1]
        tree.extend([0.0, 0.0])
        put(at, lft)
        put(at + 1, rgt)

    put(0, root)
    return tree


def _lgb_node(n):
    if "leaf_value" in n:
        return float(n["leaf_value"])
    return n["split_feature"], n["threshold"], n["left_child"], n["right_child"]


def _xgb_node(n):
    if "leaf" in n:
        return float(n["leaf"])
    kids = {k["nodeid"]: k for k in n["children"]}
    # xgboost sends x < t left in float32
    return int(n["split"][1:]), math.nextafter(float(n["split_condition"]), -math.inf), kids[n["yes"]], kids[n["no"]]


def _const(y):
    # Laplace-smoothed rate: a window with no wins (or only wins) has nothing to learn.
    return {"kind": "const", "p": (sum(y) + 1.0) / (len(y) + 2.0), "backend": "constant"}


def fit_gbm(X, y, rounds=60, seed=SEED):
    pos = sum(y)
    if pos == 0 or pos == len(y):
        return _const(y)
    lr, depth = 0.05, 2
    min_leaf = max(5, min(25, len(y) // 15))
    lgb, np = lib("lightgbm"), lib("numpy")
    if lgb is not None and np is not None:
        try:
            params = {"objective": "binary", "learning_rate": lr, "max_depth": depth, "num_leaves": 4,
                      "min_data_in_leaf": min_leaf, "min_data_in_bin": 1, "lambda_l2": 5.0,
                      "feature_fraction": 0.7, "bagging_fraction": 0.8, "bagging_freq": 1, "seed": seed,
                      "deterministic": True, "force_row_wise": True, "num_threads": 1, "verbose": -1,
                      "feature_pre_filter": False}
            booster = lgb.train(params, lgb.Dataset(np.array(X), label=np.array(y)), num_boost_round=rounds)
            trees = [_flatten(t["tree_structure"], _lgb_node) for t in booster.dump_model()["tree_info"]]
            return {"kind": "gbm", "base": 0.0, "trees": trees, "backend": "lightgbm"}
        except Exception:
            pass
    xgb = lib("xgboost")
    if xgb is not None and np is not None:
        try:
            base = pos / len(y)
            params = {"objective": "binary:logistic", "eta": lr, "max_depth": depth, "lambda": 5.0,
                      "min_child_weight": max(1.0, min_leaf * base * (1 - base)), "subsample": 0.8,
                      "colsample_bytree": 0.7, "seed": seed, "nthread": 1, "base_score": base,
                      "tree_method": "exact", "verbosity": 0}
            booster = xgb.train(params, xgb.DMatrix(np.array(X), label=np.array(y)), num_boost_round=rounds)
            trees = [_flatten(json.loads(t), _xgb_node) for t in booster.get_dump(dump_format="json")]
            return {"kind": "gbm", "base": logit(base), "trees": trees, "backend": "xgboost"}
        except Exception:
            pass
    rng = random.Random(seed)
    rounds, lr = max(10, rounds // 2), 0.1
    cuts, B = _bins(X, 8)
    base = logit(pos / len(y))
    F = [base] * len(y)
    lam, k = 5.0, len(X[0])
    trees = []
    for _ in range(rounds):
        p = [sigmoid(f) for f in F]
        g = [yi - pi for yi, pi in zip(y, p)]
        h = [pi * (1 - pi) for pi in p]
        idx = [i for i in range(len(y)) if rng.random() < 0.8] or list(range(len(y)))
        feats = rng.sample(range(k), max(1, round(k * 0.7)))
        tree = _grow(B, cuts, idx, g, h, depth, feats, lambda G, H: lr * G / (H + lam), min_leaf, lam)
        trees.append(tree)
        for i in range(len(y)):
            F[i] += tree_value(tree, X[i])
    return {"kind": "gbm", "base": base, "trees": trees, "backend": "pure-python"}


def _sk_tree(est):
    t = est.tree_
    val = t.value[:, 0, :]
    val = (val[:, 1] / val.sum(axis=1)).tolist()
    return [float(val[i]) if lft < 0 else [int(f), float(th), int(lft), int(rgt)]
            for i, (f, th, lft, rgt) in enumerate(zip(t.feature.tolist(), t.threshold.tolist(),
                                                     t.children_left.tolist(), t.children_right.tolist()))]


def fit_rf(X, y, trees=40, seed=SEED):
    pos = sum(y)
    if pos == 0 or pos == len(y):
        return _const(y)
    min_leaf = max(3, min(15, len(y) // 20))
    sk = lib("sklearn.ensemble")
    if sk is not None:
        try:
            rf = sk.RandomForestClassifier(n_estimators=trees, max_depth=4, min_samples_leaf=min_leaf,
                                           max_features="sqrt", random_state=seed, n_jobs=1).fit(X, y)
            return {"kind": "rf", "trees": [_sk_tree(e) for e in rf.estimators_], "backend": "sklearn"}
        except Exception:
            pass
    rng = random.Random(seed)
    cuts, B = _bins(X)
    n, k = len(y), len(X[0])
    ones = [1.0] * n
    out = []
    for _ in range(max(8, trees // 2)):
        idx = [rng.randrange(n) for _ in range(n)]
        feats = rng.sample(range(k), max(1, round(math.sqrt(k)) + 1))
        out.append(_grow(B, cuts, idx, y, ones, 4, feats, lambda G, H: G / H, min_leaf, 1e-9, 1e-9))
    return {"kind": "rf", "trees": out, "backend": "pure-python"}


def fit_lr(X, y, l2=0.1, iters=60):
    pos = sum(y)
    if pos == 0 or pos == len(y):
        return _const(y)
    mu, sd = mean_std(X)
    Z = [scale(r, mu, sd) for r in X]
    sk = lib("sklearn.linear_model")
    if sk is not None:
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", FutureWarning)
                m = sk.LogisticRegression(C=1.0 / (l2 * len(y)), max_iter=500).fit(Z, y)
            return {"kind": "lr", "mu": mu, "sd": sd, "w": m.coef_[0].tolist(), "b": float(m.intercept_[0]), "backend": "sklearn"}
        except Exception:
            pass
    n, k = len(y), len(mu)
    w, b = [0.0] * k, logit(pos / n)
    cols = list(zip(*Z))
    for _ in range(iters):
        err = [sigmoid(b + dot(w, r)) - t for r, t in zip(Z, y)]
        b -= 2.0 * sum(err) / n
        w = [w[j] - 2.0 * (dot(err, cols[j]) / n + l2 * w[j]) for j in range(k)]
    return {"kind": "lr", "mu": mu, "sd": sd, "w": w, "b": b, "backend": "pure-python"}


def predict(model, x):
    kind = model["kind"]
    if kind == "const":
        return model["p"]
    if kind == "gbm":
        return sigmoid(model["base"] + sum(tree_value(t, x) for t in model["trees"]))
    if kind == "rf":
        return sum(tree_value(t, x) for t in model["trees"]) / len(model["trees"])
    if kind == "lr":
        return sigmoid(model["b"] + dot(model["w"], scale(x, model["mu"], model["sd"])))
    if kind == "stack":
        return predict(model["top"], [predict(model["rf"], x), predict(model["lr"], x)])
    if kind == "subset":
        return predict(model["inner"], [x[j] for j in model["cols"]])
    raise ValueError(kind)


def backend_of(model):
    return model["inner"]["backend"] if model["kind"] == "subset" else model["backend"]


def logloss(y, p):
    return -sum(math.log(clamp(q if t else 1 - q, 1e-6, 1)) for t, q in zip(y, p)) / len(y)


def auc(y, p):
    pos = sum(y)
    neg = len(y) - pos
    if not pos or not neg:
        return None
    order = sorted(range(len(y)), key=lambda i: p[i])
    rank_sum, i = 0.0, 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and p[order[j + 1]] == p[order[i]]:
            j += 1
        rank_sum += (i + j + 2) / 2 * sum(y[order[k]] for k in range(i, j + 1))
        i = j + 1
    return (rank_sum - pos * (pos + 1) / 2) / (pos * neg)


# ================================================================ LSTM

SEQ_LEN = 15


def _rand_mat(rng, rows, cols, s):
    return [[rng.uniform(-s, s) for _ in range(cols)] for _ in range(rows)]


def _new_layer(rng, n_in, H):
    s = 1 / math.sqrt(H)
    return {"W": _rand_mat(rng, 4 * H, n_in + H, s), "b": [rng.uniform(-s, s) for _ in range(4 * H)]}


def _cell(layer, x, h, c):
    H = len(h)
    z = x + h
    a = [b + dot(w, z) for w, b in zip(layer["W"], layer["b"])]
    i = [sigmoid(v) for v in a[:H]]
    f = [sigmoid(v) for v in a[H:2 * H]]
    g = [math.tanh(v) for v in a[2 * H:3 * H]]
    o = [sigmoid(v) for v in a[3 * H:]]
    c2 = [f[k] * c[k] + i[k] * g[k] for k in range(H)]
    tc = [math.tanh(v) for v in c2]
    h2 = [o[k] * tc[k] for k in range(H)]
    return h2, c2, (z, c, i, f, g, o, tc)


def lstm_forward(model, seq, keep=False):
    H = model["hidden"]
    x_seq, caches = seq, []
    for layer in model["layers"]:
        h = c = [0.0] * H
        out, cache = [], []
        for x in x_seq:
            h, c, cc = _cell(layer, x, h, c)
            out.append(h)
            cache.append(cc)
        caches.append(cache)
        x_seq = out
    y = math.tanh(model["hb"] + sum(w * v for w, v in zip(model["hw"], x_seq[-1])))
    return (y, x_seq[-1], caches) if keep else y


def lstm_score(model, seq):
    return lstm_forward(model, [scale(r, model["mu"], model["sd"]) for r in seq])


def _lstm_torch(Z, Y, H, epochs, seed):
    torch = lib("torch")
    if torch is None:
        return None
    try:
        torch.set_num_threads(1)
        with torch.random.fork_rng():
            torch.manual_seed(seed)
            net = torch.nn.LSTM(len(Z[0][0]), H, num_layers=2, batch_first=True)
            head = torch.nn.Linear(H, 1)
            params = list(net.parameters()) + list(head.parameters())
            opt = torch.optim.Adam(params, lr=0.01, weight_decay=1e-3)
            xs, ys = torch.tensor(Z, dtype=torch.float32), torch.tensor(Y, dtype=torch.float32)
            gen = torch.Generator().manual_seed(seed)
            for _ in range(epochs):
                for idx in torch.randperm(len(Z), generator=gen).split(32):
                    opt.zero_grad()
                    out, _ = net(xs[idx])
                    loss = ((torch.tanh(head(out[:, -1, 0:]).squeeze(-1)) - ys[idx]) ** 2).mean()
                    loss.backward()
                    torch.nn.utils.clip_grad_norm_(params, 1.0)
                    opt.step()
        layers = []
        for k in range(2):
            wi, wh = getattr(net, f"weight_ih_l{k}").tolist(), getattr(net, f"weight_hh_l{k}").tolist()
            bi, bh = getattr(net, f"bias_ih_l{k}").tolist(), getattr(net, f"bias_hh_l{k}").tolist()
            layers.append({"W": [a + b for a, b in zip(wi, wh)], "b": [a + b for a, b in zip(bi, bh)]})
        return {"hidden": H, "layers": layers, "hw": head.weight[0].tolist(), "hb": float(head.bias[0].item()), "backend": "torch"}
    except Exception:
        return None


def fit_lstm(seqs, targets, epochs=6, max_samples=160, seed=SEED, hidden=None):
    flat = [r for s in seqs for r in s[-1:]]
    mu, sd = mean_std(flat)
    step = max(1, math.ceil(len(seqs) / max_samples))
    Z = [[scale(r, mu, sd) for r in s] for s in seqs[::-1][::step][::-1]]
    Y = list(targets[::-1][::step][::-1])
    model = _lstm_torch(Z, Y, hidden or 8, epochs * 2, seed)
    if model is None:
        keep = max(1, math.ceil(len(Z) / 64))
        model = _lstm_pure(Z[::-1][::keep][::-1], Y[::-1][::keep][::-1], hidden or 4, min(epochs, 4), seed)
    model.update(mu=mu, sd=sd)
    return model


def _lstm_pure(Z, Y, H, epochs, seed):
    """Two stacked LSTM layers trained by backpropagation through time with Adam."""
    rng = random.Random(seed)
    layers = [_new_layer(rng, len(Z[0][0]), H), _new_layer(rng, H, H)]
    model = {"hidden": H, "layers": layers, "hw": [rng.uniform(-0.3, 0.3) for _ in range(H)], "hb": 0.0, "backend": "pure-python"}
    params = [w for L in layers for w in L["W"]] + [L["b"] for L in layers] + [model["hw"], [0.0]]
    m1 = [[0.0] * len(p) for p in params]
    m2 = [[0.0] * len(p) for p in params]
    order = list(range(len(Z)))
    t = 0
    for _ in range(epochs):
        rng.shuffle(order)
        for start in range(0, len(order), 16):
            batch = order[start:start + 16]
            grads = [[[0.0] * len(w) for w in L["W"]] for L in layers]
            gb = [[0.0] * (4 * H) for _ in layers]
            ghw, ghb = [0.0] * H, 0.0
            for s in batch:
                y, top, caches = lstm_forward(model, Z[s], keep=True)
                d = 2 * (y - Y[s]) * (1 - y * y)
                ghb += d
                for k in range(H):
                    ghw[k] += d * top[k]
                up = [[0.0] * H for _ in Z[s]]
                up[-1] = [d * w for w in model["hw"]]
                for li in (1, 0):
                    W, gW, g_b = layers[li]["W"], grads[li], gb[li]
                    n_in = len(W[0]) - H
                    dh, dc = [0.0] * H, [0.0] * H
                    down = [None] * len(Z[s])
                    for tt in range(len(Z[s]) - 1, -1, -1):
                        z, cprev, i, f, g, o, tc = caches[li][tt]
                        da = [0.0] * (4 * H)
                        for k in range(H):
                            dhk = dh[k] + up[tt][k]
                            dck = dc[k] + dhk * o[k] * (1 - tc[k] * tc[k])
                            da[k] = dck * g[k] * i[k] * (1 - i[k])
                            da[H + k] = dck * cprev[k] * f[k] * (1 - f[k])
                            da[2 * H + k] = dck * i[k] * (1 - g[k] * g[k])
                            da[3 * H + k] = dhk * tc[k] * o[k] * (1 - o[k])
                            dc[k] = dck * f[k]
                        lo = 0 if li == 1 else n_in
                        dz = [0.0] * (len(z) - lo)
                        for r in range(4 * H):
                            dr = da[r]
                            g_b[r] += dr
                            gW[r] = [gv + dr * zv for gv, zv in zip(gW[r], z)]
                            dz = [a + dr * w for a, w in zip(dz, W[r][lo:])]
                        if li == 1:
                            down[tt], dh = dz[:n_in], dz[n_in:]
                        else:
                            dh = dz
                    up = down
            flat = grads[0] + grads[1] + gb + [ghw, [ghb]]
            norm = math.sqrt(sum(v * v for row in flat for v in row)) / len(batch)
            sc = (1 / len(batch)) * min(1.0, 1.0 / (norm or 1.0))
            t += 1
            c1, c2 = 1 - 0.9 ** t, 1 - 0.999 ** t
            for p, gr, a, b in zip(params, flat, m1, m2):
                for k in range(len(p)):
                    gv = gr[k] * sc
                    a[k] = 0.9 * a[k] + 0.1 * gv
                    b[k] = 0.999 * b[k] + 0.001 * gv * gv
                    p[k] -= 0.01 * (a[k] / c1) / (math.sqrt(b[k] / c2) + 1e-8) + 1e-4 * p[k]
            model["hb"] = params[-1][0]
    return model


# ================================================================ PPO
# One categorical head per action dimension; each action is a fraction in [0, 1].
PPO_LEVELS = (0.0, 0.5, 1.0)


def _softmax(z):
    top = max(z)
    e = [math.exp(v - top) for v in z]
    s = sum(e)
    return [v / s for v in e]


def ppo_probs(model, state):
    return [_softmax([sum(w * s for w, s in zip(row, state)) for row in head]) for head in model["heads"]]


def ppo_act(model, state):
    """Expected action fraction per head under the learned policy."""
    return [sum(p * a for p, a in zip(probs, PPO_LEVELS)) for probs in ppo_probs(model, state)]


def fit_ppo(states, reward, heads=3, iters=12, clip=0.2, gamma=0.0, lam=0.95, seed=SEED, batch=96):
    """Clipped-surrogate PPO with a linear critic and GAE advantages.

    reward(i, actions) -> float. Each historical setup is an independent
    one-step episode, so gamma defaults to 0.
    """
    rng = random.Random(seed)
    dim = len(states[0])
    model = {"heads": [[[0.0] * dim for _ in PPO_LEVELS] for _ in range(heads)], "critic": [0.0] * dim, "backend": "pure-python"}
    critic = model["critic"]
    for _ in range(iters):
        idx = sorted(rng.sample(range(len(states)), min(batch, len(states))))
        roll = []
        for i in idx:
            s = states[i]
            probs = ppo_probs(model, s)
            acts = [rng.choices(range(3), weights=p)[0] for p in probs]
            r = reward(i, [PPO_LEVELS[a] for a in acts])
            roll.append((s, acts, [p[a] for p, a in zip(probs, acts)], r, sum(w * x for w, x in zip(critic, s))))
        adv, gae, nxt = [0.0] * len(roll), 0.0, 0.0
        for t in range(len(roll) - 1, -1, -1):
            delta = roll[t][3] + gamma * nxt - roll[t][4]
            gae = delta + gamma * lam * gae
            adv[t], nxt = gae, roll[t][4]
        mean = sum(adv) / len(adv)
        sd = math.sqrt(sum((a - mean) ** 2 for a in adv) / len(adv)) or 1.0
        for _epoch in range(4):
            grad = [[[0.0] * dim for _ in PPO_LEVELS] for _ in range(heads)]
            for (s, acts, old, r, v), a_raw in zip(roll, adv):
                A = (a_raw - mean) / sd
                err = clamp(r - sum(w * x for w, x in zip(critic, s)), -3, 3)
                for k in range(dim):
                    critic[k] += 0.02 * err * s[k]
                for hd, probs in enumerate(ppo_probs(model, s)):
                    a = acts[hd]
                    ratio = probs[a] / old[hd]
                    if (A > 0 and ratio > 1 + clip) or (A < 0 and ratio < 1 - clip):
                        continue  # clipped branch of the surrogate has zero gradient
                    coef = A * ratio
                    for j in range(3):
                        gj = coef * ((1.0 if j == a else 0.0) - probs[j]) + 0.01 * (1 / 3 - probs[j])
                        row = grad[hd][j]
                        for k in range(dim):
                            row[k] += gj * s[k]
            for hd in range(heads):
                for j in range(3):
                    for k in range(dim):
                        model["heads"][hd][j][k] += 0.3 * grad[hd][j][k] / len(roll)
    return model
