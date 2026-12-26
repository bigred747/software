"""Graduation progress for AEGIS-9 SIG-2 / recovery tracking.

JSON-backed (SQLite-compatible view shape). Paper only · Live locked.
Never invents trade stats — missing fields stay fail-closed.
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any


DEFAULT_PATH_NAME = "aegis9_graduation.json"


def _default_path(folder: Path | None = None) -> Path:
    root = Path(folder) if folder else Path(__file__).resolve().parents[2]
    data = root / "data"
    data.mkdir(parents=True, exist_ok=True)
    return data / DEFAULT_PATH_NAME


def empty_progress() -> dict[str, Any]:
    return {
        "paper_trades": 0,
        "distinct_regimes_traded": 0,
        "profit_factor": None,
        "sharpe_ratio": None,
        "paper_max_drawdown": None,
        "win_rate": None,
        "live_canary_trades": 0,
        "live_profit_factor": None,
        "live_max_drawdown": None,
        "live_slippage_vs_paper": None,
        "recovery_paper_trades": 0,
        "recovery_profit_factor": None,
        "state": "STATE_0_PAPER",
        "live_locked": True,
        "detail": "Paper only · Live locked · never auto-promote to Live",
    }


def load_progress(folder: Path | None = None) -> dict[str, Any]:
    path = _default_path(folder)
    if not path.is_file():
        return empty_progress()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return empty_progress()
    out = empty_progress()
    if isinstance(raw, dict):
        out.update({k: raw[k] for k in out if k in raw})
    out["live_locked"] = True
    out["state"] = "STATE_0_PAPER" if out.get("state", "").startswith("STATE_3") or out.get("state", "").startswith("STATE_2") else out.get("state") or "STATE_0_PAPER"
    # Never allow persisted live states — Live is locked on this desk.
    if str(out.get("state") or "").startswith("STATE_2") or str(out.get("state") or "").startswith("STATE_3"):
        out["state"] = "STATE_0_PAPER"
        out["detail"] = "Live promotion refused · Live locked · demoted to paper"
    return out


def save_progress(data: dict[str, Any], folder: Path | None = None) -> dict[str, Any]:
    path = _default_path(folder)
    out = empty_progress()
    if isinstance(data, dict):
        out.update({k: data[k] for k in out if k in data})
    out["live_locked"] = True
    if str(out.get("state") or "").startswith(("STATE_2", "STATE_3")):
        out["state"] = "STATE_0_PAPER"
        out["detail"] = "Live promotion refused · Live locked"
    path.write_text(json.dumps(out, indent=2), encoding="utf-8")
    return out


def progress_from_paper_trades(trades: list[dict[str, Any]] | None) -> dict[str, Any]:
    """Compute SIG-2 style stats from closed paper trades. Fail closed on thin samples."""
    out = empty_progress()
    rows = [t for t in (trades or []) if isinstance(t, dict) and t.get("pnl") is not None]
    out["paper_trades"] = len(rows)
    if not rows:
        out["detail"] = "No closed paper trades yet · fail closed"
        return out
    pnls = [float(t["pnl"]) for t in rows]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]
    out["win_rate"] = round(100.0 * len(wins) / len(pnls), 2) if pnls else None
    gross_win = sum(wins)
    gross_loss = abs(sum(losses))
    if gross_loss > 0:
        out["profit_factor"] = round(gross_win / gross_loss, 4)
    elif gross_win > 0:
        out["profit_factor"] = 99.0
    else:
        out["profit_factor"] = 0.0
    # Simple sharpe-like on trade returns (not annualized invent).
    if len(pnls) >= 3:
        mean = sum(pnls) / len(pnls)
        var = sum((p - mean) ** 2 for p in pnls) / len(pnls)
        std = var**0.5
        out["sharpe_ratio"] = round((mean / std) * (len(pnls) ** 0.5), 4) if std > 0 else None
    # Peak-to-trough on cumulative pnl as paper DD proxy.
    equity = 0.0
    peak = 0.0
    max_dd = 0.0
    for p in pnls:
        equity += p
        peak = max(peak, equity)
        if peak > 0:
            max_dd = max(max_dd, (peak - equity) / peak * 100.0)
    out["paper_max_drawdown"] = round(max_dd, 2)
    regimes = set()
    for t in rows:
        r = t.get("regime") or t.get("htf_structure") or t.get("session")
        if r:
            regimes.add(str(r))
    out["distinct_regimes_traded"] = len(regimes)
    out["detail"] = f"{len(rows)} closed paper trades · Live locked · Not a forecast"
    return out


def graduation_progress_view(folder: Path | None = None, trades: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Merge stored progress with live paper trade stats. Shape mirrors a SQL view."""
    stored = load_progress(folder)
    if trades is not None:
        computed = progress_from_paper_trades(trades)
        for key in (
            "paper_trades",
            "profit_factor",
            "sharpe_ratio",
            "paper_max_drawdown",
            "win_rate",
            "distinct_regimes_traded",
            "detail",
        ):
            stored[key] = computed[key]
    stored["live_locked"] = True
    return stored


def ensure_sqlite_view(folder: Path | None = None) -> Path:
    """Optional SQLite mirror of graduation_progress for tooling that expects SQL."""
    root = Path(folder) if folder else Path(__file__).resolve().parents[2]
    data = root / "data"
    data.mkdir(parents=True, exist_ok=True)
    db_path = data / "aegis9.sqlite"
    progress = load_progress(folder)
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS graduation_progress (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                paper_trades INTEGER,
                distinct_regimes_traded INTEGER,
                profit_factor REAL,
                sharpe_ratio REAL,
                paper_max_drawdown REAL,
                win_rate REAL,
                live_canary_trades INTEGER,
                state TEXT,
                live_locked INTEGER,
                detail TEXT
            )
            """
        )
        conn.execute("DELETE FROM graduation_progress")
        conn.execute(
            """
            INSERT INTO graduation_progress (
                id, paper_trades, distinct_regimes_traded, profit_factor, sharpe_ratio,
                paper_max_drawdown, win_rate, live_canary_trades, state, live_locked, detail
            ) VALUES (1, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)
            """,
            (
                progress.get("paper_trades") or 0,
                progress.get("distinct_regimes_traded") or 0,
                progress.get("profit_factor"),
                progress.get("sharpe_ratio"),
                progress.get("paper_max_drawdown"),
                progress.get("win_rate"),
                progress.get("live_canary_trades") or 0,
                progress.get("state") or "STATE_0_PAPER",
                progress.get("detail") or "",
            ),
        )
        conn.execute(
            """
            CREATE VIEW IF NOT EXISTS graduation_progress_view AS
            SELECT * FROM graduation_progress WHERE id = 1
            """
        )
        conn.commit()
    finally:
        conn.close()
    return db_path
