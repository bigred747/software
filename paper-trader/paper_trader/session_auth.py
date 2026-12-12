"""Rotating local session bearer + CSRF for state-mutating desk APIs.

Loopback-only. Tokens never leave 127.0.0.1 and are redacted from logs.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import threading
import time
from dataclasses import dataclass

from paper_trader.clock import utc_iso

TOKEN_TTL_SEC = 12 * 60 * 60  # 12h rotate window
HEADER_BEARER = "X-Paper-Session"
HEADER_CSRF = "X-Paper-CSRF"


def _redact(value: str) -> str:
    if not value:
        return ""
    if len(value) <= 8:
        return "***"
    return value[:4] + "…" + value[-2:]


@dataclass
class SessionTokens:
    bearer: str
    csrf: str
    issued_at: float
    expires_at: float

    def to_public(self) -> dict:
        return {
            "csrf": self.csrf,
            "expires_at": self.expires_at,
            "issued_at": self.issued_at,
            "header_bearer": HEADER_BEARER,
            "header_csrf": HEADER_CSRF,
            # Bearer is returned once at mint for local UI storage — never logged.
            "bearer": self.bearer,
            "ts": utc_iso(),
        }


class SessionAuth:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._current: SessionTokens | None = None
        self.rotate()

    def rotate(self) -> SessionTokens:
        now = time.time()
        tokens = SessionTokens(
            bearer=secrets.token_urlsafe(32),
            csrf=secrets.token_urlsafe(24),
            issued_at=now,
            expires_at=now + TOKEN_TTL_SEC,
        )
        with self._lock:
            self._current = tokens
        return tokens

    def current(self) -> SessionTokens:
        with self._lock:
            assert self._current is not None
            if time.time() >= self._current.expires_at - 60:
                return self.rotate()
            return self._current

    def verify(self, bearer: str | None, csrf: str | None) -> bool:
        with self._lock:
            cur = self._current
        if cur is None:
            return False
        if time.time() >= cur.expires_at:
            return False
        if not bearer or not csrf:
            return False
        ok_b = hmac.compare_digest(str(bearer), cur.bearer)
        ok_c = hmac.compare_digest(str(csrf), cur.csrf)
        return ok_b and ok_c

    @staticmethod
    def redact_headers(headers: dict) -> dict:
        out = {}
        for key, value in headers.items():
            low = str(key).lower()
            if "auth" in low or "token" in low or "session" in low or "csrf" in low or "bearer" in low:
                out[key] = _redact(str(value))
            else:
                out[key] = value
        return out


def env_secret(name: str, default: str = "") -> str:
    """Load a secret from the environment only — never hardcode."""
    return str(os.environ.get(name) or default)
