"""Phase D — Process Learner + 0–100 Precision Scorer.

Wraps Edge 7/7 · Best setup · Fire 5 · Strategies library.
Auto-paper rejects scores < PRECISION_FLOOR (95).
Never places broker orders. Live stays LOCKED.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

INSTALL_ROOT = Path(__file__).resolve().parents[1]
LOG_PATH = INSTALL_ROOT / "precision_log.jsonl"
PRECISION_FLOOR = 95


def anti_extension_ok(close: float, vwap: float | None = None, atr: float = 0.0) -> dict[str, Any]:
    """Fail when price is extended > VWAP + 2.5×ATR (when ATR known)."""
    close = float(close or 0)
    atr = float(atr or 0)
    if vwap is None or not (float(vwap) > 0) or atr <= 0 or close <= 0:
        return {"ok": True, "detail": "extension check skipped (need close+vwap+atr)", "extended": False}
    vwap_f = float(vwap)
    limit = vwap_f + 2.5 * atr
    extended = close > limit
    return {
        "ok": not extended,
        "extended": extended,
        "limit": limit,
        "detail": "extended above VWAP+2.5×ATR" if extended else "extension clear",
    }


def session_event_guard(hour_denver: float, weekday: int) -> dict[str, Any]:
    """Block Auto around open auction ~07:25–07:40 MT and first minutes."""
    try:
        h = float(hour_denver)
        wd = int(weekday)
    except (TypeError, ValueError):
        return {"ok": True, "soft": True, "detail": "session guard unread"}
    if wd >= 5:
        return {"ok": False, "soft": False, "detail": "weekend · Auto blocked"}
    # hour as HH.MM decimal or HH + minute/60
    minutes = int(h) * 60 + int(round((h - int(h)) * 60))
    if 7 * 60 + 25 <= minutes < 7 * 60 + 40:
        return {"ok": False, "soft": False, "detail": "open auction window 07:25–07:40 MT · Auto blocked"}
    if 7 * 60 + 30 <= minutes < 7 * 60 + 32:
        return {"ok": False, "soft": False, "detail": "first 2 minutes RTH · Auto blocked"}
    return {"ok": True, "soft": True, "detail": "session event clear"}


def _clamp(n: float, lo: float = 0.0, hi: float = 100.0) -> float:
    return max(lo, min(hi, n))


def score_setup(context: dict[str, Any] | None = None) -> dict[str, Any]:
    """Score a paper Auto setup 0–100. reject=True when score < 95."""
    ctx = dict(context or {})
    parts: dict[str, Any] = {}

    # --- Signal confluence & regime (30) ---
    flags = [
        bool(ctx.get("edge_fire")),
        bool(ctx.get("best_ready")),
        bool(ctx.get("fire5")),
        bool(ctx.get("tide_clear", True)),
        bool(ctx.get("lane_open", True)),
        bool(ctx.get("confirm_lock")),
        bool(ctx.get("internals_supportive", True)),
        bool(ctx.get("big4_bull", True)),
    ]
    # Require edge_fire + confirm_lock heavily; others soft
    signal = 0.0
    signal += 8.0 if flags[0] else 0.0  # edge_fire
    signal += 4.0 if flags[1] else 0.0  # best
    signal += 4.0 if flags[2] else 0.0  # fire5
    signal += 3.0 if flags[3] else 0.0  # tide clear
    signal += 3.0 if flags[4] else 0.0  # lane
    signal += 5.0 if flags[5] else 0.0  # confirm lock
    signal += 1.5 if flags[6] else 0.0
    signal += 1.5 if flags[7] else 0.0
    parts["signal"] = round(signal, 2)

    # --- Risk / reward / liquidity (25) ---
    risk = 0.0
    risk += 5.0 if ctx.get("sizing_ok", True) else 0.0
    risk += 5.0 if ctx.get("spread_ok", True) else 0.0
    risk += 5.0 if ctx.get("session_ok", True) else 0.0
    risk += 5.0 if ctx.get("margin_ok", True) else 0.0
    not_ext = ctx.get("not_extended")
    if not_ext is None:
        ext = anti_extension_ok(
            float(ctx.get("close") or 0),
            ctx.get("vwap"),
            float(ctx.get("atr") or 0),
        )
        not_ext = ext["ok"]
        parts["extension"] = ext
    risk += 5.0 if not_ext else 0.0
    parts["risk"] = round(risk, 2)

    # --- Historical process (25) ---
    try:
        win = float(ctx.get("learn_win_rate") if ctx.get("learn_win_rate") is not None else 0.55)
    except (TypeError, ValueError):
        win = 0.55
    win = max(0.0, min(1.0, win))
    try:
        shadow_exp = float(ctx.get("shadow_expectancy") if ctx.get("shadow_expectancy") is not None else 0.0)
    except (TypeError, ValueError):
        shadow_exp = 0.0
    hist = 15.0 * win + _clamp(10.0 + shadow_exp * 40.0, 0.0, 10.0)
    hist = _clamp(hist, 0.0, 25.0)
    parts["historical"] = round(hist, 2)

    # --- System health (20) ---
    health = 0.0
    health += 5.0 if ctx.get("schwab_connected", False) else 2.0  # soft: desk works offline
    health += 5.0 if ctx.get("shadow_healthy", False) else 2.0
    health += 5.0 if ctx.get("refresh_ok", True) else 0.0
    health += 3.0 if ctx.get("safe_ok", True) else 0.0
    health += 2.0 if ctx.get("breaker_clear", True) else 0.0
    parts["health"] = round(health, 2)

    score = round(parts["signal"] + parts["risk"] + parts["historical"] + parts["health"], 2)
    score = _clamp(score)

    # Session event hard veto for Auto (soft note still returned)
    hour = ctx.get("hour_denver")
    weekday = ctx.get("weekday")
    if hour is not None and weekday is not None:
        guard = session_event_guard(float(hour), int(weekday))
        parts["session_guard"] = guard
        if not guard["ok"]:
            score = min(score, PRECISION_FLOOR - 1)

    reject = score < PRECISION_FLOOR
    detail = (
        f"Precision {score:.0f}/100 · {'REJECT Auto-paper' if reject else 'PASS gate'}"
        f" · floor {PRECISION_FLOOR} · LIVE LOCKED"
    )
    return {
        "score": score,
        "reject": reject,
        "floor": PRECISION_FLOOR,
        "parts": parts,
        "detail": detail,
        "live_locked": True,
        "paper_only": True,
        "phase": "D",
    }


def log_outcome(record: dict[str, Any]) -> dict[str, Any]:
    """Append one JSONL learning row (shadow vs paper expectancy after costs)."""
    row = dict(record or {})
    row.setdefault("at", int(time.time()))
    row.setdefault("live_locked", True)
    row.setdefault("paper_only", True)
    line = json.dumps(row, separators=(",", ":"), default=str)
    with LOG_PATH.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")
    return {"ok": True, "path": str(LOG_PATH), "live_locked": True}


def process_memory_summary(limit: int = 200) -> dict[str, Any]:
    """Aggregate recent precision outcomes for Command Center / desk."""
    if not LOG_PATH.is_file():
        return {
            "ok": True,
            "n": 0,
            "pass_rate": None,
            "avg_score": None,
            "shadow_expectancy": None,
            "paper_expectancy": None,
            "detail": "No precision outcomes logged yet",
            "live_locked": True,
            "floor": PRECISION_FLOOR,
        }
    rows: list[dict[str, Any]] = []
    try:
        lines = LOG_PATH.read_text(encoding="utf-8").splitlines()
    except OSError:
        lines = []
    for line in lines[-max(1, int(limit)) :]:
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(item, dict):
            rows.append(item)
    if not rows:
        return {
            "ok": True,
            "n": 0,
            "pass_rate": None,
            "avg_score": None,
            "detail": "Log empty",
            "live_locked": True,
            "floor": PRECISION_FLOOR,
        }
    scores = [float(r["score"]) for r in rows if r.get("score") is not None]
    passes = [1 for r in rows if not r.get("reject") and float(r.get("score") or 0) >= PRECISION_FLOOR]
    shadow = [float(r["shadow_pnl"]) for r in rows if r.get("shadow_pnl") is not None]
    paper = [float(r["paper_pnl"]) for r in rows if r.get("paper_pnl") is not None]
    avg = sum(scores) / len(scores) if scores else None
    return {
        "ok": True,
        "n": len(rows),
        "pass_rate": (sum(passes) / len(rows)) if rows else None,
        "avg_score": avg,
        "shadow_expectancy": (sum(shadow) / len(shadow)) if shadow else None,
        "paper_expectancy": (sum(paper) / len(paper)) if paper else None,
        "floor": PRECISION_FLOOR,
        "detail": f"{len(rows)} rows · avg {avg:.1f}/100" if avg is not None else f"{len(rows)} rows",
        "live_locked": True,
        "phase": "D",
    }
