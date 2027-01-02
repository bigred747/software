"""Paged Journal reads, cached summary metrics, and one-time refusal cleanup."""

from __future__ import annotations

import hashlib
import json
import math
import shutil
import threading
import time
from pathlib import Path

from paper_trader.journal import write_json

DEFAULT_LIMIT = 50
MAX_LIMIT = 200
FILTERS = ("all", "fills", "refused")
SNAPSHOT_TTL = 2.0
MARKER = "journal_cleanup_v1.json"

_GUARD = threading.Lock()
_SNAPS: dict = {}


def _num(value) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return 0.0
    return out if math.isfinite(out) else 0.0


# ---------------------------------------------------------------- cleanup

def _is_refusal(row) -> bool:
    return isinstance(row, dict) and (row.get("status") == "refused" or "· refused" in str(row.get("reason") or ""))


def _dedupe(rows: list) -> tuple[list, int]:
    """Keep the newest copy of each refusal per symbol, Denver day, and reason."""
    from paper_trader.options_book import _denver

    kept: dict = {}
    out: list = []
    removed = 0
    for row in rows:
        if not _is_refusal(row):
            out.append(row)
            continue
        key = (row.get("label") or row.get("symbol"), _denver(row.get("at"))[:10], row.get("reason"))
        prior = kept.get(key)
        if prior is None:
            kept[key] = row = dict(row)
            out.append(row)
            continue
        removed += 1
        prior["count"] = int(_num(prior.get("count")) or 1) + int(_num(row.get("count")) or 1)
        prior["at"] = max(int(_num(prior.get("at"))), int(_num(row.get("at"))))
    return out, removed


def _unfilled(rows: list) -> tuple[list, int]:
    keep = [r for r in rows if not (_is_refusal(r) and _num(r.get("price")) <= 0)]
    return keep, len(rows) - len(keep)


def prune_refusals(desk) -> dict:
    """One-time cleanup. Each changed file is copied to <name>.bak before it is rewritten."""
    marker = Path(desk.state_path).parent / "desk_state" / MARKER
    if marker.is_file():
        return {"removed": 0, "files": [], "skipped": True}
    total, files = 0, []

    def rewrite(path: Path, change):
        nonlocal total
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict):
            return
        removed = change(raw)
        if not removed:
            return
        backup = path.with_name(path.name + ".bak")
        if backup.exists():
            backup = path.with_name(f"{path.name}.{int(time.time())}.bak")
        shutil.copy2(path, backup)
        write_json(path, raw)
        total += removed
        files.append(path.name)

    def apply(holder, key, fn):
        rows = holder.get(key) if isinstance(holder, dict) else None
        if not isinstance(rows, list):
            return 0
        holder[key], removed = fn(rows)
        return removed

    def shelf(raw):
        markets = raw.get("markets")
        if not isinstance(markets, dict):
            return 0
        return sum(apply(m.get("journal"), "fills", _unfilled) for m in markets.values() if isinstance(m, dict))

    with desk.lock:
        rewrite(Path(desk.options_path), lambda raw: apply(raw, "fires", _dedupe) + apply(raw, "fills", _unfilled))
        rewrite(Path(desk.shelf_path), shelf)
        rewrite(Path(desk.state_path), lambda raw: apply(raw, "fills", _unfilled))
    result = {"removed": total, "files": files}
    write_json(marker, {**result, "at": int(time.time())})
    return result


# ---------------------------------------------------------------- metrics

def summarize(fills: list, option_closed: list) -> dict:
    """Closed-trade metrics. Avg R uses only trades whose initial risk was recorded at entry."""
    pnls, r_values = [], []
    risk: dict = {}
    for row in sorted(fills, key=lambda r: _num(r.get("at"))):
        if row.get("asset") == "option":
            continue
        symbol = row.get("symbol")
        if row.get("side") == "buy":
            risk[symbol] = _num(row.get("risk"))
        elif row.get("side") == "sell":
            pnl = _num(row.get("pnl"))
            pnls.append(pnl)
            stake = risk.pop(symbol, 0.0)
            if stake > 0:
                r_values.append(pnl / stake)
    pnls.extend(_num(r.get("pnl")) for r in option_closed if isinstance(r, dict))
    wins = [p for p in pnls if p > 0]
    gained, lost = sum(wins), -sum(p for p in pnls if p < 0)
    return {
        "trades": len(pnls),
        "win_rate": round(100 * len(wins) / len(pnls), 2) if pnls else None,
        "net_pnl": round(sum(pnls), 2),
        "profit_factor": round(gained / lost, 2) if lost > 0 else None,
        "avg_r": round(sum(r_values) / len(r_values), 2) if r_values else None,
        "r_trades": len(r_values),
    }


# ---------------------------------------------------------------- snapshot

def _build(desk, previous):
    book = desk.account_book({}, full=True)
    fills = [dict(r, kind="fill") for r in book["fills"]]
    refused = [dict(r, kind="refused") for r in book["rejections"]]
    closed = book.get("option_closed") or []
    stamp = hashlib.sha1(json.dumps([fills, closed], sort_keys=True, default=str).encode()).hexdigest()
    summary = previous["summary"] if previous and previous["stamp"] == stamp else summarize(fills, closed)
    merged = sorted(fills + refused, key=lambda r: -_num(r.get("at")))
    return {"at": time.monotonic(), "stamp": stamp, "summary": summary,
            "rows": {"all": merged, "fills": fills, "refused": refused}}


def snapshot(desk, fresh=False):
    """Never waits on the desk lock. One caller rebuilds; the others read the last snapshot."""
    key = str(desk.state_path)
    with _GUARD:
        slot = _SNAPS.setdefault(key, {"lock": threading.Lock(), "snap": None, "desk": desk})
        if slot["desk"] is not desk:
            slot.update(snap=None, desk=desk)
    snap = slot["snap"]
    if snap and not fresh and time.monotonic() - snap["at"] < SNAPSHOT_TTL:
        return snap
    if not slot["lock"].acquire(blocking=snap is None):
        return snap
    try:
        slot["snap"] = _build(desk, snap)
        return slot["snap"]
    finally:
        slot["lock"].release()


def forget(desk) -> None:
    with _GUARD:
        slot = _SNAPS.get(str(desk.state_path))
    if slot:
        with slot["lock"]:
            slot["snap"] = None


def _int(query, name, default, low, high=None):
    raw = query.get(name)
    if raw in (None, ""):
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a whole number") from None
    if value < low:
        raise ValueError(f"{name} must be at least {low}")
    return min(value, high) if high is not None else value


def _matches(row, needle):
    return any(needle in str(row.get(k) or "").lower()
               for k in ("symbol", "label", "side", "reason", "process", "source", "hmm_regime"))


def page(desk, query: dict) -> dict:
    limit = _int(query, "limit", DEFAULT_LIMIT, 1, MAX_LIMIT)
    offset = _int(query, "offset", 0, 0)
    kind = query.get("filter") or "all"
    if kind not in FILTERS:
        raise ValueError("filter must be all, fills, or refused")
    needle = str(query.get("q") or "").strip().lower()[:80]
    snap = snapshot(desk, fresh=query.get("fresh") == "1")
    rows = snap["rows"][kind]
    if needle:
        rows = [r for r in rows if _matches(r, needle)]
    return {"ok": True, "rows": rows[offset:offset + limit], "total": len(rows), "limit": limit,
            "offset": offset, "filter": kind, "q": needle, "summary": snap["summary"],
            "counts": {"fills": len(snap["rows"]["fills"]), "refused": len(snap["rows"]["refused"])}}


def handle(desk, method, path, query, body):
    if method == "GET" and path == "/api/journal":
        return page(desk, query or {})
    return None


def start(desk):
    prune_refusals(desk)
