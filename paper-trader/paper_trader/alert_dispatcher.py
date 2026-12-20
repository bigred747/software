"""Queued paper alerts. Delivery never blocks a paper fill.

Channel secrets stay in the environment. This module never prints them.
"""

from __future__ import annotations

import json
import os
import queue
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

INSTALL_ROOT = Path(__file__).resolve().parents[1]
LOG_PATH = INSTALL_ROOT / "alerts_log.jsonl"

_QUEUE: queue.Queue[dict[str, Any] | None] = queue.Queue()
_WORKER: threading.Thread | None = None
_LOCK = threading.Lock()
_SENT: list[dict[str, Any]] = []


def channel_status() -> dict[str, bool]:
    return {
        "discord": bool(os.environ.get("DISCORD_WEBHOOK_URL", "").strip()),
        "telegram": bool(os.environ.get("TELEGRAM_BOT_TOKEN", "").strip() and os.environ.get("TELEGRAM_CHAT_ID", "").strip()),
        "webhook": bool(os.environ.get("ALERT_WEBHOOK_URL", "").strip()),
    }


def format_alert(event: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    body = dict(payload or {})
    title = str(body.get("title") or event)
    color = {
        "buy": "emerald",
        "sell": "crimson",
        "prespike": "amber",
        "risk": "red",
        "test": "amber",
    }.get(str(body.get("tone") or "test"), "amber")
    text = str(body.get("text") or title)
    return {
        "event": event,
        "title": title,
        "text": text,
        "tone": color,
        "paper_only": True,
        "live_locked": True,
        "symbol": str(body.get("symbol") or ""),
        "price": body.get("price"),
    }


def _append_log(record: dict[str, Any]) -> None:
    line = json.dumps(record, ensure_ascii=True)
    with LOG_PATH.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")


def _post_json(url: str, payload: dict[str, Any]) -> str:
    data = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=4) as response:
            return f"http {response.status}"
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        return f"failed {exc.__class__.__name__}"


def _deliver(alert: dict[str, Any]) -> dict[str, Any]:
    status = channel_status()
    results = {"local": "queued"}
    if status["discord"]:
        results["discord"] = _post_json(
            os.environ["DISCORD_WEBHOOK_URL"].strip(),
            {"content": f"{alert['title']}: {alert['text']}"},
        )
    if status["telegram"]:
        token = os.environ["TELEGRAM_BOT_TOKEN"].strip()
        chat = os.environ["TELEGRAM_CHAT_ID"].strip()
        results["telegram"] = _post_json(
            f"https://api.telegram.org/bot{token}/sendMessage",
            {"chat_id": chat, "text": f"{alert['title']}: {alert['text']}"},
        )
    if status["webhook"]:
        results["webhook"] = _post_json(os.environ["ALERT_WEBHOOK_URL"].strip(), alert)
    record = dict(alert)
    record["delivery"] = results
    record["at"] = int(time.time())
    _append_log(record)
    with _LOCK:
        _SENT.append(record)
        del _SENT[:-50]
    return record


def _run() -> None:
    while True:
        item = _QUEUE.get()
        if item is None:
            return
        try:
            _deliver(item)
        except Exception:
            pass
        finally:
            _QUEUE.task_done()


def start() -> None:
    global _WORKER
    with _LOCK:
        if _WORKER and _WORKER.is_alive():
            return
        _WORKER = threading.Thread(target=_run, name="paper-alerts", daemon=True)
        _WORKER.start()


def enqueue(event: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    start()
    alert = format_alert(event, payload)
    _QUEUE.put(alert)
    return {"queued": True, "alert": alert, "channels": channel_status(), "paper_only": True}


def send_test() -> dict[str, Any]:
    queued = enqueue(
        "test",
        {
            "title": "Paper Trader test alert",
            "text": "Shadow paper. This test does not place an order. Score unread. Volume unread. Open interest unread. Delta unread. Gamma unread. Theta unread. Vega unread.",
            "tone": "test",
        },
    )
    _QUEUE.join()
    with _LOCK:
        last = dict(_SENT[-1]) if _SENT else {}
    queued["delivered"] = last
    return queued


def recent() -> list[dict[str, Any]]:
    with _LOCK:
        return [dict(item) for item in _SENT[-20:]]
