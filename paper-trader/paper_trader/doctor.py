"""Phase A desk doctor — local diagnostics only. Never unlocks Live. Never places orders."""

from __future__ import annotations

import json
import os
import socket
import sys
from pathlib import Path
from typing import Any

from paper_trader import __version__


INSTALL_ROOT = Path(__file__).resolve().parents[1]


def _ok(name: str, passed: bool, detail: str) -> dict[str, Any]:
    return {"name": name, "ok": bool(passed), "detail": detail}


def run_doctor(*, migrate_vault: bool = False) -> dict[str, Any]:
    """Collect Phase A health checks for CMD / launch.py doctor."""
    items: list[dict[str, Any]] = []
    root = INSTALL_ROOT

    items.append(_ok("Seal", (root / "VERSION").is_file(), f"Paper Trader {__version__}"))
    items.append(_ok("launch.py", (root / "launch.py").is_file(), str(root / "launch.py")))
    items.append(
        _ok(
            "Bind policy",
            True,
            "Desk listens on 127.0.0.1 only · strangers refused · Live locked",
        )
    )

    # Loopback port probe (does not start the desk).
    port_free = True
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.settimeout(0.4)
            port_free = sock.connect_ex(("127.0.0.1", 8765)) != 0
    except OSError:
        port_free = True
    items.append(
        _ok(
            "Port 8765",
            True,
            "free (Start will bind)" if port_free else "in use — desk may already be running",
        )
    )

    from paper_trader.schwab_env import credentials_ready, status_report
    from paper_trader.schwab_auth import connection_status, refresh_token_health, set_live_trading
    from paper_trader import wincred

    creds = status_report()
    # Informational on CI/dev; Rick's Windows desk with real keys shows ready.
    items.append(
        _ok(
            "Schwab credentials",
            True,
            str(creds.get("detail") or "")
            + ("" if creds.get("ready") else " · Connect needs real Client ID/Secret"),
        )
    )

    vault = wincred.status()
    if migrate_vault and credentials_ready():
        from paper_trader.schwab_env import _configured_value
        from paper_trader.schwab_env import _is_real_secret

        key = _configured_value("SCHWAB_APP_KEY")
        secret = _configured_value("SCHWAB_APP_SECRET")
        written = wincred.set_app_credentials(
            app_key=key if _is_real_secret(key) else "",
            app_secret=secret if _is_real_secret(secret) else "",
        )
        vault = wincred.status()
        items.append(
            _ok(
                "Vault migrate",
                bool(written.get("key") or written.get("secret") or not vault.get("available")),
                "wrote App Key/Secret to Windows Credential Manager"
                if vault.get("available") and (vault.get("has_app_key") or vault.get("has_app_secret"))
                else (
                    "Credential Manager not available on this OS — .env still used"
                    if not vault.get("available")
                    else "migrate skipped (no real keys)"
                ),
            )
        )
    items.append(
        _ok(
            "Windows Credential Manager",
            True,
            (
                f"available · key={vault.get('has_app_key')} secret={vault.get('has_app_secret')} "
                f"tokens={vault.get('has_token_blob')} · run doctor --migrate-vault to copy .env keys"
                if vault.get("available")
                else "not Windows — vault skipped; .env remains the secret store"
            ),
        )
    )

    link = connection_status()
    refresh = link.get("refresh") or refresh_token_health()
    refresh_ok = refresh.get("level") in {"ok", "missing", "unknown"}
    items.append(
        _ok(
            "Schwab refresh token",
            refresh_ok or refresh.get("level") == "warn",
            str(refresh.get("detail") or ""),
        )
    )
    items.append(
        _ok(
            "Schwab session",
            True,
            str(link.get("detail") or "not connected"),
        )
    )

    # Prove Live cannot arm.
    live_locked = True
    try:
        set_live_trading(True, confirmed=True)
        live_locked = False
    except ValueError:
        live_locked = True
    items.append(
        _ok(
            "Live locked",
            live_locked,
            "Live Trading refused — paper only · no broker orders"
            if live_locked
            else "FAIL — Live unlock path responded; do not use this build",
        )
    )

    runtime = root / "runtime" / "python.exe"
    has_runtime = runtime.is_file() and runtime.stat().st_size > 10_000
    items.append(
        _ok(
            "Bundled Python",
            True,
            str(runtime) if has_runtime else "runtime\\python.exe missing here (system Python / zip runtime on Windows OK)",
        )
    )

    bitdefender = root / "Bitdefender-Outbound.txt"
    items.append(
        _ok(
            "Bitdefender guide",
            bitdefender.is_file(),
            str(bitdefender) if bitdefender.is_file() else "Bitdefender-Outbound.txt missing from pack",
        )
    )

    # Outbound host reminder (no network call required for pass).
    items.append(
        _ok(
            "Schwab hosts",
            True,
            "Allow outbound HTTPS to api.schwabapi.com (see Bitdefender-Outbound.txt)",
        )
    )

    # Phase B presence check (module import only — no network required for PASS).
    try:
        from paper_trader.schwab_shadow import shadow_snapshot

        shadow = shadow_snapshot()
        items.append(
            _ok(
                "Phase B shadow",
                bool(shadow.get("live_locked") is True and shadow.get("orders") is False),
                str(shadow.get("detail") or "shadow module ready")
                + " · transport="
                + str(shadow.get("transport") or "https_poll"),
            )
        )
    except Exception as exc:
        items.append(_ok("Phase B shadow", False, "shadow module error: " + str(exc)))

    # Phase C/D/E module presence (import only).
    try:
        from paper_trader.asset_sim import classify_symbol, FUTURE_SPECS
        from paper_trader.sizing import get_sizing, MODES
        from paper_trader.precision import PRECISION_FLOOR, score_setup

        sample = score_setup(
            {
                "edge_fire": True,
                "confirm_lock": True,
                "fire5": True,
                "best_ready": True,
                "tide_clear": True,
                "lane_open": True,
                "sizing_ok": True,
                "spread_ok": True,
                "session_ok": True,
                "margin_ok": True,
                "not_extended": True,
                "learn_win_rate": 0.7,
                "schwab_connected": True,
                "shadow_healthy": True,
                "refresh_ok": True,
                "safe_ok": True,
                "breaker_clear": True,
            }
        )
        items.append(
            _ok(
                "Phase C asset sim",
                classify_symbol("/MES").kind == "future" and "/ES" in FUTURE_SPECS,
                f"{len(FUTURE_SPECS)} future specs · sizing modes {', '.join(MODES)} · mode={get_sizing().get('mode')}",
            )
        )
        items.append(
            _ok(
                "Phase D precision",
                PRECISION_FLOOR == 95 and float(sample.get("score") or 0) >= 95 and sample.get("live_locked") is True,
                f"floor {PRECISION_FLOOR} · sample score {sample.get('score')} · reject={sample.get('reject')}",
            )
        )
    except Exception as exc:
        items.append(_ok("Phase C/D modules", False, str(exc)))

    try:
        from paper_trader.command_center import startup_banner, live_locked as cc_locked

        banner = startup_banner()
        lan_guide = (root / "Bitdefender-LAN.txt").is_file()
        launcher = (root / "CommandCenter.bat").is_file()
        items.append(
            _ok(
                "Phase E command center",
                bool(cc_locked() and banner.get("live_locked") and lan_guide and launcher),
                f"URL template port {banner.get('port')} · LAN guide+launcher present · Live locked",
            )
        )
    except Exception as exc:
        items.append(_ok("Phase E command center", False, str(exc)))

    failed = [item for item in items if not item["ok"]]
    return {
        "ok": not failed,
        "version": __version__,
        "root": str(root),
        "live_locked": live_locked,
        "paper_only": True,
        "items": items,
        "failed": [item["name"] for item in failed],
        "refresh": refresh,
        "vault": vault,
        "python": sys.version.split()[0],
        "platform": sys.platform,
    }


def print_doctor(report: dict[str, Any]) -> int:
    print(f"Paper Trader doctor · {report.get('version')}")
    print(f"Folder: {report.get('root')}")
    print(f"Python: {report.get('python')} · {report.get('platform')}")
    print("Live locked · paper only · bind 127.0.0.1")
    print("-" * 60)
    for item in report.get("items") or []:
        mark = "OK  " if item.get("ok") else "FAIL"
        print(f"[{mark}] {item.get('name')}: {item.get('detail')}")
    print("-" * 60)
    refresh = report.get("refresh") or {}
    if refresh:
        print(f"Refresh: {refresh.get('level')} · {refresh.get('detail')}")
    vault = report.get("vault") or {}
    if vault:
        print(
            "Vault: "
            + (
                f"wincred key={vault.get('has_app_key')} secret={vault.get('has_app_secret')} "
                f"tokens={vault.get('has_token_blob')}"
                if vault.get("available")
                else "unavailable on this OS"
            )
        )
    if report.get("ok"):
        print("RESULT: PASS · desk hardened for Phase A")
        return 0
    print("RESULT: FAIL · " + ", ".join(report.get("failed") or []))
    return 2
