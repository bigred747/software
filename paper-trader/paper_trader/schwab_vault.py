"""Persistent Schwab vault outside the replaceable zip/app folder.

Primary durable store: %LOCALAPPDATA%\\LuxeSchwabBot\\vault\\
Also mirrors into Windows Credential Manager via wincred when available.

Never unlocks Live. Never deletes existing tokens on upgrade/extract.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import secrets
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VAULT_DIRNAME = "LuxeSchwabBot"
CREDS_NAME = "credentials.enc"
TOKENS_NAME = "tokens.enc"
CALLBACK_NAME = "callback.txt"
META_NAME = "vault_meta.json"


def vault_root() -> Path:
    """User-level vault path — never inside Documents\\Paper Trader (zip-replaceable)."""
    override = (os.environ.get("LUXE_SCHWAB_VAULT") or "").strip()
    if override:
        return Path(override).expanduser()
    local = (os.environ.get("LOCALAPPDATA") or "").strip()
    if local:
        return Path(local) / VAULT_DIRNAME / "vault"
    # Non-Windows / CI fallback (still outside the app tree).
    xdg = (os.environ.get("XDG_DATA_HOME") or "").strip()
    if xdg:
        return Path(xdg) / VAULT_DIRNAME / "vault"
    return Path.home() / ".local" / "share" / VAULT_DIRNAME / "vault"


def ensure_vault_dir() -> Path:
    root = vault_root()
    root.mkdir(parents=True, exist_ok=True)
    backups = root / "backups"
    backups.mkdir(parents=True, exist_ok=True)
    return root


def _machine_key() -> bytes:
    seed = "|".join(
        [
            sys.platform,
            os.environ.get("USERNAME") or os.environ.get("USER") or "user",
            os.environ.get("COMPUTERNAME") or os.environ.get("HOSTNAME") or "host",
            "LuxeSchwabBot-v1",
        ]
    )
    return hashlib.sha256(seed.encode("utf-8")).digest()


def _dpapi_protect(raw: bytes) -> bytes | None:
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

        crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        blob_in = DATA_BLOB(len(raw), ctypes.create_string_buffer(raw, len(raw)))
        blob_out = DATA_BLOB()
        if not crypt32.CryptProtectData(ctypes.byref(blob_in), "LuxeSchwabBot", None, None, None, 0, ctypes.byref(blob_out)):
            return None
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            kernel32.LocalFree(blob_out.pbData)
    except Exception:
        return None


def _dpapi_unprotect(raw: bytes) -> bytes | None:
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

        crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        blob_in = DATA_BLOB(len(raw), ctypes.create_string_buffer(raw, len(raw)))
        blob_out = DATA_BLOB()
        if not crypt32.CryptUnprotectData(ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)):
            return None
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            kernel32.LocalFree(blob_out.pbData)
    except Exception:
        return None


def _xor_crypt(raw: bytes, key: bytes) -> bytes:
    out = bytearray(len(raw))
    for i, b in enumerate(raw):
        out[i] = b ^ key[i % len(key)]
    return bytes(out)


def encrypt_bytes(raw: bytes) -> bytes:
    """Encrypt for vault/backup. Prefer Windows DPAPI; else keyed XOR envelope."""
    protected = _dpapi_protect(raw)
    if protected is not None:
        return b"DPAPI1:" + protected
    key = _machine_key()
    nonce = secrets.token_bytes(16)
    body = _xor_crypt(raw, hashlib.sha256(key + nonce).digest())
    mac = hashlib.sha256(key + nonce + body).digest()
    return b"XOR1:" + base64.urlsafe_b64encode(nonce + mac + body)


def decrypt_bytes(blob: bytes) -> bytes:
    if blob.startswith(b"DPAPI1:"):
        out = _dpapi_unprotect(blob[7:])
        if out is None:
            raise ValueError("DPAPI unprotect failed")
        return out
    if blob.startswith(b"XOR1:"):
        packed = base64.urlsafe_b64decode(blob[5:])
        nonce, mac, body = packed[:16], packed[16:48], packed[48:]
        key = _machine_key()
        expect = hashlib.sha256(key + nonce + body).digest()
        if not secrets.compare_digest(mac, expect):
            raise ValueError("vault MAC mismatch")
        return _xor_crypt(body, hashlib.sha256(key + nonce).digest())
    # Plain JSON fallback (legacy / test)
    return blob


def _write_enc(path: Path, payload: dict[str, Any]) -> None:
    ensure_vault_dir()
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    path.write_bytes(encrypt_bytes(raw))


def _read_enc(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        raw = decrypt_bytes(path.read_bytes())
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def load_credentials() -> dict[str, str]:
    data = _read_enc(ensure_vault_dir() / CREDS_NAME)
    return {
        "app_key": str(data.get("app_key") or data.get("SCHWAB_APP_KEY") or "").strip(),
        "app_secret": str(data.get("app_secret") or data.get("SCHWAB_APP_SECRET") or "").strip(),
        "callback_url": str(data.get("callback_url") or data.get("SCHWAB_CALLBACK_URL") or "").strip(),
    }


def save_credentials(
    *,
    app_key: str = "",
    app_secret: str = "",
    callback_url: str = "",
) -> dict[str, Any]:
    """Merge into persistent vault + Credential Manager. Never clears existing secrets with blanks."""
    ensure_vault_dir()
    cur = load_credentials()
    if app_key.strip():
        cur["app_key"] = app_key.strip()
    if app_secret.strip():
        cur["app_secret"] = app_secret.strip()
    if callback_url.strip():
        cur["callback_url"] = callback_url.strip()
    cur["updated_at"] = int(time.time())
    cur["live_locked"] = True
    _write_enc(vault_root() / CREDS_NAME, cur)
    if cur.get("callback_url"):
        (vault_root() / CALLBACK_NAME).write_text(cur["callback_url"] + "\n", encoding="utf-8")
    try:
        from paper_trader.wincred import set_app_credentials

        set_app_credentials(app_key=cur.get("app_key") or "", app_secret=cur.get("app_secret") or "")
    except Exception:
        pass
    _touch_meta("credentials_saved")
    return {"ok": True, "path": str(vault_root() / CREDS_NAME), "has_key": bool(cur.get("app_key")), "has_secret": bool(cur.get("app_secret"))}


def load_tokens() -> dict[str, Any]:
    return _read_enc(ensure_vault_dir() / TOKENS_NAME)


def save_tokens(data: dict[str, Any]) -> dict[str, Any]:
    ensure_vault_dir()
    payload = dict(data or {})
    payload["live_trading"] = False
    payload["updated_at"] = int(payload.get("updated_at") or time.time())
    _write_enc(vault_root() / TOKENS_NAME, payload)
    try:
        from paper_trader.wincred import set_token_blob

        set_token_blob(payload)
    except Exception:
        pass
    _touch_meta("tokens_saved")
    return payload


def clear_tokens_vault() -> bool:
    path = vault_root() / TOKENS_NAME
    try:
        if path.is_file():
            path.unlink()
        return True
    except OSError:
        return False


def _touch_meta(event: str) -> None:
    root = ensure_vault_dir()
    meta_path = root / META_NAME
    meta: dict[str, Any] = {}
    if meta_path.is_file():
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            meta = {}
    meta["last_event"] = event
    meta["updated_at"] = int(time.time())
    meta["live_locked"] = True
    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")


def backup_vault(*, reason: str = "pre-start") -> dict[str, Any]:
    """Encrypted snapshot before install/update/restart. Never deletes the live vault."""
    root = ensure_vault_dir()
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    name = f"vault_backup_{stamp}.json"
    dest = root / "backups" / name
    payload = {
        "reason": reason,
        "at": int(time.time()),
        "stamp": stamp,
        "credentials": load_credentials(),
        "tokens": load_tokens(),
        "callback_url": load_credentials().get("callback_url") or "",
        "live_locked": True,
        "paper_only": True,
    }
    raw = json.dumps(payload, indent=2, sort_keys=True).encode("utf-8")
    enc_path = dest.with_suffix(".json.enc")
    enc_path.write_bytes(encrypt_bytes(raw))
    # Keep a tiny plaintext index (no secrets) for operator visibility.
    index = root / "backups" / "INDEX.txt"
    line = f"{stamp} · {reason} · {enc_path.name} · LIVE LOCKED\n"
    try:
        with index.open("a", encoding="utf-8") as handle:
            handle.write(line)
    except OSError:
        pass
    _touch_meta("backup:" + reason)
    # Prune old backups (keep last 30)
    backups = sorted((root / "backups").glob("vault_backup_*.json.enc"))
    for old in backups[:-30]:
        try:
            old.unlink()
        except OSError:
            pass
    return {
        "ok": True,
        "path": str(enc_path),
        "reason": reason,
        "live_locked": True,
        "has_credentials": bool(payload["credentials"].get("app_key")),
        "has_tokens": bool(payload["tokens"].get("refresh_token") or payload["tokens"].get("access_token")),
    }


def hydrate_from_legacy(install_root: Path | None = None) -> dict[str, Any]:
    """One-way copy from install .env / schwab_tokens.json / wincred into durable vault. Never overwrites richer vault."""
    from pathlib import Path as P

    root = P(install_root) if install_root else P(__file__).resolve().parents[1]
    moved: list[str] = []
    creds = load_credentials()
    # Prefer wincred, then .env
    try:
        from paper_trader.wincred import get_app_key, get_app_secret

        key = (get_app_key() or "").strip()
        secret = (get_app_secret() or "").strip()
        if key and not creds.get("app_key"):
            creds["app_key"] = key
            moved.append("wincred_key")
        if secret and not creds.get("app_secret"):
            creds["app_secret"] = secret
            moved.append("wincred_secret")
    except Exception:
        pass
    env_path = root / ".env"
    if env_path.is_file():
        try:
            from paper_trader.schwab_env import _env_file_values, _is_real_secret

            values = _env_file_values(env_path)
            key = values.get("SCHWAB_APP_KEY") or values.get("APP_KEY") or ""
            secret = values.get("SCHWAB_APP_SECRET") or values.get("APP_SECRET") or ""
            callback = values.get("SCHWAB_CALLBACK_URL") or values.get("CALLBACK_URL") or ""
            if _is_real_secret(key) and not creds.get("app_key"):
                creds["app_key"] = key.strip()
                moved.append("env_key")
            if _is_real_secret(secret) and not creds.get("app_secret"):
                creds["app_secret"] = secret.strip()
                moved.append("env_secret")
            if callback.strip() and not creds.get("callback_url"):
                creds["callback_url"] = callback.strip()
                moved.append("env_callback")
        except Exception:
            pass
    if moved:
        save_credentials(
            app_key=creds.get("app_key") or "",
            app_secret=creds.get("app_secret") or "",
            callback_url=creds.get("callback_url") or "",
        )
    tokens = load_tokens()
    if not (tokens.get("refresh_token") or tokens.get("access_token")):
        try:
            from paper_trader.wincred import get_token_blob

            blob = get_token_blob()
            if blob.get("refresh_token") or blob.get("access_token"):
                save_tokens(blob)
                moved.append("wincred_tokens")
        except Exception:
            pass
    tok_file = root / "schwab_tokens.json"
    if tok_file.is_file() and not (load_tokens().get("refresh_token") or load_tokens().get("access_token")):
        try:
            raw = json.loads(tok_file.read_text(encoding="utf-8"))
            if isinstance(raw, dict) and (raw.get("refresh_token") or raw.get("access_token")):
                save_tokens(raw)
                moved.append("file_tokens")
        except (OSError, ValueError):
            pass
    return {"ok": True, "moved": moved, "vault": str(vault_root()), "live_locked": True}


def status() -> dict[str, Any]:
    root = vault_root()
    creds = load_credentials() if root.exists() else {"app_key": "", "app_secret": "", "callback_url": ""}
    tokens = load_tokens() if root.exists() else {}
    backups = list((root / "backups").glob("vault_backup_*.json.enc")) if (root / "backups").is_dir() else []
    return {
        "path": str(root),
        "exists": root.is_dir(),
        "has_app_key": bool(creds.get("app_key")),
        "has_app_secret": bool(creds.get("app_secret")),
        "has_callback": bool(creds.get("callback_url")),
        "has_tokens": bool(tokens.get("refresh_token") or tokens.get("access_token")),
        "backup_count": len(backups),
        "outside_app_tree": True,
        "live_locked": True,
    }


def preflight_protect(*, reason: str = "pre-start") -> dict[str, Any]:
    """Call before zip extract / FORCE-UPGRADE / desk start."""
    ensure_vault_dir()
    hydrated = hydrate_from_legacy()
    backup = backup_vault(reason=reason)
    return {
        "ok": True,
        "vault": status(),
        "hydrated": hydrated,
        "backup": backup,
        "live_locked": True,
        "detail": f"Vault protected · backup {Path(backup['path']).name} · Live locked",
    }
