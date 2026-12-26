"""Schwab OAuth connect + local token store. No broker order placement."""

from __future__ import annotations

import base64
import json
import secrets
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from paper_trader.schwab_env import (
    ENV_PATH,
    _configured_value,
    credentials_ready,
    load_dotenv,
)

INSTALL_ROOT = Path(__file__).resolve().parents[1]
TOKEN_PATH = INSTALL_ROOT / "schwab_tokens.json"


def _token_path_from_env() -> None:
    """Honor SCHWAB_TOKEN_PATH when set. The working default stays schwab_tokens.json."""
    global TOKEN_PATH
    load_dotenv()
    raw = ""
    try:
        from paper_trader.schwab_env import _configured_value

        raw = _configured_value("SCHWAB_TOKEN_PATH")
    except Exception:
        raw = ""
    if not raw:
        import os

        raw = os.environ.get("SCHWAB_TOKEN_PATH", "").strip()
    if raw and raw not in {"./secrets/schwab_token.json", "secrets/schwab_token.json"}:
        TOKEN_PATH = Path(raw)
    elif raw:
        target = INSTALL_ROOT / "secrets" / "schwab_token.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        TOKEN_PATH = target


_token_path_from_env()
# Session only. A desk restart returns to paper. Disk never restores this flag.
_LIVE_ARMED = False

AUTH_URL = "https://api.schwabapi.com/v1/oauth/authorize"
TOKEN_URL = "https://api.schwabapi.com/v1/oauth/token"
# Soft refresh skew so the desk renews before Schwab rejects the access token.
REFRESH_SKEW_SEC = 60


def _callback_url() -> str:
    load_dotenv()
    return _configured_value("SCHWAB_CALLBACK_URL") or "https://127.0.0.1"


def _app_key() -> str:
    load_dotenv()
    return _configured_value("SCHWAB_APP_KEY")


def _app_secret() -> str:
    load_dotenv()
    return _configured_value("SCHWAB_APP_SECRET")


# Schwab refresh tokens are typically valid ~7 days from issue/refresh.
REFRESH_TOKEN_TTL_SEC = 7 * 24 * 3600
REFRESH_WARN_SEC = 2 * 24 * 3600  # warn when fewer than 2 days remain


def _default_store() -> dict[str, Any]:
    return {
        "access_token": "",
        "refresh_token": "",
        "token_type": "Bearer",
        "expires_at": 0,
        "refresh_token_at": 0,
        "market_data": False,
        "live_trading": False,
        "updated_at": 0,
        "last_error": "",
    }


def _normalize_store(raw: dict[str, Any]) -> dict[str, Any]:
    data = _default_store()
    for key in data:
        if key in raw:
            data[key] = raw[key]
    data["market_data"] = bool(data.get("market_data"))
    # Max Safe: never restore a live_trading unlock from disk or vault.
    data["live_trading"] = False
    try:
        data["expires_at"] = int(data.get("expires_at") or 0)
    except (TypeError, ValueError):
        data["expires_at"] = 0
    try:
        data["refresh_token_at"] = int(data.get("refresh_token_at") or 0)
    except (TypeError, ValueError):
        data["refresh_token_at"] = 0
    try:
        data["updated_at"] = int(data.get("updated_at") or 0)
    except (TypeError, ValueError):
        data["updated_at"] = 0
    data["access_token"] = str(data.get("access_token") or "")
    data["refresh_token"] = str(data.get("refresh_token") or "")
    data["last_error"] = str(data.get("last_error") or "")
    # Legacy files: approximate refresh age from updated_at when missing.
    if data["refresh_token"] and not data["refresh_token_at"]:
        data["refresh_token_at"] = data["updated_at"] or int(time.time())
    return data


def load_store(path: Path | None = None) -> dict[str, Any]:
    target = path if path is not None else TOKEN_PATH
    file_data = _default_store()
    if target.is_file():
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                file_data = _normalize_store(raw)
        except (OSError, ValueError):
            pass
    candidates: list[dict[str, Any]] = [file_data]
    # Durable %LOCALAPPDATA%\LuxeSchwabBot\vault (survives zip replace).
    try:
        from paper_trader.schwab_vault import load_tokens as load_durable_tokens

        durable = load_durable_tokens()
        if isinstance(durable, dict) and (durable.get("refresh_token") or durable.get("access_token")):
            candidates.append(_normalize_store(durable))
    except Exception:
        pass
    # Phase A: Windows Credential Manager token blob.
    try:
        from paper_trader.wincred import get_token_blob

        vault = get_token_blob()
        if isinstance(vault, dict) and (vault.get("refresh_token") or vault.get("access_token")):
            candidates.append(_normalize_store(vault))
    except Exception:
        pass
    # Prefer the newest store by updated_at (never drop a richer refresh token).
    best = max(candidates, key=lambda item: int(item.get("updated_at") or 0))
    if best.get("refresh_token") or best.get("access_token"):
        return best
    return file_data


def save_store(data: dict[str, Any], path: Path | None = None) -> dict[str, Any]:
    target = path if path is not None else TOKEN_PATH
    payload = _normalize_store({**_default_store(), **data})
    now = int(time.time())
    payload["updated_at"] = now
    payload["live_trading"] = False
    # Stamp refresh_token_at whenever the refresh token value changes or is first set.
    previous = _default_store()
    if target.is_file():
        try:
            raw = json.loads(target.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                previous = _normalize_store(raw)
        except (OSError, ValueError):
            pass
    if payload.get("refresh_token") and payload.get("refresh_token") != previous.get("refresh_token"):
        payload["refresh_token_at"] = now
    elif payload.get("refresh_token") and not payload.get("refresh_token_at"):
        payload["refresh_token_at"] = now
    target.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    try:
        from paper_trader.wincred import set_token_blob

        set_token_blob(payload)
    except Exception:
        pass
    try:
        from paper_trader.schwab_vault import save_tokens as save_durable_tokens

        save_durable_tokens(payload)
    except Exception:
        pass
    return payload


def clear_tokens(path: Path | None = None, *, keep_prefs: bool = True) -> dict[str, Any]:
    next_data = _default_store()
    if keep_prefs:
        next_data["market_data"] = False
        next_data["live_trading"] = False
    try:
        from paper_trader.wincred import clear_tokens as clear_vault_tokens

        clear_vault_tokens()
    except Exception:
        pass
    try:
        from paper_trader.schwab_vault import clear_tokens_vault, backup_vault

        backup_vault(reason="clear-tokens")
        clear_tokens_vault()
    except Exception:
        pass
    return save_store(next_data, path)


def refresh_token_health(store: dict[str, Any] | None = None) -> dict[str, Any]:
    """Proactive Schwab refresh-token lifecycle (~7 days). Live stays locked."""
    data = store if store is not None else load_store()
    has_refresh = bool(data.get("refresh_token"))
    stamped = int(data.get("refresh_token_at") or data.get("updated_at") or 0)
    now = int(time.time())
    age = max(0, now - stamped) if stamped else 0
    remaining = max(0, REFRESH_TOKEN_TTL_SEC - age) if has_refresh and stamped else 0
    level = "missing"
    detail = "No Schwab refresh token yet. Press Connect to sign in (paper only · Live locked)."
    if has_refresh and stamped:
        days = remaining / 86400
        if remaining <= 0:
            level = "expired"
            detail = "Schwab refresh token likely expired (~7 days). Press Connect and sign in again."
        elif remaining <= REFRESH_WARN_SEC:
            level = "warn"
            detail = f"Schwab refresh token renew soon · ~{days:.1f} days left. Press Connect before it dies."
        else:
            level = "ok"
            detail = f"Schwab refresh token healthy · ~{days:.1f} days left until re-auth."
    elif has_refresh:
        level = "unknown"
        detail = "Schwab refresh token present but age unknown. Connect once to stamp the clock."
    return {
        "level": level,
        "detail": detail,
        "has_refresh": has_refresh,
        "refresh_token_at": stamped,
        "remaining_sec": remaining,
        "ttl_sec": REFRESH_TOKEN_TTL_SEC,
        "live_locked": True,
    }


def authorize_url(state: str | None = None) -> dict[str, str]:
    """Build the Schwab authorize URL. Does not open a browser or call the API."""
    if not credentials_ready():
        raise ValueError("Schwab App Key and App Secret are not set yet.")
    nonce = state or secrets.token_urlsafe(16)
    query = urllib.parse.urlencode(
        {
            "client_id": _app_key(),
            "redirect_uri": _callback_url(),
            "response_type": "code",
            "state": nonce,
        }
    )
    return {"authorize_url": f"{AUTH_URL}?{query}", "state": nonce, "callback": _callback_url()}


def _clean_paste(raw: str) -> str:
    """Normalize a pasted redirect URL / code from Edge or CMD."""
    text = (raw or "").strip()
    # Strip wrapping quotes Edge / Notepad sometimes add.
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {"'", '"'}:
        text = text[1:-1].strip()
    # Collapse accidental newlines from multi-line paste.
    text = "".join(text.split())
    return text


def extract_code(raw: str) -> str:
    """Pull the OAuth code from a pasted redirect URL or a bare code string.

    Schwab codes often end with @ (shown as %40 in the address bar). parse_qs
    decodes that; a bare %40 paste is decoded here too.
    """
    text = _clean_paste(raw)
    if not text:
        raise ValueError("Paste the full redirect URL from the browser address bar after you sign in.")
    # Some browsers put params in the fragment.
    if "://" in text or text.startswith("?") or text.startswith("code="):
        if "://" not in text and not text.startswith("?"):
            text = "?" + text
        parsed = urllib.parse.urlparse(text if "://" in text else f"https://127.0.0.1{text}")
        query = parsed.query or parsed.fragment
        params = urllib.parse.parse_qs(query)
        if params.get("error"):
            err = (params.get("error") or [""])[0]
            desc = (params.get("error_description") or params.get("error") or ["error"])[0]
            if str(err).lower() == "invalid_client" or "unauthorized" in str(desc).lower():
                raise ValueError(
                    "Schwab rejected the App Key (invalid_client). "
                    "Paste the real Client ID from developer.schwab.com into Finish, "
                    "press Schwab login again, then paste the ?code=... URL."
                )
            raise ValueError(f"Schwab returned an error: {desc}")
        code = (params.get("code") or [""])[0].strip()
        if not code:
            raise ValueError("No code= was found in that URL. Finish sign-in, then copy the whole address bar.")
        return code
    if "%" in text:
        text = urllib.parse.unquote(text)
    return text


def _basic_auth_header() -> str:
    pair = f"{_app_key()}:{_app_secret()}".encode("utf-8")
    return "Basic " + base64.b64encode(pair).decode("ascii")


def _read_http_body(response) -> bytes:
    """Read Schwab HTTP body; decode gzip when the server ignores Accept-Encoding."""
    import gzip

    raw = response.read() if response is not None else b""
    headers = getattr(response, "headers", None) if response is not None else None
    encoding = ""
    if headers is not None:
        try:
            encoding = (headers.get("Content-Encoding") or "").lower()
        except Exception:
            encoding = ""
    if "gzip" in encoding:
        try:
            return gzip.decompress(raw)
        except OSError:
            return raw
    if len(raw) >= 2 and raw[0] == 0x1F and raw[1] == 0x8B:
        try:
            return gzip.decompress(raw)
        except OSError:
            return raw
    return raw


def _token_request(form: dict[str, str]) -> dict[str, Any]:
    body = urllib.parse.urlencode(form).encode("utf-8")
    request = urllib.request.Request(
        TOKEN_URL,
        data=body,
        method="POST",
        headers={
            "Authorization": _basic_auth_header(),
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
            "Accept-Encoding": "identity",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            payload = json.loads(_read_http_body(response).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = _read_http_body(exc).decode("utf-8", errors="ignore")
        try:
            err = json.loads(detail)
            message = str(err.get("error_description") or err.get("error") or detail or exc.reason)
        except ValueError:
            message = detail or str(exc.reason)
        lower = message.lower()
        if "invalid_client" in lower or (exc.code in {401, 403} and "unauthorized" in lower):
            key_len = len(_app_key())
            secret_len = len(_app_secret())
            raise ValueError(
                "Schwab rejected the App Key/Secret (invalid_client / Unauthorized). "
                "This is NOT the zip install and NOT the paste URL. "
                "Fix credentials on the Schwab Developer Portal side:\n"
                "  1. developer.schwab.com → your app status must be Ready for use "
                "(Approved - Pending always returns this error).\n"
                "  2. Copy the CURRENT Client ID → SCHWAB_APP_KEY and "
                "Client Secret → SCHWAB_APP_SECRET into Documents\\Paper Trader\\.env "
                "(no quotes, no spaces around =). If Schwab regenerated the secret, "
                "the old one is dead.\n"
                "  3. Callback URL in the portal must be exactly https://127.0.0.1 "
                f"(desk has {_callback_url()!r}).\n"
                f"  Desk key length={key_len}, secret length={secret_len}. "
                "Typical production key ~32–50 chars, secret ~50–70. "
                "Then Connect again with a fresh code."
            ) from exc
        if "invalid_grant" in lower or "authorization code" in lower:
            message = (
                f"{message} — the code was already used or expired. "
                "Run Connect again, sign in, and paste the new address bar URL right away."
            )
        if "redirect" in lower or "mismatch" in lower:
            message = (
                f"{message} — SCHWAB_CALLBACK_URL in .env must match the Developer Portal "
                "exactly (usually https://127.0.0.1 with no trailing slash)."
            )
        raise ValueError(f"Schwab token request failed: {message}") from exc
    except urllib.error.URLError as exc:
        raise ValueError(f"Could not reach Schwab: {exc.reason}") from exc
    if not isinstance(payload, dict) or not payload.get("access_token"):
        raise ValueError("Schwab did not return an access token")
    return payload


def _apply_token_payload(store: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    expires_in = int(payload.get("expires_in") or 1800)
    store["access_token"] = str(payload.get("access_token") or "")
    if payload.get("refresh_token"):
        store["refresh_token"] = str(payload.get("refresh_token") or "")
    store["token_type"] = str(payload.get("token_type") or "Bearer")
    store["expires_at"] = int(time.time()) + max(60, expires_in)
    store["last_error"] = ""
    return store


def finish_oauth(raw_redirect: str, path: Path | None = None) -> dict[str, Any]:
    """Exchange the pasted redirect URL / code for tokens and save them locally."""
    if not credentials_ready():
        raise ValueError(
            "Schwab keys are missing. Put SCHWAB_APP_KEY and SCHWAB_APP_SECRET in "
            "Documents\\Paper Trader\\.env (or run notepad .env / Connect-Schwab.bat), "
            "then Connect again and paste the redirect. Without both keys the desk cannot turn green."
        )
    code = extract_code(raw_redirect)
    payload = _token_request(
        {
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": _callback_url(),
        }
    )
    store = load_store(path)
    store = _apply_token_payload(store, payload)
    # Fresh connect: Market Data stays off until Rick presses that button; Live stays off.
    store["market_data"] = False
    store["live_trading"] = False
    return save_store(store, path)


def refresh_access(path: Path | None = None) -> dict[str, Any]:
    store = load_store(path)
    refresh = str(store.get("refresh_token") or "")
    if not refresh:
        raise ValueError("Not connected to Schwab")
    if not credentials_ready():
        raise ValueError("Schwab App Key and App Secret are not set yet.")
    try:
        payload = _token_request(
            {
                "grant_type": "refresh_token",
                "refresh_token": refresh,
            }
        )
    except ValueError as exc:
        store["access_token"] = ""
        store["refresh_token"] = ""
        store["expires_at"] = 0
        store["last_error"] = str(exc)
        store["market_data"] = False
        store["live_trading"] = False
        save_store(store, path)
        raise
    store = _apply_token_payload(store, payload)
    return save_store(store, path)


def ensure_session(path: Path | None = None) -> dict[str, Any]:
    """Return a store with a non-expired access token, refreshing when needed."""
    store = load_store(path)
    if not store.get("access_token") and not store.get("refresh_token"):
        return store
    expires_at = int(store.get("expires_at") or 0)
    if store.get("access_token") and expires_at > int(time.time()) + REFRESH_SKEW_SEC:
        return store
    if not store.get("refresh_token"):
        store["access_token"] = ""
        store["last_error"] = "Session expired. Connect to Schwab again."
        return save_store(store, path)
    try:
        return refresh_access(path)
    except ValueError:
        return load_store(path)


def set_market_data(enabled: bool, path: Path | None = None) -> dict[str, Any]:
    status = connection_status(path)
    if enabled and not status["connected"]:
        raise ValueError("Connect to Schwab before turning Market Data on")
    store = load_store(path)
    store["market_data"] = bool(enabled)
    if not enabled:
        # Turning market data off also clears live trading preference.
        store["live_trading"] = False
    return save_store(store, path)


def live_armed() -> bool:
    return bool(_LIVE_ARMED)


def set_live_trading(enabled: bool, *, confirmed: bool = False, path: Path | None = None) -> dict[str, Any]:
    """Arm live orders only after an explicit confirm. Restart clears the arm."""
    global _LIVE_ARMED
    store = load_store(path)
    store["live_trading"] = False
    save_store(store, path)
    if not enabled:
        _LIVE_ARMED = False
        return connection_status(path)
    if not confirmed:
        raise ValueError("Confirm first. Live Trading sends real Schwab orders.")
    status = connection_status(path)
    if not status.get("connected"):
        raise ValueError("Connect Schwab before turning Live Trading on.")
    _LIVE_ARMED = True
    return connection_status(path)


def disconnect(path: Path | None = None) -> dict[str, Any]:
    return clear_tokens(path)


def _detail_for(store: dict[str, Any], connected: bool, credentials: bool) -> str:
    if connected:
        bits = ["connected"]
        if store.get("market_data"):
            bits.append("market data on")
        bits.append("Live on · real orders" if _LIVE_ARMED else "Live locked · paper default")
        return " · ".join(bits)
    if store.get("last_error"):
        return "not connected · " + str(store["last_error"])
    if not credentials:
        return "not connected · missing keys"
    if store.get("refresh_token") or store.get("access_token"):
        return "not connected · expired"
    return "not connected"


def _app_key_hint() -> str:
    """Masked Client ID for the Finish box — never the full secret."""
    key = (_app_key() or "").strip()
    if not key:
        return ""
    if len(key) <= 8:
        return key[:2] + "…"
    return f"{key[:4]}…{key[-4:]} ({len(key)} chars)"


def connection_status(path: Path | None = None) -> dict[str, Any]:
    """Desk status for Signals / buttons. May refresh tokens; never places orders."""
    credentials = credentials_ready()
    store = ensure_session(path)
    connected = bool(store.get("access_token") and int(store.get("expires_at") or 0) > int(time.time()))
    dirty = False
    # Disk never keeps Live armed. The session flag is the only unlock.
    if store.get("live_trading"):
        store["live_trading"] = False
        dirty = True
    armed = bool(_LIVE_ARMED) and connected
    if not connected and store.get("market_data"):
        store["market_data"] = False
        dirty = True
    if dirty:
        store = save_store(store, path)
    detail = _detail_for(store, connected, credentials)
    refresh = refresh_token_health(store)
    if refresh.get("level") in {"warn", "expired"}:
        detail = detail + " · " + str(refresh.get("detail") or "")
    vault = {"available": False}
    try:
        from paper_trader.wincred import status as wincred_status

        vault = wincred_status()
    except Exception:
        pass
    return {
        "name": "Schwab",
        "ok": connected,
        "tone": "strict",
        "detail": detail,
        "connected": connected,
        "credentials": credentials,
        "market_data": bool(store.get("market_data")) and connected,
        "live_trading": armed,
        "env_path": str(ENV_PATH),
        "token_path": str(path or TOKEN_PATH),
        "callback": _callback_url(),
        "app_key_hint": _app_key_hint() if credentials else "",
        "live_orders": armed,
        "paper_default": not armed,
        "live_locked": not armed,
        "refresh": refresh,
        "vault": vault,
    }


def signal_item(path: Path | None = None) -> dict[str, Any]:
    status = connection_status(path)
    return {
        "name": "Schwab",
        "ok": bool(status["ok"]),
        "detail": str(status["detail"]),
        "tone": "strict",
    }


QUOTE_TEST_URL = "https://api.schwabapi.com/marketdata/v1/quotes?symbols=SPY"

# NYSE market internals (StreetSmart / thinkorswim index tickers). Not equities.
BREADTH_SYMBOLS = {
    "TICK": "$TICK",
    "ADD": "$ADD",
    "TRIN": "$TRIN",
    "VOLD": "$VOLD",
}
# Schwab Trader API often leaves $ADD / $VOLD as stub zeros (sometimes with a fake
# tradeTime). thinkorswim paints ADD/VOLD from advances/declines and up/down volume.
BREADTH_PARTS = {
    "ADD": ("$ADVN", "$DECN"),  # advances − declines
    "VOLD": ("$UVOL", "$DVOL"),  # up volume − down volume
}
# Alternate keys Schwab may return in the quotes map (with/without $, Z suffix, etc.).
BREADTH_PART_ALIASES: dict[str, tuple[str, ...]] = {
    "$ADVN": ("$ADVN", "ADVN", "$ADVNS", "ADVNS", "$ADVN.Z", "ADVN.Z"),
    "$DECN": ("$DECN", "DECN", "$DECNS", "DECNS", "$DECN.Z", "DECN.Z"),
    "$UVOL": ("$UVOL", "UVOL", "$UVOL.Z", "UVOL.Z"),
    "$DVOL": ("$DVOL", "DVOL", "$DVOL.Z", "DVOL.Z"),
}
BREADTH_EXTRA = tuple(
    dict.fromkeys(  # preserve order, unique
        [sym for aliases in BREADTH_PART_ALIASES.values() for sym in aliases if sym.startswith("$")]
    )
)


def _bearer_get(url: str, access_token: str) -> tuple[int, str]:
    """GET one Schwab URL with the access token. Returns status and body text."""
    request = urllib.request.Request(
        url,
        method="GET",
        headers={
            "Authorization": f"Bearer {access_token}",
            "Accept": "application/json",
            "Accept-Encoding": "identity",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            body = _read_http_body(response).decode("utf-8", errors="ignore")
            return int(response.status), body
    except urllib.error.HTTPError as exc:
        body = _read_http_body(exc).decode("utf-8", errors="ignore")
        return int(exc.code), body
    except urllib.error.URLError as exc:
        raise ValueError(f"Could not reach Schwab: {exc.reason}") from exc


def _finite_number(raw: Any) -> float | None:
    if raw is None or raw == "":
        return None
    try:
        number = float(raw)
    except (TypeError, ValueError):
        return None
    if number != number:  # NaN
        return None
    return number


def _quote_last_and_change(entry: Any) -> tuple[float | None, float | None]:
    """Pull last + net change from one Schwab quote map entry. Fail closed on junk."""
    if not isinstance(entry, dict):
        return None, None
    # Invalid / missing symbols come back as error-shaped entries without a quote block.
    if entry.get("errors") or entry.get("invalidSymbols"):
        return None, None
    quote = entry.get("quote") if isinstance(entry.get("quote"), dict) else entry
    if not isinstance(quote, dict):
        return None, None
    last = None
    for key in ("lastPrice", "mark", "closePrice", "last", "regularMarketLastPrice"):
        last = _finite_number(quote.get(key))
        if last is not None:
            break
    change = None
    for key in ("netChange", "netPercentChange", "markChange", "regularMarketNetChange"):
        # Prefer dollar net change; skip percent-looking keys if last is huge (TICK/ADD/VOLD).
        if key == "netPercentChange":
            continue
        change = _finite_number(quote.get(key))
        if change is not None:
            break
    return last, change


def _breadth_entry_looks_live(entry: Any, last: float | None) -> bool:
    """True when a quote looks like a real print (not an empty entitlement stub)."""
    if last is None:
        return False
    if last != 0:
        return True
    if not isinstance(entry, dict):
        return False
    quote = entry.get("quote") if isinstance(entry.get("quote"), dict) else entry
    if not isinstance(quote, dict):
        return False
    for key in ("tradeTime", "quoteTime", "tradeTimeInLong", "quoteTimeInLong", "securityStatus"):
        if quote.get(key) not in (None, "", 0, "0"):
            return True
    change = _finite_number(quote.get("netChange"))
    if change is not None and change != 0:
        return True
    return False


def _add_vold_direct_usable(last: float | None, entry: Any) -> bool:
    """$ADD/$VOLD on Trader API: never trust an exact zero — Schwab stubs often include tradeTime."""
    if last is None:
        return False
    if last == 0:
        return False
    return _breadth_entry_looks_live(entry, last)


def _breadth_quote_map(payload: Any) -> dict[str, Any]:
    """Normalize Schwab quote JSON into symbol → entry (handles nested quotes maps)."""
    if not isinstance(payload, dict):
        return {}
    # Newer payloads nest under "quotes"; older APIs are flat by symbol.
    nested = payload.get("quotes")
    if isinstance(nested, dict) and nested:
        return {str(k).upper(): v for k, v in nested.items()}
    skip = {"errors", "invalidSymbols", "private", "public", "quotes"}
    return {str(k).upper(): v for k, v in payload.items() if str(k).upper() not in {s.upper() for s in skip}}


def _lookup_breadth_entry(lower_map: dict[str, Any], symbol: str) -> Any:
    candidates = [symbol.upper(), symbol.lstrip("$").upper()]
    # Also try aliases for part symbols.
    for alias in BREADTH_PART_ALIASES.get(symbol.upper() if symbol.startswith("$") else f"${symbol.upper()}", ()):
        candidates.append(alias.upper())
        candidates.append(alias.lstrip("$").upper())
    seen: set[str] = set()
    for name in candidates:
        if name in seen:
            continue
        seen.add(name)
        entry = lower_map.get(name)
        if entry is not None:
            return entry
    return None


def _read_breadth_symbol(lower_map: dict[str, Any], symbol: str) -> tuple[float | None, float | None, Any]:
    entry = _lookup_breadth_entry(lower_map, symbol)
    if entry is None:
        return None, None, None
    last, change = _quote_last_and_change(entry)
    return last, change, entry


def _fetch_quotes_payload(token: str, symbols: list[str]) -> dict[str, Any] | None:
    joined = ",".join(symbols)
    urls = [
        "https://api.schwabapi.com/marketdata/v1/quotes?"
        + urllib.parse.urlencode({"symbols": joined, "fields": "quote,reference"}),
        "https://api.schwabapi.com/marketdata/v1/quotes?"
        + urllib.parse.urlencode({"symbols": joined}),
    ]
    for url in urls:
        try:
            code, body = _bearer_get(url, token)
        except ValueError:
            continue
        if not (200 <= code < 300) or not body.strip():
            continue
        try:
            parsed = json.loads(body)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            return parsed
    return None


def _derive_add_vold(lower_map: dict[str, Any]) -> dict[str, dict[str, float | None]]:
    """Paint ADD/VOLD from ADVN−DECN and UVOL−DVOL when direct symbols are stubs."""
    derived: dict[str, dict[str, float | None]] = {}
    for key, (plus_sym, minus_sym) in BREADTH_PARTS.items():
        plus, _, plus_entry = _read_breadth_symbol(lower_map, plus_sym)
        minus, _, minus_entry = _read_breadth_symbol(lower_map, minus_sym)
        if plus is None or minus is None:
            continue
        # Both legs exact-zero with no live stamp → still no feed.
        if plus == 0 and minus == 0:
            if not _breadth_entry_looks_live(plus_entry, plus) and not _breadth_entry_looks_live(minus_entry, minus):
                continue
        derived[key] = {"value": float(plus) - float(minus), "change": None}
    return derived


def fetch_breadth_quotes(path: Path | None = None) -> dict[str, dict[str, float | None]]:
    """Real $TICK / $ADD / $TRIN / $VOLD quotes when Schwab is connected. Empty if not entitled.

    Prefer $ADVN−$DECN / $UVOL−$DVOL for ADD/VOLD — Trader API $ADD/$VOLD are often stub zeros
    that still carry a tradeTime (those must not paint as live 0).
    """
    out: dict[str, dict[str, float | None]] = {}
    status = connection_status(path)
    if not status.get("connected"):
        return out
    store = ensure_session(path)
    token = str(store.get("access_token") or "")
    if not token:
        return out
    primary = list(BREADTH_SYMBOLS.values()) + list(BREADTH_EXTRA)
    payload = _fetch_quotes_payload(token, primary)
    if not isinstance(payload, dict):
        return out
    lower_map = _breadth_quote_map(payload)

    # 1) TICK / TRIN from direct symbols (zeros allowed if entitled).
    for key in ("TICK", "TRIN"):
        symbol = BREADTH_SYMBOLS[key]
        last, change, _entry = _read_breadth_symbol(lower_map, symbol)
        if last is None:
            continue
        out[key] = {"value": last, "change": change}

    # 2) ADD / VOLD: derive from parts first (never invent; skip if parts missing).
    derived = _derive_add_vold(lower_map)
    # If parts missing from the first payload, retry parts-only (some apps truncate long symbol lists).
    if len(derived) < 2:
        parts_only = list(BREADTH_EXTRA)
        extra_payload = _fetch_quotes_payload(token, parts_only)
        if isinstance(extra_payload, dict):
            lower_map.update(_breadth_quote_map(extra_payload))
            derived = _derive_add_vold(lower_map)
    out.update(derived)

    # 3) Fall back to direct $ADD/$VOLD only when non-zero and parts did not paint.
    for key in ("ADD", "VOLD"):
        if key in out:
            continue
        symbol = BREADTH_SYMBOLS[key]
        last, change, entry = _read_breadth_symbol(lower_map, symbol)
        if not _add_vold_direct_usable(last, entry):
            continue
        out[key] = {"value": last, "change": change}
    return out


def test_connection(path: Path | None = None) -> dict[str, Any]:
    """Desk Test button: keys file, token session, optional live quote ping. No orders."""
    status = connection_status(path)
    key_len = len(_app_key())
    secret_len = len(_app_secret())
    result: dict[str, Any] = {
        "ok": False,
        "name": "Schwab test",
        "credentials": bool(status["credentials"]),
        "connected": bool(status["connected"]),
        "env_path": str(status["env_path"]),
        "callback": str(status["callback"]),
        "key_length": key_len,
        "secret_length": secret_len,
        "quote_ok": False,
        "detail": "",
        "live_locked": True,
        "paper_default": True,
    }
    if not status["credentials"]:
        result["detail"] = (
            f"Keys missing in {status['env_path']}. "
            "Set SCHWAB_APP_KEY and SCHWAB_APP_SECRET (not paste-...), then press Test again."
        )
        return result
    if not status["connected"]:
        result["ok"] = True
        result["detail"] = (
            f"Keys ready (key {key_len} · secret {secret_len}) · callback {status['callback']} · "
            "not connected yet. Press Connect, sign in, paste the redirect URL, then Test again."
        )
        return result
    store = ensure_session(path)
    token = str(store.get("access_token") or "")
    if not token:
        result["detail"] = "Session expired. Press Connect and sign in again."
        return result
    try:
        code, body = _bearer_get(QUOTE_TEST_URL, token)
    except ValueError as exc:
        result["detail"] = str(exc)
        return result
    if not (200 <= code < 300):
        snippet = body.strip().replace("\n", " ")[:160]
        result["detail"] = (
            f"Connected locally but Schwab quote ping failed HTTP {code}"
            + (f" · {snippet}" if snippet else "")
            + ". Try Connect again if the session expired."
        )
        return result
    result["ok"] = True
    result["connected"] = True
    result["quote_ok"] = True
    breadth = fetch_breadth_quotes(path)
    painted = [key for key in ("TICK", "ADD", "TRIN", "VOLD") if key in breadth]
    result["breadth_ok"] = bool(painted)
    result["breadth_keys"] = painted
    if painted:
        result["detail"] = (
            f"Connected · SPY ok · NYSE boxes {('+'.join(painted))} feeding · "
            f"callback {status['callback']} · Live locked · paper only."
        )
    else:
        result["detail"] = (
            f"Connected · SPY ok · TICK/ADD/TRIN/VOLD still No feed — "
            "Developer app needs market-indicator / index quote access for $TICK $ADD $TRIN $VOLD. "
            "Live locked · paper only."
        )
    return result
