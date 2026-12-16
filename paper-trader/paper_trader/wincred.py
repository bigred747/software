"""Windows Credential Manager helpers for Paper Trader Schwab secrets.

Stdlib + ctypes only (works with the bundled runtime\\python.exe).
On non-Windows hosts this module is a no-op so Linux CI/tests still pass.
Live trading stays locked — these vault slots never unlock broker orders.
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any

SERVICE = "PaperTrader"
TARGET_KEY = f"{SERVICE}/SCHWAB_APP_KEY"
TARGET_SECRET = f"{SERVICE}/SCHWAB_APP_SECRET"
TARGET_TOKENS = f"{SERVICE}/SCHWAB_TOKENS"


def available() -> bool:
    """True when Windows Credential Manager APIs can be used on this PC."""
    return sys.platform == "win32"


def _cred_write(target: str, secret: str) -> bool:
    if not available() or not secret:
        return False
    try:
        import ctypes
        from ctypes import wintypes
    except ImportError:
        return False

    class CREDENTIAL(ctypes.Structure):
        _fields_ = [
            ("Flags", wintypes.DWORD),
            ("Type", wintypes.DWORD),
            ("TargetName", wintypes.LPWSTR),
            ("Comment", wintypes.LPWSTR),
            ("LastWritten", wintypes.FILETIME),
            ("CredentialBlobSize", wintypes.DWORD),
            ("CredentialBlob", ctypes.POINTER(ctypes.c_char)),
            ("Persist", wintypes.DWORD),
            ("AttributeCount", wintypes.DWORD),
            ("Attributes", ctypes.c_void_p),
            ("TargetAlias", wintypes.LPWSTR),
            ("UserName", wintypes.LPWSTR),
        ]

    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    blob = secret.encode("utf-16-le")
    blob_buf = ctypes.create_string_buffer(blob)
    cred = CREDENTIAL()
    cred.Type = 1  # CRED_TYPE_GENERIC
    cred.TargetName = target
    cred.CredentialBlobSize = len(blob)
    cred.CredentialBlob = ctypes.cast(blob_buf, ctypes.POINTER(ctypes.c_char))
    cred.Persist = 2  # CRED_PERSIST_LOCAL_MACHINE → use ENTERPRISE(3) for roaming; LOCAL_MACHINE=2 is fine for desk
    # CRED_PERSIST_LOCAL_MACHINE = 2 may need admin; CRED_PERSIST_ENTERPRISE = 3 is user-roaming.
    # Prefer LOCAL_MACHINE=1? Actually: CRED_PERSIST_SESSION=1, LOCAL_MACHINE=2, ENTERPRISE=3.
    # Use ENTERPRISE (3) so a normal user can store without elevation.
    cred.Persist = 3
    cred.UserName = os.environ.get("USERNAME") or "PaperTrader"
    ok = advapi.CredWriteW(ctypes.byref(cred), 0)
    return bool(ok)


def _cred_read(target: str) -> str:
    if not available():
        return ""
    try:
        import ctypes
        from ctypes import wintypes
    except ImportError:
        return ""

    class CREDENTIAL(ctypes.Structure):
        _fields_ = [
            ("Flags", wintypes.DWORD),
            ("Type", wintypes.DWORD),
            ("TargetName", wintypes.LPWSTR),
            ("Comment", wintypes.LPWSTR),
            ("LastWritten", wintypes.FILETIME),
            ("CredentialBlobSize", wintypes.DWORD),
            ("CredentialBlob", ctypes.POINTER(ctypes.c_char)),
            ("Persist", wintypes.DWORD),
            ("AttributeCount", wintypes.DWORD),
            ("Attributes", ctypes.c_void_p),
            ("TargetAlias", wintypes.LPWSTR),
            ("UserName", wintypes.LPWSTR),
        ]

    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    ptr = ctypes.POINTER(CREDENTIAL)()
    if not advapi.CredReadW(target, 1, 0, ctypes.byref(ptr)):
        return ""
    try:
        cred = ptr.contents
        size = int(cred.CredentialBlobSize)
        if size <= 0 or not cred.CredentialBlob:
            return ""
        raw = ctypes.string_at(cred.CredentialBlob, size)
        # Stored as UTF-16-LE by CredWrite above; also accept UTF-8 from older writers.
        try:
            return raw.decode("utf-16-le").rstrip("\x00")
        except UnicodeDecodeError:
            return raw.decode("utf-8", errors="ignore").rstrip("\x00")
    finally:
        advapi.CredFree(ptr)


def _cred_delete(target: str) -> bool:
    if not available():
        return False
    try:
        import ctypes

        advapi = ctypes.WinDLL("advapi32", use_last_error=True)
        return bool(advapi.CredDeleteW(target, 1, 0))
    except Exception:
        return False


def get_app_key() -> str:
    return _cred_read(TARGET_KEY).strip()


def get_app_secret() -> str:
    return _cred_read(TARGET_SECRET).strip()


def set_app_credentials(app_key: str = "", app_secret: str = "") -> dict[str, bool]:
    """Write App Key / Secret into Credential Manager when non-empty real values are provided."""
    result = {"key": False, "secret": False, "available": available()}
    if app_key.strip():
        result["key"] = _cred_write(TARGET_KEY, app_key.strip())
    if app_secret.strip():
        result["secret"] = _cred_write(TARGET_SECRET, app_secret.strip())
    return result


def get_token_blob() -> dict[str, Any]:
    raw = _cred_read(TARGET_TOKENS)
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def set_token_blob(data: dict[str, Any]) -> bool:
    if not isinstance(data, dict):
        return False
    # Never persist a live_trading unlock flag — vault mirrors paper-only prefs.
    payload = dict(data)
    payload["live_trading"] = False
    try:
        text = json.dumps(payload, separators=(",", ":"), sort_keys=True)
    except (TypeError, ValueError):
        return False
    return _cred_write(TARGET_TOKENS, text)


def clear_tokens() -> bool:
    return _cred_delete(TARGET_TOKENS)


def status() -> dict[str, Any]:
    """Safe status for doctor / schwab-status (no secret values)."""
    key = get_app_key()
    secret = get_app_secret()
    tokens = get_token_blob()
    return {
        "available": available(),
        "platform": sys.platform,
        "has_app_key": bool(key),
        "has_app_secret": bool(secret),
        "key_len": len(key),
        "secret_len": len(secret),
        "has_token_blob": bool(tokens.get("refresh_token") or tokens.get("access_token")),
        "targets": [TARGET_KEY, TARGET_SECRET, TARGET_TOKENS],
    }
