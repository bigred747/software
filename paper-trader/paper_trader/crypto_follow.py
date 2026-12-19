"""Crypto market-cap follow feed — CoinGecko (CoinMarketCap-style rankings).

Website to follow: https://www.coingecko.com/
API (keyless or demo key): https://api.coingecko.com/api/v3

Paper only · Live locked · Never invents quotes.
OHLC chart candles still come from the Yahoo quote host; this module ranks
crypto by market cap so Product Scan / crypto desk can follow the board.
"""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

# CoinMarketCap analogue — public rankings site + API.
FOLLOW_SITE = "https://www.coingecko.com/"
API_BASE = "https://api.coingecko.com/api/v3"
MARKETS_PATH = "/coins/markets"

_CACHE: dict[str, tuple[float, dict]] = {}
_LOCK = threading.Lock()
_TTL = 120.0  # rankings are slow-moving; stay gentle on free rate limits


def _env_value(folder: Path | None, key: str) -> str:
    raw = (os.environ.get(key) or "").strip()
    if raw:
        return raw
    roots: list[Path] = []
    if folder is not None:
        roots.append(Path(folder))
    roots.append(Path(__file__).resolve().parents[1])
    for root in roots:
        env_path = root / ".env"
        if not env_path.is_file():
            continue
        try:
            for line in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                name, value = line.split("=", 1)
                if name.strip() == key:
                    return value.strip().strip('"').strip("'")
        except OSError:
            continue
    return ""


def follow_enabled(folder: Path | None = None) -> bool:
    flag = _env_value(folder, "COINGECKO_FOLLOW").lower()
    if flag in {"0", "false", "off", "no"}:
        return False
    return True  # on by default — CoinGecko is the installed crypto follow board


def api_key(folder: Path | None = None) -> str:
    return _env_value(folder, "COINGECKO_API_KEY") or _env_value(folder, "COINGECKO_DEMO_API_KEY")


def desk_symbol(gecko_symbol: str) -> str:
    """Map CoinGecko ticker (btc) → desk catalog symbol (BTC-USD)."""
    sym = str(gecko_symbol or "").strip().upper()
    if not sym:
        return ""
    if sym.endswith("-USD") or sym.endswith("-USDT"):
        return sym
    return sym + "-USD"


def fetch_markets(
    *,
    limit: int = 25,
    folder: Path | None = None,
    refresh: bool = False,
) -> dict:
    """Return top market-cap crypto rows from CoinGecko. Fail closed on miss."""
    if not follow_enabled(folder):
        return {
            "ok": False,
            "source": "coingecko",
            "site": FOLLOW_SITE,
            "detail": "CoinGecko follow is off in .env (COINGECKO_FOLLOW=0)",
            "rows": [],
        }
    limit = max(5, min(50, int(limit or 25)))
    cache_key = f"markets:{limit}"
    now = time.monotonic()
    with _LOCK:
        cached = _CACHE.get(cache_key)
        if cached and not refresh and now - cached[0] < _TTL:
            return cached[1]

    query = urllib.parse.urlencode(
        {
            "vs_currency": "usd",
            "order": "market_cap_desc",
            "per_page": str(limit),
            "page": "1",
            "sparkline": "false",
            "price_change_percentage": "24h",
        }
    )
    url = API_BASE + MARKETS_PATH + "?" + query
    headers = {
        "User-Agent": "PaperTrader/2.1 crypto-follow",
        "Accept": "application/json",
    }
    key = api_key(folder)
    if key:
        headers["x-cg-demo-api-key"] = key

    try:
        request = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(request, timeout=14) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        return {
            "ok": False,
            "source": "coingecko",
            "site": FOLLOW_SITE,
            "api": API_BASE,
            "detail": f"CoinGecko HTTP {exc.code} — fail closed · never invent ranks",
            "rows": [],
        }
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError) as exc:
        return {
            "ok": False,
            "source": "coingecko",
            "site": FOLLOW_SITE,
            "api": API_BASE,
            "detail": "CoinGecko did not answer — fail closed · never invent ranks ("
            + type(exc).__name__
            + ")",
            "rows": [],
        }

    if not isinstance(payload, list):
        return {
            "ok": False,
            "source": "coingecko",
            "site": FOLLOW_SITE,
            "detail": "Unexpected CoinGecko payload — fail closed",
            "rows": [],
        }

    rows: list[dict] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        gecko_sym = str(item.get("symbol") or "").strip().lower()
        if not gecko_sym:
            continue
        price = item.get("current_price")
        try:
            price_n = float(price) if price is not None else None
        except (TypeError, ValueError):
            price_n = None
        change = item.get("price_change_percentage_24h")
        try:
            change_n = float(change) if change is not None else None
        except (TypeError, ValueError):
            change_n = None
        mcap = item.get("market_cap")
        try:
            mcap_n = float(mcap) if mcap is not None else None
        except (TypeError, ValueError):
            mcap_n = None
        rank = item.get("market_cap_rank")
        try:
            rank_n = int(rank) if rank is not None else None
        except (TypeError, ValueError):
            rank_n = None
        rows.append(
            {
                "rank": rank_n,
                "id": str(item.get("id") or ""),
                "name": str(item.get("name") or gecko_sym.upper()),
                "gecko_symbol": gecko_sym,
                "symbol": desk_symbol(gecko_sym),
                "price": price_n,
                "change_24h_pct": change_n,
                "market_cap": mcap_n,
                "site_url": FOLLOW_SITE + "en/coins/" + str(item.get("id") or ""),
            }
        )

    result = {
        "ok": bool(rows),
        "source": "coingecko",
        "site": FOLLOW_SITE,
        "api": API_BASE,
        "attribution": "Crypto rankings from CoinGecko · https://www.coingecko.com/",
        "detail": (
            f"Top {len(rows)} by market cap · CoinGecko follow · paper only · Live locked"
            if rows
            else "No CoinGecko rows — fail closed"
        ),
        "rows": rows,
        "at": int(time.time()),
        "keyed": bool(key),
    }
    with _LOCK:
        _CACHE[cache_key] = (now, result)
    return result
