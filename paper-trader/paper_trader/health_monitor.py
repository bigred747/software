"""Green Signal telemetry — six lights + master composite (fail-closed)."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from paper_trader.clock import utc_iso
from paper_trader.event_log import verify_log_file

SignalLevel = str  # GREEN | AMBER | RED


@dataclass
class Signal:
    name: str
    level: SignalLevel
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"name": self.name, "level": self.level, "detail": self.detail}


@dataclass
class GreenReport:
    signals: list[Signal] = field(default_factory=list)
    master: SignalLevel = "RED"
    master_label: str = "LOCKED DOWN"
    ts: str = ""
    mode: str = "LOCKED"
    authority: str = "MANUAL_ONLY"

    def to_dict(self) -> dict[str, Any]:
        return {
            "signals": [s.to_dict() for s in self.signals],
            "master": self.master,
            "master_label": self.master_label,
            "all_green": self.master == "GREEN",
            "ts": self.ts or utc_iso(),
            "mode": self.mode,
            "authority": self.authority,
        }

    @property
    def critical_reds(self) -> list[str]:
        return [s.name for s in self.signals if s.level == "RED"]


class HealthMonitor:
    def __init__(
        self,
        *,
        event_log_path: Path | None = None,
        champion_path: Path | None = None,
        quote_age_ms: Callable[[], float | None] | None = None,
        quote_status: Callable[[], dict | None] | None = None,
        oms_ready: Callable[[], bool] | None = None,
        unknown_orders: Callable[[], int] | None = None,
        risk_ok: Callable[[], tuple[bool, str]] | None = None,
        schwab_ok: Callable[[], bool] | None = None,
        session_ok: Callable[[], bool] | None = None,
        mode_snapshot: Callable[[], dict[str, Any]] | None = None,
        price_sync_ok: Callable[[], bool] | None = None,
        slippage_ok: Callable[[], tuple[bool, str]] | None = None,
        drift_status: Callable[[], tuple[str, str]] | None = None,
    ) -> None:
        self.event_log_path = event_log_path
        self.champion_path = champion_path
        self.quote_age_ms = quote_age_ms or (lambda: 0.0)
        self.quote_status = quote_status
        self.oms_ready = oms_ready or (lambda: True)
        self.unknown_orders = unknown_orders or (lambda: 0)
        self.risk_ok = risk_ok or (lambda: (True, "ok"))
        self.schwab_ok = schwab_ok or (lambda: False)
        self.session_ok = session_ok or (lambda: True)
        self.mode_snapshot = mode_snapshot or (lambda: {"mode": "LOCKED", "authority": "MANUAL_ONLY"})
        self.price_sync_ok = price_sync_ok or (lambda: True)
        self.slippage_ok = slippage_ok or (lambda: (True, "ok"))
        self.drift_status = drift_status or (lambda: ("GREEN", ""))

    def _feed_signal(self, status: dict) -> Signal:
        """Feed health judged against the product's own limit, and only while its session is open."""
        age_s = status.get("age_s")
        limit_s = float(status.get("limit_s") or 0) or 1200.0
        if not status.get("open", True):
            return Signal("Data Feed Integrity", "GREEN", f"{status.get('session', 'market')} closed ({status.get('reason', '')})")
        if age_s is None:
            return Signal("Data Feed Integrity", "AMBER", "quote age unknown")
        if age_s > limit_s:
            return Signal("Data Feed Integrity", "RED", f"stale quote {age_s / 60:.0f}m (limit {limit_s / 60:.0f}m)")
        if age_s > limit_s * 0.6:
            return Signal("Data Feed Integrity", "AMBER", f"aging quote {age_s / 60:.0f}m (limit {limit_s / 60:.0f}m)")
        if not self.price_sync_ok():
            return Signal("Data Feed Integrity", "AMBER", "schwab-fallback disagreement")
        return Signal("Data Feed Integrity", "GREEN", f"feed fresh ({age_s / 60:.0f}m old)")

    def evaluate(self) -> GreenReport:
        signals: list[Signal] = []

        # 1. Data Feed Integrity
        status = self.quote_status() if self.quote_status else None
        age = self.quote_age_ms()
        if status is not None:
            signals.append(self._feed_signal(status))
        elif age is None:
            signals.append(Signal("Data Feed Integrity", "AMBER", "quote age unknown"))
        elif age > 60_000:
            signals.append(Signal("Data Feed Integrity", "RED", f"stale quote {age:.0f}ms"))
        elif age > 15_000:
            signals.append(Signal("Data Feed Integrity", "AMBER", f"aging quote {age:.0f}ms"))
        elif not self.price_sync_ok():
            signals.append(Signal("Data Feed Integrity", "AMBER", "schwab↔fallback disagreement"))
        else:
            signals.append(Signal("Data Feed Integrity", "GREEN", "feed fresh"))

        # 2. OMS & EventLog Sync
        tip = "empty"
        chain_ok = True
        if self.event_log_path and Path(self.event_log_path).exists():
            chain_ok, tip, _seq = verify_log_file(Path(self.event_log_path))
        unknowns = self.unknown_orders()
        if not chain_ok:
            signals.append(Signal("OMS & EventLog Sync", "RED", "hash chain broken"))
        elif not self.oms_ready():
            signals.append(Signal("OMS & EventLog Sync", "RED", "OMS not READY"))
        elif unknowns > 0:
            signals.append(Signal("OMS & EventLog Sync", "RED", f"{unknowns} UNKNOWN orders"))
        else:
            signals.append(Signal("OMS & EventLog Sync", "GREEN", f"READY tip={str(tip)[:12]}"))

        # 3. RiskGate & Breakers
        ok_risk, detail = self.risk_ok()
        signals.append(
            Signal("RiskGate & Breakers", "GREEN" if ok_risk else "RED", detail or ("ok" if ok_risk else "tripped"))
        )

        # 4. Model & Process Drift
        age_days = None
        if self.champion_path and self.champion_path.exists():
            age_days = (time.time() - self.champion_path.stat().st_mtime) / 86400.0
        slip_ok, slip_detail = self.slippage_ok()
        drift_level, drift_detail = self.drift_status()
        if drift_level == "RED":
            signals.append(Signal("Model & Process Drift", "RED", drift_detail))
        elif age_days is not None and age_days > 35:
            signals.append(Signal("Model & Process Drift", "RED", f"champion age {age_days:.1f}d > 35"))
        elif age_days is not None and age_days > 28:
            signals.append(Signal("Model & Process Drift", "AMBER", f"champion age {age_days:.1f}d"))
        elif drift_level == "AMBER":
            signals.append(Signal("Model & Process Drift", "AMBER", drift_detail))
        elif not slip_ok:
            signals.append(Signal("Model & Process Drift", "AMBER", slip_detail))
        else:
            signals.append(Signal("Model & Process Drift", "GREEN", slip_detail or "within band"))

        # 5. Security & Lock Posture
        snap = self.mode_snapshot()
        mode = str(snap.get("mode") or "LOCKED")
        if not self.session_ok():
            signals.append(Signal("Security & Lock Posture", "RED", "session auth inactive"))
        elif mode == "LIVE_ARMED" and not self.schwab_ok():
            signals.append(Signal("Security & Lock Posture", "RED", "live armed without Schwab OAuth"))
        else:
            signals.append(Signal("Security & Lock Posture", "GREEN", f"mode={mode}"))

        # 6. Master Composite
        reds = [s for s in signals if s.level == "RED"]
        ambers = [s for s in signals if s.level == "AMBER"]
        if reds:
            master: SignalLevel = "RED"
            label = "FAIL CLOSED"
        elif ambers:
            master = "AMBER"
            label = "CAUTION"
        else:
            master = "GREEN"
            label = "ALL SYSTEMS GO"
        signals.append(Signal("Master Composite Green Signal", master, label))

        return GreenReport(
            signals=signals,
            master=master,
            master_label=label,
            ts=utc_iso(),
            mode=mode,
            authority=str(snap.get("authority") or "MANUAL_ONLY"),
        )
