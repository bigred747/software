#!/usr/bin/env python3
"""Scan every Paper Trader signal / Safe line against a running desk.

Usage:
  python3 tools/scan_signals.py              # http://127.0.0.1:8765
  python3 tools/scan_signals.py --port 8787
Exit 0 when desk checks pass (Schwab optional). Exit 1 on a blocking red.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request

REQUIRED_CHECKS = [
    "This computer",
    "Paper",
    "Auto",
    "Trade",
    "Ticker",
    "Chart",
    "Markets",
    "Quotes",
    "Squeeze",
    "Arrows",
    "Study",
    "Learning",
    "New process",
    "Fear and greed",
    "Zoom",
    "Timeframes",
    "Phone",
    "Breaker",
    "Ticket",
    "Broker",
    "Schwab",
    "Version",
    "Install",
]

OPTIONAL_RED = {"Schwab"}


def get_json(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=30) as response:
        return json.loads(response.read().decode("utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args(argv)
    base = f"http://{args.host}:{args.port}"
    try:
        health = get_json(base + "/api/health")
        checks = get_json(base + "/api/checks")
        safe = get_json(base + "/api/safe")
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        print("FAIL desk unreachable:", exc)
        return 1

    print("HEALTH", health)
    names = [item.get("name") for item in checks.get("items") or []]
    missing = [name for name in REQUIRED_CHECKS if name not in names]
    extra = [name for name in names if name not in REQUIRED_CHECKS]
    print(f"CHECKS ok={checks.get('ok')} count={len(names)}")
    for index, item in enumerate(checks.get("items") or [], 1):
        mark = "GREEN" if item.get("ok") else "RED"
        print(f"{index:02d} {mark:5} {item.get('name')} · {item.get('detail')}")
    print("SAFE", "safe=" + str(safe.get("safe")), "items=" + str(len(safe.get("items") or [])))
    for index, item in enumerate(safe.get("items") or [], 1):
        mark = "GREEN" if item.get("ok") else "RED"
        print(f"S{index:02d} {mark:5} [{item.get('kind')}] {item.get('name')} · {item.get('detail')}")

    blocking = [
        item.get("name")
        for item in checks.get("items") or []
        if not item.get("ok") and item.get("name") not in OPTIONAL_RED and item.get("tone") != "strict"
    ]
    if missing:
        print("FAIL missing check lines:", missing)
        return 1
    if blocking:
        print("FAIL blocking reds:", blocking)
        return 1
    if not safe.get("safe"):
        print("FAIL Safe check")
        return 1
    if extra:
        print("NOTE extra check lines:", extra)
    print("PASS all signal lines (Schwab optional)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
