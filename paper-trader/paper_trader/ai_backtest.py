"""Walk-forward comparison of the desk's baseline rules and the AI filter.

Units in reports: win_rate and max_dd in percent, net_pnl in dollars,
sharpe annualized from daily equity changes, latency_ms per decision.
"""

from __future__ import annotations

import argparse
import json
import math
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from paper_trader import ai_engine as E
from paper_trader import ai_features as F
from paper_trader import ai_models as M
from paper_trader import ai_telemetry as T
from paper_trader.backtest import max_drawdown, present, run_backtest
from paper_trader.indicators import rsi, sma, squeeze_marks
from paper_trader.model import Bar, Params, validate_bars

RETRAIN_EVERY = 20
TRAIN_WINDOW = 750
SLIP = 0.0005
FEE = 0.0005
XRP_PRESET = ("XRP-USD", "2025-01-01", "2026-12-01")
SAVED_REPORT = Path(__file__).resolve().parents[1] / "docs" / "ai_audit_xrp_usd.json"

MODES = (
    ("baseline", "Baseline (desk rules)", {}),
    ("ai", "AI filter + PPO exits", {"ai": True, "timeout": True}),
    ("ai_relaxed", "AI without the 58% GBM gate (study only)", {"ai": True, "timeout": True, "no_gbm": True}),
    ("trend", "Trend filter (above 50 & 200 MA)", {"trend": True}),
    ("atr_stop", "ATR stop (2x)", {"atr_stop": True}),
    ("trailing", "Trailing stop after +5%", {"trail": True}),
    ("timeout", "5-bar stagnant timeout", {"timeout": True}),
    ("combined", "Combined rules", {"trend": True, "atr_stop": True, "trail": True, "timeout": True}),
)


def fetch_history(symbol: str, start: str, end: str) -> list[Bar]:
    """Daily Yahoo bars from well before `start` through `end`."""
    from paper_trader import quotes

    years = (date.today() - date.fromisoformat(start)).days / 365.25 + 4
    span = "5y" if years <= 5 else "10y" if years <= 10 else "max"
    yahoo = symbol if symbol.startswith("^") else quotes.yahoo_symbol(symbol)
    try:
        bars, _ = quotes.parse_chart(quotes._request(yahoo, "1d", span, False), intraday=False)
    except ValueError:
        if symbol.startswith("^"):
            raise
        bars = []
    if not bars and not symbol.startswith("^"):
        bars = quotes.load_bars(symbol)  # markets such as MCL build daily bars from hourly ones
    return [b for b in bars if b.date <= end]


def _signals(t: F.Table, p: Params):
    fast, slow = sma(t.c, p.fast), sma(t.c, p.slow)
    r = rsi(t.c, p.rsi_period)
    sb, ss, _ = squeeze_marks(t.h, t.l, t.c)
    buy, sell = [None] * t.n, [None] * t.n
    for i in range(1, t.n):
        if None not in (fast[i - 1], slow[i - 1]):
            if fast[i - 1] <= slow[i - 1] and fast[i] > slow[i] and not (r[i] is not None and r[i] >= p.rsi_buy_max):
                buy[i] = "signal"
            if (fast[i - 1] >= slow[i - 1] and fast[i] < slow[i]) or (r[i] is not None and r[i] >= p.rsi_sell_min):
                sell[i] = "signal"
        if i in sb:
            buy[i] = "squeeze"
        elif i in ss:
            sell[i] = "squeeze"
    return buy, sell


def walk_forward(bars, first, vix=None, asset_class="equity", window=TRAIN_WINDOW, every=RETRAIN_EVERY,
                 progress=None, need=None, trainer=None):
    """Out-of-sample reads for bars[first:].

    At refit point r the model sees bars[r-window:r]. Its labels end by r-1,
    which leaves a 10-bar purge between the last training row and r.
    """
    trainer = trainer or (lambda t: E.train(t, fast=True, with_lstm=False))
    periods = E.periods_for(asset_class)
    reads, fits = {}, []
    for r in range(first, len(bars), every):
        stop = min(len(bars), r + every)
        if progress:
            progress((r - first) / max(1, len(bars) - first))
        if need is not None and not any(need[i] for i in range(r, stop)):
            continue
        lo = max(0, r - window)
        if r - lo < E.MIN_TRAIN_BARS:
            continue
        try:
            model = trainer(F.Table(bars[lo:r], vix, periods))
        except ValueError:
            continue
        fits.append({"train_start": bars[lo].date, "train_end": bars[r - 1].date, "apply_from": bars[r].date,
                     "backends": model.get("health", {}).get("backends", {}),
                     "base_rate": model.get("health", {}).get("base_rate"), "wf_auc": model.get("health", {}).get("wf_auc")})
        t = F.Table(bars[lo:stop], vix, periods)
        alpha = list(model["hmm"]["start"])
        for j in range(t.n):
            if t.obs[j] is None:
                continue
            t0 = time.perf_counter()
            alpha = M.hmm_step(model["hmm"], alpha, t.obs[j])
            if lo + j >= r:
                s = E.score_at(model, t, j, alpha, with_lstm=False)
                s["psi"] = E.drift_at(model, t, j)
                s["ms"] = (time.perf_counter() - t0) * 1000
                s["atr"] = t.atr[j]
                reads[lo + j] = s
    return reads, fits


def _metrics(trades, curve, cash, periods):
    values = [cash] + [v for _, v in curve]
    wins = [x["pnl"] for x in trades if x["pnl"] > 0]
    loss = -sum(x["pnl"] for x in trades if x["pnl"] < 0)
    rets = [b / a - 1 for a, b in zip(values, values[1:]) if a > 0]
    sharpe = 0.0
    if len(rets) > 1:
        m = sum(rets) / len(rets)
        sd = math.sqrt(sum((x - m) ** 2 for x in rets) / (len(rets) - 1))
        sharpe = m / sd * math.sqrt(periods) if sd > 0 else 0.0
    return {"trades": len(trades), "win_rate": round(100 * len(wins) / len(trades), 2) if trades else 0.0,
            "net_pnl": round(values[-1] - cash, 2), "max_dd": round(100 * max_drawdown(values), 2),
            "profit_factor": round(sum(wins) / loss, 3) if loss > 0 else None, "sharpe": round(sharpe, 3)}


def simulate(t, first, rules, buy, sell, reads, p: Params, slip=SLIP, fee=FEE):
    s50, s200 = sma(t.c, 50), sma(t.c, 200)
    cash, pos, pending = p.cash, None, None
    trades, curve, blocked = [], [], {}
    counts = {"hmm": 0, "gbm": 0, "meta": 0, "other": 0}
    lat = []
    for i in range(first, t.n):
        o, h, l, c, d = t.o[i], t.h[i], t.l[i], t.c[i], t.dates[i]

        def close(px, why):
            nonlocal cash, pos
            fill = px * (1 - slip)
            got = pos["qty"] * fill * (1 - fee)
            cash += got
            trades.append({"entry_date": pos["date"], "exit_date": d, "entry": pos["entry"], "exit": fill,
                           "pnl": got - pos["cost"], "reason": why, "signal_index": pos["sig"]})
            pos = None

        if pending and pending[0] == "buy" and pos is None:
            _, sig, why, rd = pending
            fill = o * (1 + slip)
            atr = t.atr[sig]
            if rd:
                size = rd["size"] if not rules.get("no_gbm") or rd["size"] > 0 else (0.75 if rd["regime"] == E.BULL else 0.35)
                qty = E.shares_for(cash, fill * (1 + fee), atr, rd["stop"], size)
                stop, target = fill - rd["stop"] * atr, fill + rd["target"] * atr
            else:
                qty = E.shares_for(cash, fill, atr, 1.5, 1.0)
                qty = min(qty, cash * 0.18 / (fill * (1 + fee)))
                stop = fill - 2.0 * atr if rules.get("atr_stop") else fill * (1 - p.stop_pct / 100)
                target = None
            cost = qty * fill * (1 + fee)
            cash -= cost
            pos = {"qty": qty, "entry": fill, "cost": cost, "date": d, "at": i, "sig": sig, "why": why,
                   "stop": stop, "target": target, "atr": atr, "peak": fill, "trailed": False}
        elif pending and pending[0] == "sell" and pos is not None:
            close(o, pending[2])
        pending = None

        if pos is not None:
            if l <= pos["stop"]:
                close(min(o, pos["stop"]), "trailing" if pos["trailed"] else "stop")
            elif pos["target"] is not None and h >= pos["target"]:
                close(max(o, pos["target"]), "target")
            elif rules.get("trail"):
                pos["peak"] = max(pos["peak"], c)
                if pos["peak"] >= pos["entry"] * 1.05:
                    lift = pos["peak"] - 2.0 * t.atr[i]
                    if lift > pos["stop"]:
                        pos["stop"], pos["trailed"] = lift, True

        if pos is not None:
            if sell[i]:
                pending = ("sell", i, sell[i], None)
            elif rules.get("timeout") and i - pos["at"] + 1 >= 5 and c - pos["entry"] < 0.5 * pos["atr"]:
                if not rules.get("ai") or pos["why"] == "squeeze":
                    pending = ("sell", i, "timeout", None)
        elif buy[i]:
            t0 = time.perf_counter()
            ok, rd = True, None
            if rules.get("trend"):
                ok = s200[i] is not None and c > s50[i] and c > s200[i]
                if not ok:
                    blocked[i] = "trend"
            if rules.get("ai"):
                rd = reads.get(i)
                why = None
                if rd is None:
                    why = "other"
                elif rd["regime"] == E.BEAR:
                    why = "hmm"
                elif rd["gbm"] < E.GATE and not rules.get("no_gbm"):
                    why = "gbm"
                elif not rd["meta_pass"]:
                    why = "meta"
                elif rd.get("psi") is not None and rd["psi"] > T.PSI_LIMIT:
                    why = "other"
                if rd is not None:
                    lat.append(rd["ms"])
                if why:
                    counts[why] += 1
                    blocked[i] = why
                    ok = False
            else:
                lat.append((time.perf_counter() - t0) * 1000)
            if ok:
                pending = ("buy", i, buy[i], rd)
        curve.append([d, round(cash + (pos["qty"] * c if pos else 0.0), 4)])
    return {"trades": trades, "curve": curve, "blocked": blocked, "counts": counts,
            "latency": sum(lat) / len(lat) if lat else 0.0, "open": pos is not None}


def run_walkforward(bars, symbol="XRP-USD", start=None, end=None, vix_bars=None, asset_class=None,
                    progress=None, cash=10_000.0, window=TRAIN_WINDOW, every=RETRAIN_EVERY, trainer=None) -> dict:
    bars = [b for b in F.to_bars(bars) if end is None or b.date <= end]
    validate_bars(bars)
    asset_class = asset_class or ("crypto" if symbol.upper().endswith("-USD") else "equity")
    if start is None:
        first = min(len(bars) - 1, max(E.MIN_TRAIN_BARS, len(bars) - 500))
    else:
        first = next((i for i, b in enumerate(bars) if b.date >= start), len(bars))
    if len(bars) - first < 2:
        raise ValueError("No bars in that date range")
    p = Params(cash=cash)
    vix = F.vix_series(vix_bars)
    t = F.Table(bars, vix, E.periods_for(asset_class))
    first = max(first, F.WARMUP)
    buy, sell = _signals(t, p)
    t0 = time.perf_counter()
    reads, fits = walk_forward(bars, first, vix, asset_class, window, every,
                               (lambda x: progress(x * 0.95)) if progress else None, need=buy, trainer=trainer)
    periods = 365 if asset_class == "crypto" else 252
    modes, base_losses = [], set()
    for mid, label, rules in MODES:
        sim = simulate(t, first, rules, buy, sell, reads, p)
        if mid == "baseline":
            base_losses = {x["signal_index"] for x in sim["trades"] if x["pnl"] < 0}
        row = {"id": mid, "label": label, **_metrics(sim["trades"], sim["curve"], cash, periods),
               "latency_ms": round(sim["latency"], 4),
               "losses_prevented": sum(1 for i in sim["blocked"] if i in base_losses),
               "blocked_hmm": sim["counts"]["hmm"], "blocked_gbm": sim["counts"]["gbm"],
               "blocked_meta": sim["counts"]["meta"], "blocked_other": sim["counts"]["other"],
               "blocked_total": len(sim["blocked"]), "open_at_end": sim["open"], "curve": sim["curve"],
               "trade_list": [{k: (round(v, 6) if isinstance(v, float) else v) for k, v in x.items() if k != "signal_index"}
                              for x in sim["trades"]]}
        modes.append(row)

    window_bars = bars[first:]
    orig = present(run_backtest(window_bars, p), symbol, len(window_bars), p, len(window_bars))
    original = {"id": "original", "label": "Original run_backtest (exact)",
                **_metrics([{"pnl": x["pnl"]} for x in orig["trades"]],
                           [[x["date"], x["equity"]] for x in orig["equity_curve"]], cash, periods),
                "latency_ms": None, "losses_prevented": 0, "blocked_hmm": 0, "blocked_gbm": 0, "blocked_meta": 0,
                "curve": [[x["date"], round(x["equity"], 4)] for x in orig["equity_curve"]],
                "trade_list": [{"entry_date": x["entry_date"], "exit_date": x["exit_date"], "entry": x["entry_price"],
                                "exit": x["exit_price"], "pnl": round(x["pnl"], 6), "reason": x["reason"]} for x in orig["trades"]],
                "return_pct": orig["return_pct"], "params": orig["params"]}
    modes.insert(0, original)

    gbms = [reads[i]["gbm"] for i in reads if buy[i]]
    hold = (window_bars[-1].close / window_bars[0].open - 1) * 100
    notes = [
        f"{len(window_bars)} bars tested, {first} earlier bars available for training. Starting cash ${cash:,.0f}. Buy and hold over the window: {hold:+.1f}%.",
        f"AI retrains every {every} bars on up to {window} prior bars with a {E.PURGE}-bar purge gap. {len(fits)} refits ran (only for blocks containing an entry signal). The LSTM is not part of the entry gate and is skipped here.",
        "All modes except 'original' fill at the next open with 5 bps slippage and 5 bps fee per side, risk 1% of equity per ATR stop, capped at 18% notional.",
        "Baseline uses the rules in paper_trader/backtest.py: SMA 10/30 cross (RSI below 70) or squeeze release to enter; 8% stop, cross down, RSI 75, or squeeze exit. That code has no 15-bar squeeze timeout.",
        "'original' is the untouched run_backtest on the window alone: no slippage, no pre-window warmup, and it checks the entry bar's own range for sizing.",
        "AI mode filters the same entries by HMM not bear, GBM >= 58, meta PASS and PSI <= 0.25, then uses PPO size, stop and target plus the baseline exits. Each block is counted once, at the first failing gate.",
        "The study-only AI row drops the 58% GBM gate and keeps the HMM, meta and drift gates. The live desk keeps the 58% gate.",
        "Stagnant timeout: after 5 bars, exit at the next open if the gain is under 0.5 ATR. In AI mode it applies to squeeze entries only.",
        "Variants: trend needs close above SMA 50 and 200; ATR stop is 2x ATR; trailing stop follows 2x ATR below the highest close once up 5%. Thresholds were fixed in advance.",
        "If a stop and target fall in the same bar, the stop is assumed first. Open positions at the end are marked to market in net_pnl.",
        "losses_prevented counts blocked signals that were losing trades in the baseline.",
        "win_rate and max_dd are in percent; net_pnl is in dollars.",
        (f"GBM probability on {len(gbms)} entry signals: max {max(gbms):.1f}%, median {sorted(gbms)[len(gbms) // 2]:.1f}%." if gbms else "No entry signal had an AI read."),
    ]
    rates = [f["base_rate"] for f in fits if f.get("base_rate") is not None]
    aucs = [f["wf_auc"] for f in fits if f.get("wf_auc") is not None]
    if rates:
        notes.append(f"Training base rate for +3 ATR before -1.5 ATR within 10 bars averaged {100 * sum(rates) / len(rates):.1f}%. "
                     "Probabilities are not reweighted, so the 58% gate is far above that rate."
                     + (f" Mean walk-forward AUC {sum(aucs) / len(aucs):.3f} (0.5 is chance)." if aucs else ""))
    if not vix:
        notes.append("No ^VIX history was supplied, so the Edge VIX check stayed off.")
    if progress:
        progress(1.0)
    return {"symbol": symbol, "start": window_bars[0].date, "end": window_bars[-1].date,
            "generated_at": datetime.now(timezone.utc).isoformat(), "notes": notes, "modes": modes,
            "original": {k: v for k, v in original.items() if k not in ("curve", "trade_list")},
            "buy_hold_pct": round(hold, 2), "refits": fits, "runtime_s": round(time.perf_counter() - t0, 1)}


def run_for_symbol(symbol, start=None, end=None, progress=None):
    end = end or (date.today() - timedelta(days=1)).isoformat()
    start = start or (date.fromisoformat(end) - timedelta(days=730)).isoformat()
    bars = fetch_history(symbol, start, end)
    try:
        vix = fetch_history("^VIX", start, end)
    except ValueError:
        vix = []
    return run_walkforward(bars, symbol, start, end, vix, progress=progress)


def load_saved():
    return json.loads(SAVED_REPORT.read_text(encoding="utf-8"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--symbol", default=XRP_PRESET[0])
    ap.add_argument("--start", default=XRP_PRESET[1])
    ap.add_argument("--end", default=XRP_PRESET[2])
    ap.add_argument("--out", default=str(SAVED_REPORT))
    a = ap.parse_args()
    rep = run_for_symbol(a.symbol, a.start, a.end)
    Path(a.out).write_text(json.dumps(rep, separators=(",", ":")), encoding="utf-8")
    for m in rep["modes"]:
        print({k: v for k, v in m.items() if k not in ("curve", "trade_list", "params")})
    print("\n".join(rep["notes"]), rep["runtime_s"])


if __name__ == "__main__":
    main()
