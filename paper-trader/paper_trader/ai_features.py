"""Causal desk features for the AI engine.

Every value at index i uses bars[0..i] only. The math is ported from
web/frames.js (Edge, TMO, CCI, Desk Waves, desk internals, Big Print, Tide),
web/range_print_engine.js, web/volume_spike_engine.js and indicators.py.

Warmup: feature rows start at bar 30. Before 60 returns exist, the 60-bar
volatility uses every return seen so far, and CCI 50 uses the bars available.
EMA 200 is seeded on the first close, exactly as frames.js ema() does.
"""

from __future__ import annotations

import bisect
import math
from datetime import date

from paper_trader.indicators import rsi as rsi_series, sma, squeeze
from paper_trader.model import Bar

WARMUP = 30
EDGE_WARM = 50
EDGE_SCORE = 7
EDGE_TRAIL = 2.5

FEATURES = (
    "edge_score", "range_used", "range_coil", "range_score",
    "squeeze_level", "squeeze_dots", "squeeze_mom",
    "rvol", "volume_z", "cvd_slope",
    "dist_ema8", "dist_ema21", "dist_ema50", "dist_ema200",
    "rsi14", "macd_hist", "internals", "big_print", "iceberg_proxy",
)
SEQ_FEATURES = ("ret_1", "ret_5", "atr_pct", "dist_ema21", "rvol", "squeeze_on", "volume_z", "cvd_slope")

SCORECARD_INDEXES = ("SPY", "QQQ", "IWM", "DIA", "ES", "NQ")
SCORECARD_SECTORS = ("XLK", "SMH", "XLF", "XLE", "XLV", "XLI", "XLY", "XLP", "XLU", "XLB")


# ---------------------------------------------------------------- input

def _label(value) -> str:
    text = str(value)
    if len(text) >= 19 and text[10] in " T":
        clock = text[11:16]
        return text[:10] if text[11:19] == "00:00:00" else f"{text[:10]} {clock}"
    return text


def _num(value) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return float("nan")


def to_bars(data) -> list[Bar]:
    """Accept a pandas DataFrame, a list of dicts, or a list of Bar. Never fills gaps."""
    if data is None:
        return []
    if hasattr(data, "columns") and hasattr(data, "index"):
        cols = {str(c).lower(): c for c in data.columns}
        n = len(data)
        series = [data[cols[k]].tolist() if k in cols else [float("nan")] * n
                  for k in ("open", "high", "low", "close", "volume")]
        key = next((cols[k] for k in ("date", "datetime", "timestamp", "time") if k in cols), None)
        labels = data[key].tolist() if key is not None else data.index.tolist()
        return [Bar(_label(labels[i]), *(_num(s[i]) for s in series)) for i in range(n)]
    out = []
    for row in data:
        if isinstance(row, Bar):
            out.append(row)
        elif isinstance(row, dict):
            low = row if "close" in row else {str(k).lower(): v for k, v in row.items()}
            label = low.get("date", low.get("datetime", low.get("timestamp", low.get("time", ""))))
            out.append(Bar(_label(label), *(_num(low.get(k)) for k in ("open", "high", "low", "close", "volume"))))
        else:
            out.append(Bar(_label(getattr(row, "date", "")),
                           *(_num(getattr(row, k, None)) for k in ("open", "high", "low", "close", "volume"))))
    return out


def bad_bars(bars: list[Bar], need_volume: bool = True) -> str:
    for bar in bars:
        for value in (bar.open, bar.high, bar.low, bar.close):
            if not (value > 0 and math.isfinite(value)):
                return f"Missing or invalid price on {bar.date}"
        if bar.high < bar.low:
            return f"High below low on {bar.date}"
        if not (bar.volume >= 0 and math.isfinite(bar.volume)):
            return f"Missing volume on {bar.date}"
    if need_volume and bars and not bars[-1].volume > 0:
        return f"Missing volume on {bars[-1].date}"
    return ""


def vix_series(vix) -> list[tuple[str, float]]:
    rows = []
    if vix is None:
        return rows
    if hasattr(vix, "columns"):
        vix = to_bars(vix)
    for row in vix:
        if isinstance(row, dict):
            day, close = str(row.get("date") or "")[:10], _num(row.get("close"))
        elif isinstance(row, (tuple, list)):
            day, close = str(row[0])[:10], _num(row[1])
        else:
            day, close = str(row.date)[:10], _num(row.close)
        if day and close > 0 and math.isfinite(close):
            rows.append((day, close))
    rows.sort()
    return rows


# ---------------------------------------------------------------- indicators

def ema(values, length):
    alpha = 2.0 / (length + 1)
    out, prev = [], None
    for v in values:
        prev = v if prev is None else v * alpha + prev * (1 - alpha)
        out.append(prev)
    return out


def true_ranges(h, l, c):
    return [h[0] - l[0]] + [max(h[i] - l[i], abs(h[i] - c[i - 1]), abs(l[i] - c[i - 1])) for i in range(1, len(c))] if c else []


def wilder_atr(tr, period=14):
    out = [None] * len(tr)
    if len(tr) < period:
        return out
    value = sum(tr[:period]) / period
    out[period - 1] = value
    for i in range(period, len(tr)):
        value = (value * (period - 1) + tr[i]) / period
        out[i] = value
    return out


def tmo(o, c, length=14, calc=5, smooth=3):
    data = []
    for i, close in enumerate(c):
        score = 0
        for back in range(length):
            op = o[i - back] if i >= back else o[0]
            if close > op:
                score += 1
            elif close < op:
                score -= 1
        data.append(float(score))
    main = ema(ema(data, calc), smooth)
    return main, ema(main, smooth)


def cci_at(tp, i, length):
    window = tp[max(0, i - length + 1): i + 1]
    n = len(window)
    mean = sum(window) / n
    dev = sum([abs(v - mean) for v in window]) / n
    return 0.0 if dev == 0 else (tp[i] - mean) / (0.015 * dev)


def _wma(values, n):
    out = [None] * len(values)
    weight = n * (n + 1) / 2
    for i in range(n - 1, len(values)):
        window = values[i - n + 1: i + 1]
        if None not in window:
            out[i] = sum(v * (k + 1) for k, v in enumerate(window)) / weight
    return out


def wave_dir(h, l, tr):
    atr = wilder_atr(tr, 6)
    fast, slow = _wma(atr, 3), _wma(atr, 6)
    hull = _wma([None if s is None else 2 * f - s for f, s in zip(fast, slow)], 2)
    out, cur = [0] * len(h), 0
    for i in range(1, len(h)):
        if hull[i] is None:
            continue
        band = hull[i] * 0.7
        mid, prev = (h[i] + l[i]) / 2, (h[i - 1] + l[i - 1]) / 2
        if mid > prev + band:
            cur = 1
        elif mid < prev - band:
            cur = -1
        elif cur == 0:
            cur = 1 if mid >= prev else -1
        out[i] = cur
    return out


def _week(day: str):
    try:
        iso = date.fromisoformat(day[:10]).isocalendar()
        return (iso[0], iso[1])
    except ValueError:
        return day


def aggregate(bars: list[Bar], key=_week) -> list[Bar]:
    out, last_key = [], None
    for b in bars:
        k = key(b.date)
        if out and k == last_key:
            p = out[-1]
            out[-1] = Bar(b.date, p.open, max(p.high, b.high), min(p.low, b.low), b.close, p.volume + b.volume)
        else:
            out.append(b)
            last_key = k
    return out


def _higher_flags(bars, key):
    """Flag of the last completed higher-frame bar, per daily index."""
    groups, owner = [], []
    last_key = None
    for b in bars:
        k = key(b.date)
        if groups and k == last_key:
            p = groups[-1]
            groups[-1] = Bar(b.date, p.open, max(p.high, b.high), min(p.low, b.low), b.close, p.volume + b.volume)
        else:
            groups.append(b)
            last_key = k
        owner.append(len(groups) - 1)
    closes = [g.close for g in groups]
    main, sig = tmo([g.open for g in groups], closes)
    avg = ema(closes, 20)
    ok = [g >= 25 and main[g] > sig[g] and closes[g] > avg[g] for g in range(len(groups))]
    return [g > 0 and ok[g - 1] for g in owner]


def _rolling_sd(ret, w):
    out, s1, s2 = [0.0] * len(ret), 0.0, 0.0
    for i in range(1, len(ret)):
        s1 += ret[i]
        s2 += ret[i] * ret[i]
        if i > w:
            s1 -= ret[i - w]
            s2 -= ret[i - w] * ret[i - w]
        if i >= 21:
            k = min(i, w)
            out[i] = math.sqrt(max(0.0, (s2 - s1 * s1 / k) / (k - 1)))
    return out


def coil_state(coil: float) -> str:
    return "coiled" if coil <= 0.8 else "expanding" if coil >= 1.25 else "steady"


def vix_flags(dates, vix):
    days = [d for d, _ in vix]
    out = []
    for d in dates:
        at = bisect.bisect_right(days, d[:10]) - 1
        out.append(at >= 1 and vix[at][1] < vix[at - 1][1])
    return out


# ---------------------------------------------------------------- feature table

class Table:
    """All causal series for one bar list."""

    def __init__(self, bars: list[Bar], vix=None, periods: float = 252.0, tail: int | None = None):
        """`tail` limits feature rows to the last `tail` bars; HMM inputs and Edge stay complete."""
        self.bars = bars
        n = self.n = len(bars)
        d = self.dates = [b.date for b in bars]
        o = self.o = [b.open for b in bars]
        h = self.h = [b.high for b in bars]
        l = self.l = [b.low for b in bars]
        c = self.c = [b.close for b in bars]
        v = self.v = [b.volume for b in bars]
        tr = true_ranges(h, l, c)
        self.atr = wilder_atr(tr, 14)
        self.ret = [0.0] + [math.log(c[i] / c[i - 1]) for i in range(1, n)]
        study = squeeze(h, l, c)
        mom = self.mom = study["momentum"]
        # frames.js compression(): 1 = inside KC 1.5, 2 = inside KC 1.0
        level = self.level = [max(0, x - 1) for x in study["level"]]
        main, sig = tmo(o, c)
        wave = wave_dir(h, l, tr)
        tp = [(h[i] + l[i] + c[i]) / 3 for i in range(n)]
        vix_ok = vix_flags(d, vix_series(vix))
        e = {k: ema(c, k) for k in (8, 12, 21, 26, 50, 200)}
        macd = [a - b for a, b in zip(e[12], e[26])]
        msig = ema(macd, 9)
        rsi = rsi_series(c, 14)
        s5, s9, s14, s50 = (sma(c, k) for k in (5, 9, 14, 50))
        daily = n > 0 and len(d[0]) == 10
        week = _higher_flags(bars, _week) if daily and n >= 260 else None
        month = _higher_flags(bars, lambda x: x[:7]) if daily and n >= 260 else None
        delta = [((c[i] - o[i]) / (h[i] - l[i])) * v[i] if h[i] > l[i] and v[i] > 0 else 0.0 for i in range(n)]

        vol20 = _rolling_sd(self.ret, 20)
        vol60 = _rolling_sd(self.ret, 60)
        self.vol20, self.vol60 = vol20, vol60

        self.edge = [0] * n
        self.parts: list = [None] * n
        self.fire = [False] * n
        self.rows: list = [None] * n
        self.seq: list = [None] * n
        self.obs: list = [None] * n
        dots = 0
        prev_all = (0.0, 0.0, 0.0)
        holding = None
        pending = ""
        ann = math.sqrt(periods)
        for i in range(n):
            dots = dots + 1 if level[i] > 0 else 0
            if i < WARMUP - 1:
                continue
            fast, mid = cci_at(tp, i, 5), cci_at(tp, i, 14)
            # CCI 50 is only needed when the two faster lines are above 100.
            slow = cci_at(tp, i, 50) if fast > 100 and mid > 100 else 0.0
            cross = False
            if slow > 100:
                before = prev_all[0] or cci_at(tp, i - 1, 50)
                cross = min(before, prev_all[1], prev_all[2]) <= 100
            prev_all = (slow, mid, fast)
            if i < WARMUP:
                continue
            m, pm = mom[i], mom[i - 1]
            parts = {
                "tmoOs": main[i] > -10, "tmo": main[i] > sig[i], "dots": level[i] > 0,
                "above": m > 0, "cci": cross, "wave": wave[i] == 1, "vix": vix_ok[i],
            }
            score = sum(parts.values())
            self.edge[i], self.parts[i] = score, parts
            if i >= EDGE_WARM:  # frames.js edge() call machine
                if pending == "buy" and holding is None:
                    holding = [o[i] - EDGE_TRAIL * self.atr[i - 1], c[i]]
                elif pending == "sell":
                    holding = None
                pending = ""
                if holding is not None:
                    holding[1] = max(holding[1], c[i])
                    holding[0] = max(holding[0], holding[1] - EDGE_TRAIL * self.atr[i])
                    if c[i] < holding[0] or m < 0:
                        pending = "sell"
                elif score == EDGE_SCORE and (self.edge[i - 1] if i > EDGE_WARM else 0) < EDGE_SCORE:
                    pending = "buy"
                    self.fire[i] = True

            atr = self.atr[i]
            sd20, sd60 = vol20[i], vol60[i]
            base = v[i - 20: i]
            vmean = sum(base) / 20
            if not (atr > 0 and sd20 > 1e-9 and sd60 > 1e-9 and vmean > 0 and vol20[i - 5] > 1e-9):
                continue
            trend = math.log(c[i] / c[i - 20]) / (sd60 * math.sqrt(20))
            self.obs[i] = [max(-4.0, min(4.0, trend)), math.log(sd20 * ann), max(-1.0, min(1.0, math.log(sd20 / sd60)))]
            if tail is not None and i < n - tail:
                continue
            rvol = v[i] / vmean
            vsd = math.sqrt(sum((x - vmean) ** 2 for x in base) / 20)
            vz = (v[i] - vmean) / vsd if vsd > 0 else (2.0 if v[i] > vmean else 0.0)
            vol5 = sum(v[i - 4: i + 1])
            cvd = sum(delta[i - 4: i + 1]) / vol5 if vol5 > 0 else 0.0

            a = i - 5
            rng = c[a] * vol20[a] * math.sqrt(5)
            used = abs(c[i] - c[a]) / rng
            rcoil = vol20[a] / vol60[a]
            rv20 = sum(v[i - 19: i + 1]) / 20
            rscore = 35 + (25 if rcoil <= 0.8 else 8 if rcoil >= 1.25 else 0)
            if used > 1:
                rscore += 18 + (15 if rv20 > 0 and v[i] / rv20 >= 1.5 else 0)
            elif used >= 0.85:
                rscore += 12
            if used >= 1.4:
                rscore += 5

            fired = level[i] == 0 and level[i - 1] > 0
            pts = 20 if fired and m > 0 and m > pm else 0 if fired and m < 0 and m < pm else 10
            pts += 20 if main[i] > sig[i] else 0
            e50, e200 = e[50][i], e[200][i]
            if c[i] > e50 and e50 >= e200:
                pts += 20 if macd[i] > msig[i] and 30 < rsi[i] < 70 else 10
            elif not (c[i] < e50 and e50 <= e200):
                pts += 10
            if s50[i] is not None and s5[i] > s9[i] > s14[i] > s50[i]:
                pts += 20
            pts += (10 * week[i] + 10 * month[i]) if week is not None and i >= 259 else 10

            pos = [x for x in base if x > 0]
            big = ice = 0.0
            if len(pos) >= 5 and v[i] > 0:
                rv = v[i] / (sum(pos) / len(pos))
                width = h[i] - l[i]
                rp = width / atr
                sc = 40 if rv >= 2.5 else 28 if rv >= 1.8 else 18 if rv >= 1.5 else 8 if rv >= 1.2 else 0
                if width > 0:
                    loc = (c[i] - l[i]) / width
                    up = sum(v[k] for k in range(i - 19, i + 1) if c[k] >= c[k - 1])
                    share = up / (rv20 * 20)
                    if (loc >= 0.66 and share >= 0.5) or (loc <= 0.34 and share <= 0.5):
                        sc += 10
                if rv >= 1.5 and rp <= 0.7:
                    ice = sc + 35
                elif rv >= 1.5 and rp >= 1.4:
                    big = sc + 30
                else:
                    big = sc + (12 if rv >= 1.5 else 0)

            dist = [(c[i] - e[k][i]) / atr for k in (8, 21, 50, 200)]
            self.rows[i] = [float(score), used, rcoil, float(rscore), float(level[i]), float(dots), m / atr,
                            rvol, vz, cvd, *dist, rsi[i], (macd[i] - msig[i]) / atr, float(pts), float(big), float(ice)]
            r5 = math.log(c[i] / c[i - 5])
            self.seq[i] = [self.ret[i], r5, atr / c[i], dist[1], rvol, 1.0 if level[i] > 0 else 0.0, vz, cvd]

    def coil(self, i):
        return self.vol20[i] / self.vol60[i]


# ---------------------------------------------------------------- Tide Alert

def strength_read(bars: list[Bar]):
    if len(bars) < 50:
        return None
    c = [b.close for b in bars]
    e21, e50 = ema(c, 21)[-1], ema(c, 50)[-1]
    ret5 = c[-1] / c[-6] - 1
    score = (35 if c[-1] > e21 else 0) + (25 if e21 > e50 else 0) + (15 if c[-1] > e50 else 0)
    score += max(0, min(25, math.floor(ret5 * 500 + 0.5)))
    return {"score": min(100, score), "stacked": c[-1] > e21 > e50}


def weekly_tide(bars: list[Bar]) -> dict:
    weeks = aggregate(bars) if len(bars) >= 120 else []
    if len(weeks) < 60:  # squeezeRead needs 60 bars
        return {"ready": False, "on": False}
    c = [w.close for w in weeks]
    st = squeeze([w.high for w in weeks], [w.low for w in weeks], c)
    on = [x >= 2 for x in st["level"]]
    compressed = any(on[-4:])
    soft = st["momentum"][-1] < 0 or c[-1] < ema(c, 21)[-1]
    return {"ready": True, "on": compressed and soft}


def tide_read(board: dict) -> dict:
    """Port of frames.js tideRead. `board` maps symbol -> closed daily bars."""
    def rank(names):
        return [r for r in (strength_read(board.get(s) or []) for s in names) if r]
    indexes, sectors = rank(SCORECARD_INDEXES), rank(SCORECARD_SECTORS)
    green = sum(1 for r in sectors if r["stacked"] and r["score"] >= 55)
    soft = sum(1 for r in indexes if not r["stacked"] or r["score"] < 50)
    sector_ready, index_ready = len(sectors) >= 6, len(indexes) >= 3
    drain = sector_ready and green == 0
    index_soft = index_ready and soft >= math.ceil(len(indexes) / 2)
    week = weekly_tide(board.get("SPY") or board.get("QQQ") or [])
    ready = sector_ready and (week["ready"] or index_ready)
    on = bool(ready and drain and (week["on"] or index_soft))
    if not ready:
        why = f"Tide Alert unread ({len(sectors)} of 6 sectors). New AI buys wait."
    elif on:
        why = f"Tide Alert on: no green sector of {len(sectors)}. New longs wait."
    elif drain:
        why = "Sector drain, but weekly Tide and index softness are off."
    else:
        why = f"{green} sector(s) still green. Tide off."
    return {"ready": ready, "on": on, "why": why}
