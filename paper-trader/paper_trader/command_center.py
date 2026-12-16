"""Phase E — Windows 11 + iPhone Wi-Fi Command Center.

FastAPI bound to 0.0.0.0 with PIN/token auth.
Controls paper desk status only — Live trading stays LOCKED.
Never places broker live orders.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import socket
import ssl
import time
from pathlib import Path
from typing import Any

INSTALL_ROOT = Path(__file__).resolve().parents[1]
PIN_PATH = INSTALL_ROOT / "command_center_pin.json"
STATE_PATH = INSTALL_ROOT / "command_center_state.json"
DEFAULT_PORT = 8787

# In-memory control plane (paper only)
_STATE: dict[str, Any] = {
    "running": False,
    "paused": False,
    "kill": False,
    "flatten_request": False,
    "live_locked": True,
    "updated": 0,
}


def live_locked() -> bool:
    return True


def lan_ipv4() -> str:
    """Best-effort Windows/LAN IPv4 (non-loopback)."""
    env = os.environ.get("PAPER_LAN_IP", "").strip()
    if env:
        return env
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.settimeout(0.4)
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        sock.close()
        if ip and not ip.startswith("127."):
            return ip
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127."):
                return ip
    except OSError:
        pass
    return "127.0.0.1"


def ensure_pin(pin: str | None = None) -> dict[str, Any]:
    """Create or load Command Center PIN (hashed)."""
    if PIN_PATH.is_file() and not pin:
        try:
            data = json.loads(PIN_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("pin_sha256"):
                return data
        except (OSError, json.JSONDecodeError):
            pass
    raw = str(pin or "").strip() or secrets.token_hex(3)  # 6 hex chars
    salt = secrets.token_hex(8)
    digest = hashlib.sha256(f"{salt}:{raw}".encode("utf-8")).hexdigest()
    data = {
        "pin_sha256": digest,
        "salt": salt,
        "pin_hint": raw[:1] + "…" if len(raw) > 1 else "*",
        "created": int(time.time()),
        "live_locked": True,
    }
    # Store plaintext once for first-run print only (local desk). Operator rotates via env.
    data["pin_once"] = raw
    PIN_PATH.write_text(json.dumps({k: v for k, v in data.items() if k != "pin_once"}, indent=2) + "\n", encoding="utf-8")
    return data


def verify_pin(pin: str) -> bool:
    try:
        data = json.loads(PIN_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = ensure_pin()
    salt = str(data.get("salt") or "")
    expected = str(data.get("pin_sha256") or "")
    got = hashlib.sha256(f"{salt}:{str(pin or '')}".encode("utf-8")).hexdigest()
    return hmac.compare_digest(got, expected)


def load_control() -> dict[str, Any]:
    out = dict(_STATE)
    if STATE_PATH.is_file():
        try:
            raw = json.loads(STATE_PATH.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                out.update(raw)
        except (OSError, json.JSONDecodeError):
            pass
    out["live_locked"] = True
    return out


def save_control(**kwargs: Any) -> dict[str, Any]:
    cur = load_control()
    for key, value in kwargs.items():
        if key == "live_locked":
            continue
        cur[key] = value
    cur["live_locked"] = True
    cur["updated"] = int(time.time())
    _STATE.clear()
    _STATE.update(cur)
    STATE_PATH.write_text(json.dumps(cur, indent=2) + "\n", encoding="utf-8")
    return cur


def ascii_qr(url: str) -> str:
    """Minimal QR via optional qrcode lib; else printable URL block."""
    try:
        import qrcode  # type: ignore

        qr = qrcode.QRCode(border=1)
        qr.add_data(url)
        qr.make(fit=True)
        matrix = qr.get_matrix()
        lines = []
        for row in matrix:
            lines.append("".join("██" if cell else "  " for cell in row))
        return "\n".join(lines)
    except Exception:
        box = [
            "┌────────────────────────────┐",
            "│  iPhone Wi-Fi Command URL  │",
            "│  (QR lib optional)         │",
            f"│  {url[:26]:<26}│",
            "└────────────────────────────┘",
            url,
        ]
        return "\n".join(box)


def startup_banner(host: str | None = None, port: int = DEFAULT_PORT, *, tls: bool = False) -> dict[str, Any]:
    ip = host or lan_ipv4()
    scheme = "https" if tls else "http"
    url = f"{scheme}://{ip}:{port}/"
    pin_info = ensure_pin(os.environ.get("PAPER_CC_PIN"))
    pin_once = pin_info.get("pin_once") or os.environ.get("PAPER_CC_PIN") or "(see command_center_pin.json rotate)"
    qr = ascii_qr(url)
    return {
        "lan_ip": ip,
        "port": port,
        "url": url,
        "qr": qr,
        "pin": pin_once,
        "live_locked": True,
        "tailscale": (
            "Optional remote: install Tailscale on Windows + iPhone, then open "
            f"http://<tailscale-windows-ip>:{port}/ from cellular."
        ),
        "bitdefender": (
            "Bitdefender → Firewall → Add rule → Allow inbound TCP "
            f"{port} on Private/Wi-Fi for python.exe / CommandCenter.bat"
        ),
    }


def build_app():
    """Build FastAPI app. Raises ImportError if fastapi missing."""
    from fastapi import Depends, FastAPI, Header, HTTPException
    from fastapi.responses import HTMLResponse, JSONResponse
    from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

    from paper_trader.precision import PRECISION_FLOOR, process_memory_summary, score_setup
    from paper_trader.sizing import get_sizing
    from paper_trader import __version__

    ensure_pin(os.environ.get("PAPER_CC_PIN"))
    app = FastAPI(title="Paper Trader Command Center", version=__version__)
    security = HTTPBearer(auto_error=False)

    def _auth(
        authorization: HTTPAuthorizationCredentials | None = Depends(security),
        x_paper_pin: str | None = Header(default=None, alias="X-Paper-Pin"),
    ) -> None:
        token = ""
        if authorization and authorization.credentials:
            token = authorization.credentials
        if x_paper_pin:
            token = x_paper_pin
        if not verify_pin(token):
            raise HTTPException(status_code=401, detail="Bad PIN · Command Center locked")

    @app.get("/", response_class=HTMLResponse)
    def home() -> str:
        banner = startup_banner()
        return _HTML.format(
            version=__version__,
            url=banner["url"],
            floor=PRECISION_FLOOR,
        )

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "ok": True,
            "version": __version__,
            "live_locked": True,
            "paper_only": True,
            "control": load_control(),
            "lan": lan_ipv4(),
        }

    @app.get("/api/banner")
    def banner() -> dict[str, Any]:
        return startup_banner()

    @app.get("/api/status")
    def status(_: None = Depends(_auth)) -> dict[str, Any]:
        from paper_trader.schwab_auth import connection_status
        from paper_trader.doctor import run_doctor
        from paper_trader.schwab_vault import status as vault_status

        try:
            from paper_trader.schwab_shadow import shadow_snapshot

            shadow = shadow_snapshot()
        except Exception as exc:  # noqa: BLE001
            shadow = {"ok": False, "detail": str(exc)}
        try:
            doctor = run_doctor()
        except Exception as exc:  # noqa: BLE001
            doctor = {"ok": False, "all_green": False, "banner": "FAIL", "detail": str(exc)}
        return {
            "version": __version__,
            "live_locked": True,
            "control": load_control(),
            "sizing": get_sizing(),
            "precision": process_memory_summary(),
            "schwab": connection_status(),
            "shadow": shadow,
            "vault": vault_status(),
            "all_green": bool(doctor.get("all_green")),
            "doctor_banner": doctor.get("banner"),
            "floor": PRECISION_FLOOR,
        }

    @app.post("/api/start")
    def start(_: None = Depends(_auth)) -> dict[str, Any]:
        return save_control(running=True, paused=False, kill=False)

    @app.post("/api/pause")
    def pause(_: None = Depends(_auth)) -> dict[str, Any]:
        return save_control(paused=True)

    @app.post("/api/resume")
    def resume(_: None = Depends(_auth)) -> dict[str, Any]:
        return save_control(paused=False, kill=False)

    @app.post("/api/kill")
    def kill(_: None = Depends(_auth)) -> dict[str, Any]:
        """Emergency kill-switch / flatten request — paper only."""
        return save_control(kill=True, paused=True, flatten_request=True, running=False)

    @app.post("/api/flatten")
    def flatten(_: None = Depends(_auth)) -> dict[str, Any]:
        return save_control(flatten_request=True, paused=True)

    @app.post("/api/precision/score")
    def precision_score(body: dict[str, Any], _: None = Depends(_auth)) -> dict[str, Any]:
        return score_setup(body)

    @app.get("/api/live")
    def live_refused(_: None = Depends(_auth)) -> JSONResponse:
        return JSONResponse(
            status_code=403,
            content={
                "ok": False,
                "live_locked": True,
                "detail": "Phase F gated · Live trading refused until shadow validation + manual arm",
            },
        )

    return app


_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover"/>
<meta name="apple-mobile-web-app-capable" content="yes"/>
<meta name="apple-mobile-web-app-title" content="Paper CC"/>
<title>Paper Trader Command Center {version}</title>
<style>
:root {{
  --bg:#0b0f14; --panel:#121821; --ink:#e8eef6; --muted:#8b9bb0;
  --good:#3dd68c; --bad:#ff6b6b; --accent:#5b9fd4; --line:#1e2a38;
}}
* {{ box-sizing:border-box; }}
body {{
  margin:0; font-family:"Segoe UI",system-ui,sans-serif;
  background:radial-gradient(1200px 600px at 10% -10%,#1a2740 0%,var(--bg) 55%);
  color:var(--ink); min-height:100vh; padding:20px;
}}
header {{ margin-bottom:20px; }}
h1 {{ font-size:1.45rem; margin:0 0 6px; letter-spacing:.02em; }}
.sub {{ color:var(--muted); font-size:.92rem; }}
.grid {{ display:grid; gap:14px; grid-template-columns:1fr; max-width:560px; }}
.card {{
  background:linear-gradient(180deg,var(--panel),#0e141c);
  border:1px solid var(--line); border-radius:14px; padding:16px;
}}
label {{ display:block; font-size:.8rem; color:var(--muted); margin-bottom:6px; }}
input {{
  width:100%; padding:12px 14px; border-radius:10px; border:1px solid var(--line);
  background:#0a1018; color:var(--ink); font-size:1rem;
}}
.row {{ display:flex; flex-wrap:wrap; gap:8px; margin-top:12px; }}
button {{
  flex:1 1 120px; padding:12px 14px; border-radius:10px; border:0;
  background:var(--accent); color:#041018; font-weight:650; font-size:.95rem;
}}
button.quiet {{ background:#243044; color:var(--ink); }}
button.danger {{ background:var(--bad); color:#1a0505; }}
#status {{ white-space:pre-wrap; font-size:.88rem; color:var(--muted); min-height:4.5em; }}
.badge {{ display:inline-block; padding:3px 8px; border-radius:999px; background:#1c2b1f; color:var(--good); font-size:.75rem; }}
.badge.bad {{ background:#2b1818; color:var(--bad); }}
.badge.warn {{ background:#2b2618; color:#ffd166; }}
</style>
</head>
<body>
<header>
  <h1>Paper Trader · Command Center</h1>
  <p class="sub">{version} · Live locked · Precision floor {floor} · <span id="badge" class="badge bad">PIN needed</span> · <span id="allgreen" class="badge warn">All-Green pending</span></p>
</header>
<div class="grid">
  <section class="card">
    <label for="pin">PIN / token</label>
    <input id="pin" type="password" inputmode="numeric" autocomplete="one-time-code" placeholder="Enter PIN"/>
    <div class="row">
      <button type="button" id="refresh">Refresh status</button>
      <button type="button" class="quiet" id="start">Start</button>
      <button type="button" class="quiet" id="pause">Pause</button>
      <button type="button" class="danger" id="kill">Kill / Flatten</button>
    </div>
  </section>
  <section class="card">
    <strong>Status</strong>
    <p id="status">Enter PIN, then Refresh. Desk stays paper-only. Live Phase F gated.</p>
  </section>
  <section class="card">
    <strong>iPhone</strong>
    <p class="sub">Open {url} on Safari → Share → Add to Home Screen. Same Wi-Fi as this PC. Optional Tailscale for cellular.</p>
  </section>
</div>
<script>
const $ = (id) => document.getElementById(id);
function headers() {{
  const pin = ($("pin").value || "").trim();
  return {{ "Content-Type": "application/json", "X-Paper-Pin": pin, "Authorization": "Bearer " + pin }};
}}
async function call(path, method) {{
  const res = await fetch(path, {{ method: method || "GET", headers: headers() }});
  const text = await res.text();
  let data; try {{ data = JSON.parse(text); }} catch {{ data = {{ raw: text }}; }}
  if (!res.ok) throw new Error((data && data.detail) || text || res.status);
  return data;
}}
async function refresh() {{
  try {{
    const data = await call("/api/status");
    $("badge").textContent = "Live locked · paper";
    $("badge").className = "badge";
    const ag = $("allgreen");
    if (ag) {{
      if (data.all_green) {{ ag.textContent = "ALL GREEN"; ag.className = "badge"; }}
      else {{ ag.textContent = data.doctor_banner || "warnings"; ag.className = "badge warn"; }}
    }}
    $("status").textContent = JSON.stringify(data, null, 2);
  }} catch (err) {{
    $("badge").textContent = "auth / error";
    $("badge").className = "badge bad";
    $("status").textContent = String(err.message || err);
  }}
}}
$("refresh").onclick = refresh;
$("start").onclick = async () => {{ await call("/api/start", "POST"); refresh(); }};
$("pause").onclick = async () => {{ await call("/api/pause", "POST"); refresh(); }};
$("kill").onclick = async () => {{
  if (!confirm("Emergency kill + flatten request? Paper only.")) return;
  await call("/api/kill", "POST"); refresh();
}};
</script>
</body>
</html>
"""


def main(argv: list[str] | None = None) -> int:
    """CLI entry: print banner and run uvicorn."""
    import argparse

    parser = argparse.ArgumentParser(description="Paper Trader Command Center (Phase E)")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--tls-cert", default="", help="Optional PEM cert for HTTPS")
    parser.add_argument("--tls-key", default="", help="Optional PEM key for HTTPS")
    parser.add_argument("--pin", default="", help="Set/reset PIN")
    parser.add_argument("--banner-only", action="store_true")
    args = parser.parse_args(argv)

    if args.pin:
        ensure_pin(args.pin)
    tls = bool(args.tls_cert and args.tls_key)
    banner = startup_banner(port=args.port, tls=tls)
    print("=== Paper Trader Command Center ===")
    print(f"Version folder: {INSTALL_ROOT}")
    print(f"iPhone Wi-Fi URL: {banner['url']}")
    print(f"PIN: {banner['pin']}")
    print("Live trading: LOCKED (Phase F gated)")
    print()
    print(banner["qr"])
    print()
    print("Bitdefender:", banner["bitdefender"])
    print(banner["tailscale"])
    if args.banner_only:
        return 0

    try:
        import uvicorn
    except ImportError:
        print("Install deps: pip install fastapi uvicorn qrcode")
        return 1

    app = build_app()
    kwargs: dict[str, Any] = {"host": args.host, "port": args.port, "log_level": "info"}
    if tls:
        kwargs["ssl_certfile"] = args.tls_cert
        kwargs["ssl_keyfile"] = args.tls_key
    print(f"Serving on {args.host}:{args.port} …")
    uvicorn.run(app, **kwargs)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
