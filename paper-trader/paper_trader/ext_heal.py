"""Routes for the Self-Healing & Diagnostics panel."""

from __future__ import annotations

import secrets
import threading

from paper_trader import heal_core, watchdog_core
from paper_trader.heal_common import read_signals, step

_JOBS: dict[str, dict] = {}
_GUARD = threading.Lock()


def _healer(desk) -> heal_core.Healer:
    return heal_core.Healer(state_dir=desk.state_path.parent, desk=desk)


def _start(work) -> dict:
    with _GUARD:
        if any(not job["done"] for job in _JOBS.values()):
            raise ValueError("A repair is already running")
        _JOBS.clear()
        job_id = secrets.token_hex(6)
        job = _JOBS[job_id] = {"job": job_id, "done": False}

    def run() -> None:
        try:
            result = work()
        except Exception as exc:
            result = {"ok": False, "steps": [step("fail", "Healer", str(exc) or exc.__class__.__name__)]}
        job.update(result=result, done=True)

    threading.Thread(target=run, daemon=True, name="heal-job").start()
    return {"job": job_id}


def handle(desk, method, path, query, body):
    if not path.startswith("/api/heal/"):
        return None
    healer = _healer(desk)
    route = (method, path[len("/api/heal/"):])
    if route == ("GET", "status"):
        return {
            "llm": heal_core.llm_status(),
            "targets": sorted(heal_core.PATCH_ALLOWLIST),
            "proposals": healer.public_proposals(),
            "watchdog": watchdog_core.watchdog_status(healer.root),
            "signals": read_signals(healer.root),
        }
    if route == ("GET", "job"):
        job = _JOBS.get(str(query.get("id", "")))
        if job is None:
            raise ValueError("That repair job is gone")
        return dict(job)
    if route == ("POST", "fix"):
        text = str(body.get("text") or "").strip()
        target = str(body.get("target") or "") or None
        if not text:
            raise ValueError("Describe the problem first")
        if target and target not in heal_core.PATCH_ALLOWLIST:
            raise ValueError("That file is protected")
        client = body.get("client") if isinstance(body.get("client"), list) else []
        return _start(lambda: healer.fix(text, "user", target, client))
    if route == ("POST", "approve"):
        if body.get("approved") is not True:
            raise ValueError("Approve the patch explicitly before it is applied")
        return _start(lambda: healer.approve(str(body.get("id")), str(body.get("digest")), True))
    if route == ("POST", "reject"):
        return healer.reject(str(body.get("id")))
    if route == ("POST", "watchdog/stop"):
        if body.get("confirmed") is not True:
            raise ValueError("Confirm before stopping the watchdog")
        watchdog_core.request_stop(healer.root)
        return {"ok": True}
    return None
