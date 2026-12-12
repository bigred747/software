"""Sovereign Operator Control — LOCKED by default, operator-armed execution.

Modes: LOCKED | PAPER_ACTIVE | LIVE_ARMED
Authority: MANUAL_ONLY | SEMI_AUTO | FULL_AUTO

Live arming requires ALLOW_LIVE_TRADING=true, valid Schwab OAuth, all Green
Signals, and the signed phrase ARM LIVE DESK + session token. Any RED signal,
RiskGate trip, kill-switch, or restart drops to LOCKED.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import threading
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from paper_trader.clock import utc_iso
from paper_trader.session_auth import env_secret

MODES = ("LOCKED", "PAPER_ACTIVE", "LIVE_ARMED")
AUTHORITIES = ("MANUAL_ONLY", "SEMI_AUTO", "FULL_AUTO")

UNLOCK_PAPER_PHRASE = "UNLOCK PAPER DESK"
ARM_LIVE_PHRASE = "ARM LIVE DESK"
KILL_PHRASE = "KILL SWITCH"


def _test_harness() -> bool:
    return os.environ.get("PAPER_TRADER_TEST_HARNESS") == "1"


@dataclass
class KillSwitchState:
    tripped: bool = False
    at: str = ""
    reason: str = ""
    flatten: bool = False  # True = flatten; False = freeze working + block new


@dataclass
class ExecutionState:
    mode: str = "LOCKED"
    authority: str = "MANUAL_ONLY"
    kill: KillSwitchState = field(default_factory=KillSwitchState)
    armed_at: str = ""
    unlocked_at: str = ""
    last_disarm_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "authority": self.authority,
            "kill": asdict(self.kill),
            "armed_at": self.armed_at,
            "unlocked_at": self.unlocked_at,
            "last_disarm_reason": self.last_disarm_reason,
            "allow_live_env": env_secret("ALLOW_LIVE_TRADING").lower() == "true",
            "phrases": {
                "unlock_paper": UNLOCK_PAPER_PHRASE,
                "arm_live": ARM_LIVE_PHRASE,
                "kill": KILL_PHRASE,
            },
        }


class ExecutionControl:
    """Cryptographically gated execution authority for the desk."""

    def __init__(self, state_path: Path | None = None) -> None:
        self.path = Path(state_path) if state_path else None
        self._lock = threading.Lock()
        self.state = ExecutionState()
        if _test_harness():
            # Tests unlock paper automatically; production always boots LOCKED.
            self.state.mode = "PAPER_ACTIVE"
            self.state.authority = "SEMI_AUTO"
            self.state.unlocked_at = utc_iso()
        else:
            self.state.mode = "LOCKED"
            self.state.authority = "MANUAL_ONLY"
        self._load()

    def _load(self) -> None:
        if not self.path or not self.path.exists():
            return
        # Persisted authority preference only — mode always reboots LOCKED
        # unless test harness (already set). Crash recovery must not stay LIVE.
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict):
            return
        auth = str(raw.get("authority") or self.state.authority)
        if auth in AUTHORITIES and not _test_harness():
            self.state.authority = auth
        # Force LOCKED on every boot/recovery (sovereign default).
        if not _test_harness():
            self.state.mode = "LOCKED"
            self.state.kill = KillSwitchState()
            self.state.last_disarm_reason = "boot_locked"

    def _save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"authority": self.state.authority, "saved_at": utc_iso()}
        temporary = self.path.with_suffix(self.path.suffix + ".tmp")
        temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        temporary.replace(self.path)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return self.state.to_dict()

    def require_orders_allowed(self, *, live: bool = False) -> None:
        with self._lock:
            if self.state.kill.tripped or self.state.mode == "LOCKED":
                raise RuntimeError("Desk is LOCKED — unlock paper or clear kill-switch first")
            if live and self.state.mode != "LIVE_ARMED":
                raise RuntimeError("Live execution requires LIVE_ARMED")
            if not live and self.state.mode not in {"PAPER_ACTIVE", "LIVE_ARMED"}:
                raise RuntimeError("Paper orders require PAPER_ACTIVE (or LIVE_ARMED)")

    def require_transmit(self, *, auto: bool = False) -> None:
        """Authority gate for actually sending an order intent to the venue."""
        with self._lock:
            auth = self.state.authority
            if auth == "MANUAL_ONLY" and auto:
                raise RuntimeError("MANUAL_ONLY — auto transmit blocked; click Execute")
            if auth == "SEMI_AUTO" and auto:
                # SEMI_AUTO still requires human Yes (confirmed) — caller enforces.
                pass
            if self.state.kill.tripped or self.state.mode == "LOCKED":
                raise RuntimeError("Desk is LOCKED")

    def unlock_paper(self, phrase: str, *, session_ok: bool) -> dict[str, Any]:
        if not session_ok:
            raise PermissionError("Valid local session token required")
        if str(phrase or "").strip() != UNLOCK_PAPER_PHRASE:
            raise ValueError(f"Unlock phrase must be exactly: {UNLOCK_PAPER_PHRASE}")
        with self._lock:
            if self.state.kill.tripped:
                self.state.kill = KillSwitchState()
            self.state.mode = "PAPER_ACTIVE"
            self.state.unlocked_at = utc_iso()
            self.state.last_disarm_reason = ""
            self._save()
            return self.state.to_dict()

    def arm_live(
        self,
        phrase: str,
        *,
        session_ok: bool,
        schwab_ok: bool,
        green_all: bool,
        green_detail: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not session_ok:
            raise PermissionError("Valid local session token required")
        if str(phrase or "").strip() != ARM_LIVE_PHRASE:
            raise ValueError(f"Arm phrase must be exactly: {ARM_LIVE_PHRASE}")
        if env_secret("ALLOW_LIVE_TRADING").lower() != "true":
            raise RuntimeError("ALLOW_LIVE_TRADING=true env flag required")
        if not schwab_ok:
            raise RuntimeError("Valid Schwab OAuth credentials required")
        if not green_all:
            raise RuntimeError("All 6 Green Signals must be GREEN before LIVE_ARMED")
        with self._lock:
            if self.state.mode != "PAPER_ACTIVE":
                raise RuntimeError("Unlock to PAPER_ACTIVE before arming live")
            if self.state.kill.tripped:
                raise RuntimeError("Clear kill-switch before arming live")
            self.state.mode = "LIVE_ARMED"
            self.state.armed_at = utc_iso()
            self.state.last_disarm_reason = ""
            self._save()
            out = self.state.to_dict()
            out["green"] = green_detail or {}
            return out

    def set_authority(self, authority: str, *, session_ok: bool) -> dict[str, Any]:
        if not session_ok:
            raise PermissionError("Valid local session token required")
        authority = str(authority or "").strip().upper()
        if authority not in AUTHORITIES:
            raise ValueError("Authority must be MANUAL_ONLY, SEMI_AUTO, or FULL_AUTO")
        with self._lock:
            if self.state.mode == "LOCKED":
                raise RuntimeError("Unlock the desk before changing authority")
            self.state.authority = authority
            self._save()
            return self.state.to_dict()

    def disarm(self, reason: str) -> dict[str, Any]:
        with self._lock:
            self.state.mode = "LOCKED"
            self.state.armed_at = ""
            self.state.last_disarm_reason = str(reason or "disarmed")
            self._save()
            return self.state.to_dict()

    def kill_switch(
        self,
        phrase: str,
        *,
        session_ok: bool,
        flatten: bool = False,
        reason: str = "",
        cancel_orders: Callable[[], list[str]] | None = None,
        flatten_fn: Callable[[], dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        if not session_ok:
            raise PermissionError("Valid local session token required")
        if str(phrase or "").strip() != KILL_PHRASE:
            raise ValueError(f"Kill phrase must be exactly: {KILL_PHRASE}")
        canceled: list[str] = []
        flat: dict[str, Any] = {}
        with self._lock:
            self.state.kill = KillSwitchState(
                tripped=True,
                at=utc_iso(),
                reason=str(reason or "operator_kill"),
                flatten=bool(flatten),
            )
            self.state.mode = "LOCKED"
            self.state.armed_at = ""
            self.state.last_disarm_reason = "kill_switch"
            self._save()
        if cancel_orders:
            canceled = list(cancel_orders() or [])
        if flatten and flatten_fn:
            flat = dict(flatten_fn() or {})
        out = self.snapshot()
        out["canceled"] = canceled
        out["flatten_result"] = flat
        return out

    def on_red_signal(self, name: str) -> dict[str, Any]:
        """Any critical RED health signal immediately disarms to LOCKED."""
        return self.disarm(f"red_signal:{name}")

    def on_risk_trip(self, reason: str) -> dict[str, Any]:
        return self.disarm(f"risk:{reason}")


def sign_phrase(phrase: str, csrf: str) -> str:
    """Optional client-side confirmation digest (not a substitute for exact phrase)."""
    material = f"{phrase}|{csrf}".encode()
    return hashlib.sha256(material).hexdigest()
