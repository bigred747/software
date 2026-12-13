"""Model files as JSON with a keyed HMAC. Binary object formats are never loaded.

The key lives beside the models (or in ``PAPER_TRADER_MODEL_KEY``). A file is parsed only as JSON,
its signature is checked in constant time, and only then is the content used. A file with no
signature, a wrong one, or no key to check it against is refused.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import logging
import os
import secrets
import tempfile
from pathlib import Path
from typing import Any, Mapping

log = logging.getLogger("paper_trader.ml.store")

KEY_ENV = "PAPER_TRADER_MODEL_KEY"
KEY_FILE = "model.key"
MAX_BYTES = 5_000_000


class ModelIntegrityError(RuntimeError):
    """A model file is missing its signature, fails it, or cannot be read as JSON."""


def load_key(models_dir: Path, *, create: bool = True) -> bytes:
    """The signing key: the environment value if set, else ``model.key``, created on first use."""
    env = os.environ.get(KEY_ENV, "").strip()
    if env:
        try:
            key = bytes.fromhex(env)
        except ValueError as exc:
            raise ModelIntegrityError(f"{KEY_ENV} must be hex") from exc
        if len(key) < 16:
            raise ModelIntegrityError(f"{KEY_ENV} must hold at least 16 bytes")
        return key
    path = Path(models_dir) / KEY_FILE
    try:
        return bytes.fromhex(path.read_text(encoding="utf-8").strip())
    except FileNotFoundError:
        log.info("no model key yet", extra={"path": str(path)})
    except (OSError, ValueError) as exc:
        log.warning("model key unreadable; a new key will invalidate signed models", extra={"error": str(exc)})
    if not create:
        raise ModelIntegrityError("no model key")
    path.parent.mkdir(parents=True, exist_ok=True)
    key = secrets.token_bytes(32)
    handle, name = tempfile.mkstemp(dir=str(path.parent), prefix=".key-")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(key.hex())
        with contextlib.suppress(OSError):
            os.chmod(name, 0o600)
        os.replace(name, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(name)
        raise
    return key


def canonical(payload: Mapping[str, Any]) -> bytes:
    """Stable bytes for signing. NaN and infinity are refused so a model can never carry them."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False, ensure_ascii=True).encode("utf-8")


def sign(payload: Mapping[str, Any], key: bytes) -> str:
    return hmac.new(key, canonical(payload), hashlib.sha256).hexdigest()


def verify(payload: Mapping[str, Any], signature: str, key: bytes) -> bool:
    if not signature or not isinstance(signature, str):
        return False
    try:
        expected = sign(payload, key)
    except (TypeError, ValueError):
        return False
    return hmac.compare_digest(expected, signature)


def write_document(path: Path, payload: Mapping[str, Any], signature: str) -> Path:
    """Write ``payload`` with the signature it is given, unchanged. A bad signature is kept for audit, never repaired."""
    document = {"payload": dict(payload), "hmac": signature}
    text = json.dumps(document, sort_keys=True, indent=1, allow_nan=False)
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=str(path.parent), prefix=".model-", suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(text)
        os.replace(name, path)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(name)
        raise
    return path


def write_signed(path: Path, payload: Mapping[str, Any], key: bytes) -> Path:
    return write_document(path, payload, sign(payload, key))


def read_signed(path: Path, key: bytes) -> dict[str, Any]:
    """Return the payload of a signed model file, or raise ``ModelIntegrityError``."""
    path = Path(path)
    try:
        if path.stat().st_size > MAX_BYTES:
            raise ModelIntegrityError(f"{path.name} is too large to be a model")
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ModelIntegrityError(f"{path.name} is not readable JSON") from exc
    if not isinstance(document, dict) or not isinstance(document.get("payload"), dict):
        raise ModelIntegrityError(f"{path.name} has no payload")
    if not verify(document["payload"], str(document.get("hmac") or ""), key):
        raise ModelIntegrityError(f"{path.name} failed its HMAC check")
    return document["payload"]
