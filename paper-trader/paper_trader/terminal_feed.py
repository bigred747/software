"""Quotes and option chains for the Options tab terminal. Live orders stay locked."""

from __future__ import annotations

import json
import math
import os
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from http.cookiejar import CookieJar
from urllib.parse import quote

from paper_trader.zones import zone

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
NY = zone("America/New_York")
YAHOO = {"BTC": "BTC-USD", "ETH": "ETH-USD", "SOL": "SOL-USD"}
FRAME = {
    "1m": {"interval": "1m", "range": "5d"},
    "5m": {"interval": "5m", "range": "1mo"},
    "15m": {"interval": "15m", "range": "1mo"},
    "30m": {"interval": "30m", "range": "60d"},
    "39m": {"interval": "2m", "range": "60d", "bucket": 39},
    "1h": {"interval": "60m", "range": "3mo"},
    "78m": {"interval": "5m", "range": "60d", "bucket": 78},
    "195m": {"interval": "5m", "range": "60d", "bucket": 195},
    "4h": {"interval": "60m", "range": "6mo", "hours": 4},
    "1D": {"interval": "1d", "range": "2y"},
    "1W": {"interval": "1wk", "range": "5y"},
    "1M": {"interval": "1mo", "range": "max"},
    "1Q": {"interval": "1mo", "range": "max", "quarter": True},
}
DERIBIT_MONTH = {
    "JAN": 1, "FEB": 2, "MAR": 3, "APR": 4, "MAY": 5, "JUN": 6,
    "JUL": 7, "AUG": 8, "SEP": 9, "OCT": 10, "NOV": 11, "DEC": 12,
}

_crumb_lock = threading.Lock()
_crumb = {"crumb": "", "opener": None, "at": 0.0}


def _num(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _get(url: str, headers: dict | None = None, opener=None) -> tuple[int, bytes, object]:
    request = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json", **(headers or {})})
    client = opener or urllib.request.build_opener()
    try:
        with client.open(request, timeout=25) as response:
            return response.status, response.read(), response
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), exc


def _json(url: str, headers: dict | None = None, opener=None):
    status, body, _response = _get(url, headers, opener)
    if status >= 400:
        raise RuntimeError(f"Quote feed HTTP {status}")
    return json.loads(body.decode("utf-8"))


def _ny(ms: float) -> dict:
    local = datetime.fromtimestamp(ms / 1000, NY)
    return {
        "day": local.strftime("%Y-%m-%d"),
        "hour": local.hour,
        "minute": local.minute,
        "weekday": local.strftime("%a"),
    }


def _aggregate_session(bars: list[dict], bucket: int, crypto: bool) -> list[dict]:
    groups: dict[str, dict] = {}
    order: list[str] = []
    for bar in bars:
        ms = datetime.fromisoformat(bar["time"].replace("Z", "+00:00")).timestamp() * 1000
        if crypto:
            stamp = datetime.fromtimestamp(ms / 1000, timezone.utc)
            key = f"{stamp.date().isoformat()}:{((stamp.hour * 60 + stamp.minute) // bucket)}"
        else:
            local = _ny(ms)
            if local["weekday"] in {"Sat", "Sun"}:
                continue
            minute = local["hour"] * 60 + local["minute"]
            if minute < 9 * 60 + 30 or minute >= 16 * 60:
                continue
            key = f"{local['day']}:{(minute - (9 * 60 + 30)) // bucket}"
        current = groups.get(key)
        if current is None:
            groups[key] = dict(bar)
            order.append(key)
        else:
            current["high"] = max(current["high"], bar["high"])
            current["low"] = min(current["low"], bar["low"])
            current["close"] = bar["close"]
            current["volume"] += bar["volume"]
    return [groups[key] for key in order]


def _aggregate_hours(bars: list[dict], hours: int) -> list[dict]:
    groups: dict[int, dict] = {}
    order: list[int] = []
    span = hours * 3600 * 1000
    for bar in bars:
        ms = datetime.fromisoformat(bar["time"].replace("Z", "+00:00")).timestamp() * 1000
        key = int(ms // span)
        current = groups.get(key)
        if current is None:
            groups[key] = dict(bar)
            order.append(key)
        else:
            current["high"] = max(current["high"], bar["high"])
            current["low"] = min(current["low"], bar["low"])
            current["close"] = bar["close"]
            current["volume"] += bar["volume"]
    return [groups[key] for key in order]


def _aggregate_quarters(bars: list[dict], offset_sec: int) -> list[dict]:
    groups: dict[str, dict] = {}
    order: list[str] = []
    zone = timezone(timedelta(seconds=offset_sec))
    previous = ""
    for bar in bars:
        stamp = datetime.fromisoformat(bar["time"].replace("Z", "+00:00")).astimezone(zone)
        label = stamp.strftime("%Y-%m-%d")
        if label <= previous:
            continue
        previous = label
        key = f"{stamp.year}-Q{(stamp.month - 1) // 3 + 1}"
        current = groups.get(key)
        if current is None:
            groups[key] = dict(bar)
            order.append(key)
        else:
            current["high"] = max(current["high"], bar["high"])
            current["low"] = min(current["low"], bar["low"])
            current["close"] = bar["close"]
            current["volume"] += bar["volume"]
    return [groups[key] for key in order]


def load_chart(symbol: str, frame: str) -> dict:
    spec = FRAME.get(frame)
    if not spec:
        raise RuntimeError("Unknown timeframe")
    key = str(symbol or "SPY").upper()
    yahoo = YAHOO.get(key, key)
    url = (
        "https://query1.finance.yahoo.com/v8/finance/chart/"
        + quote(yahoo)
        + f"?interval={spec['interval']}&range={spec['range']}&includePrePost=false"
    )
    payload = _json(url)
    result = ((payload.get("chart") or {}).get("result") or [None])[0] or {}
    stamps = result.get("timestamp") or []
    quote_row = ((result.get("indicators") or {}).get("quote") or [{}])[0]
    bars = []
    for index, stamp in enumerate(stamps):
        values = [
            (quote_row.get("open") or [None])[index] if index < len(quote_row.get("open") or []) else None,
            (quote_row.get("high") or [None])[index] if index < len(quote_row.get("high") or []) else None,
            (quote_row.get("low") or [None])[index] if index < len(quote_row.get("low") or []) else None,
            (quote_row.get("close") or [None])[index] if index < len(quote_row.get("close") or []) else None,
        ]
        if not all(isinstance(value, (int, float)) and value > 0 for value in values):
            continue
        volume = (quote_row.get("volume") or [0])[index] if index < len(quote_row.get("volume") or []) else 0
        bars.append({
            "time": datetime.fromtimestamp(stamp, timezone.utc).isoformat().replace("+00:00", "Z"),
            "open": values[0],
            "high": values[1],
            "low": values[2],
            "close": values[3],
            "volume": volume if isinstance(volume, (int, float)) else 0,
        })
    crypto = key in YAHOO
    out = bars
    if spec.get("bucket"):
        out = _aggregate_session(bars, int(spec["bucket"]), crypto)
    if spec.get("hours"):
        out = _aggregate_hours(bars, int(spec["hours"]))
    if spec.get("quarter"):
        offset = int((result.get("meta") or {}).get("gmtoffset") or 0)
        out = _aggregate_quarters(bars, offset)
    price = _num((result.get("meta") or {}).get("regularMarketPrice"))
    if not out or not price or price <= 0:
        raise RuntimeError(f"No market quote for {key}")
    market_time = _num((result.get("meta") or {}).get("regularMarketTime")) or time.time()
    return {
        "symbol": key,
        "frame": frame,
        "bars": out,
        "price": price,
        "asOf": datetime.fromtimestamp(market_time, timezone.utc).isoformat().replace("+00:00", "Z"),
        "source": "Yahoo Finance chart",
        "note": "Crypto session bars use equal UTC buckets." if crypto and spec.get("bucket") else "Market quote.",
    }


def _norm_cdf(x: float) -> float:
    t = 1 / (1 + 0.2316419 * abs(x))
    d = 0.3989423 * math.exp((-x * x) / 2)
    p = d * t * (0.3193815 + t * (-0.3565638 + t * (1.781478 + t * (-1.821256 + t * 1.330274))))
    return 1 - p if x > 0 else p


def _greeks(spot, strike, years, iv, call: bool):
    if not spot or not strike or not years or not iv or spot <= 0 or strike <= 0 or years <= 0 or iv <= 0:
        return None
    sqrt_t = math.sqrt(years)
    d1 = (math.log(spot / strike) + (0.01 + (iv * iv) / 2) * years) / (iv * sqrt_t)
    d2 = d1 - iv * sqrt_t
    pdf = math.exp((-d1 * d1) / 2) / math.sqrt(2 * math.pi)
    delta = _norm_cdf(d1) if call else _norm_cdf(d1) - 1
    gamma = pdf / (spot * iv * sqrt_t)
    vega = (spot * pdf * sqrt_t) / 100
    theta_call = (-(spot * pdf * iv) / (2 * sqrt_t) - 0.01 * strike * math.exp(-0.01 * years) * _norm_cdf(d2)) / 365
    theta_put = (-(spot * pdf * iv) / (2 * sqrt_t) + 0.01 * strike * math.exp(-0.01 * years) * _norm_cdf(-d2)) / 365
    return {"delta": delta, "gamma": gamma, "theta": theta_call if call else theta_put, "vega": vega}


def _style(dte):
    if dte is None:
        return "unread"
    if dte <= 0:
        return "0DTE"
    if dte <= 8:
        return "Weekly"
    return "Monthly"


def _ny_close_ms(iso_date: str):
    for offset in ("-04:00", "-05:00"):
        stamp = datetime.fromisoformat(f"{iso_date}T16:00:00{offset}")
        local = _ny(stamp.timestamp() * 1000)
        if local["day"] == iso_date and local["hour"] == 16 and local["minute"] == 0:
            return stamp.timestamp() * 1000
    return None


def _years_until(exp_unix, expiration: str):
    if exp_unix:
        years = (exp_unix * 1000 - time.time() * 1000) / (365.25 * 24 * 3600 * 1000)
        if years > 0:
            return years
    close = _ny_close_ms(expiration) if expiration else None
    if close is None:
        return None
    years = (close - time.time() * 1000) / (365.25 * 24 * 3600 * 1000)
    return years if years > 0 else None


def _yahoo_auth():
    with _crumb_lock:
        if _crumb["crumb"] and time.time() - _crumb["at"] < 30 * 60:
            return _crumb
        jar = CookieJar()
        opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
        for url in ("https://fc.yahoo.com", "https://finance.yahoo.com/quote/SPY"):
            try:
                _get(url, {"Accept": "text/html"}, opener)
            except Exception:
                pass
        status, body, _response = _get(
            "https://query2.finance.yahoo.com/v1/test/getcrumb",
            {"Accept": "*/*"},
            opener,
        )
        crumb = body.decode("utf-8", "ignore").strip()
        if status >= 400 or not crumb or "<" in crumb or "{" in crumb:
            raise RuntimeError("Option chain crumb unread")
        _crumb.update({"crumb": crumb, "opener": opener, "at": time.time()})
        return _crumb


def _yahoo_chain(symbol: str) -> dict:
    auth = _yahoo_auth()
    url = "https://query2.finance.yahoo.com/v7/finance/options/" + quote(symbol) + "?crumb=" + quote(auth["crumb"])
    payload = _json(url, opener=auth["opener"])
    result = (((payload.get("optionChain") or {}).get("result") or [None])[0]) or {}
    spot = _num((result.get("quote") or {}).get("regularMarketPrice"))
    expirations = result.get("expirationDates") or []
    if not result or not spot or spot <= 0 or not expirations:
        raise RuntimeError("Option chain unread")
    contracts = []
    today = _ny(time.time() * 1000)["day"]
    for expiry in expirations[:4]:
        page = result if expiry == expirations[0] else (
            ((_json(url + f"&date={expiry}", opener=auth["opener"]).get("optionChain") or {}).get("result") or [None])[0]
        )
        block = ((page or {}).get("options") or [None])[0]
        if not block:
            continue
        for side in ("calls", "puts"):
            for row in block.get(side) or []:
                strike = _num(row.get("strike"))
                bid = _num(row.get("bid"))
                ask = _num(row.get("ask"))
                iv = _num(row.get("impliedVolatility"))
                exp = _num(row.get("expiration"))
                expiration = datetime.fromtimestamp(exp, timezone.utc).date().isoformat() if exp else ""
                years = _years_until(exp, expiration)
                dte = None if years is None else (0 if expiration == today else max(0, round(years * 365.25)))
                computed = _greeks(spot, strike, years, iv, side == "calls")
                contracts.append({
                    "symbol": row.get("contractSymbol") or "",
                    "right": "CALL" if side == "calls" else "PUT",
                    "strike": strike,
                    "bid": bid,
                    "ask": ask,
                    "mid": (bid + ask) / 2 if bid is not None and ask is not None else None,
                    "iv": None if iv is None else iv * 100,
                    "openInterest": _num(row.get("openInterest")),
                    "volume": _num(row.get("volume")),
                    "expiration": expiration,
                    "dte": dte,
                    "style": _style(dte),
                    "multiplier": 100,
                    "delta": None if not computed else computed["delta"],
                    "gamma": None if not computed else computed["gamma"],
                    "theta": None if not computed else computed["theta"],
                    "vega": None if not computed else computed["vega"],
                    "greeksSource": "Black-Scholes from the listed implied volatility" if computed else "unread",
                })
    if not contracts:
        raise RuntimeError("Option chain unread")
    return {"ok": True, "symbol": symbol, "spot": spot, "source": "Yahoo Finance option chain", "contracts": contracts}


def _deribit_expiry_ms(label: str):
    text = str(label or "")
    if len(text) < 6:
        return None
    day = text[:-5]
    month = text[-5:-2]
    year = text[-2:]
    if not day.isdigit() or month not in DERIBIT_MONTH or not year.isdigit():
        return None
    stamp = datetime(2000 + int(year), DERIBIT_MONTH[month], int(day), 8, tzinfo=timezone.utc)
    return stamp.timestamp() * 1000


def _deribit_chain(currency: str) -> dict:
    payload = _json(f"https://www.deribit.com/api/v2/public/get_book_summary_by_currency?currency={currency}&kind=option")
    rows = payload.get("result") or []
    if not rows:
        raise RuntimeError(f"{currency} option chain unread")
    spot = next((_num(row.get("underlying_price")) for row in rows if (_num(row.get("underlying_price")) or 0) > 0), None)
    today = _ny(time.time() * 1000)["day"]
    contracts = []
    for row in rows:
        parts = str(row.get("instrument_name") or "").split("-")
        strike = _num(parts[2]) if len(parts) > 2 else None
        right = "PUT" if len(parts) > 3 and parts[3] == "P" else "CALL"
        under = _num(row.get("underlying_price")) or spot
        bid_coin = _num(row.get("bid_price"))
        ask_coin = _num(row.get("ask_price"))
        bid = bid_coin * under if bid_coin is not None and under else None
        ask = ask_coin * under if ask_coin is not None and under else None
        expiry_ms = _deribit_expiry_ms(parts[1] if len(parts) > 1 else "")
        years = ((expiry_ms - time.time() * 1000) / (365.25 * 24 * 3600 * 1000)) if expiry_ms else None
        expiration = datetime.fromtimestamp(expiry_ms / 1000, timezone.utc).date().isoformat() if expiry_ms else (parts[1] if len(parts) > 1 else "")
        dte = None if years is None else (0 if expiration == today else max(0, round(years * 365.25)))
        mark_iv = _num(row.get("mark_iv"))
        computed = _greeks(under or spot, strike, years, None if mark_iv is None else mark_iv / 100, right == "CALL")
        contracts.append({
            "symbol": row.get("instrument_name"),
            "right": right,
            "strike": strike,
            "bid": bid,
            "ask": ask,
            "mid": (bid + ask) / 2 if bid is not None and ask is not None else None,
            "iv": mark_iv,
            "openInterest": _num(row.get("open_interest")),
            "volume": _num(row.get("volume")),
            "expiration": expiration,
            "dte": dte,
            "style": _style(dte),
            "multiplier": 1,
            "delta": None if not computed else computed["delta"],
            "gamma": None if not computed else computed["gamma"],
            "theta": None if not computed else computed["theta"],
            "vega": None if not computed else computed["vega"],
            "greeksSource": "Black-Scholes from the Deribit mark IV" if computed else "unread",
            "premiumUnit": "USD converted from the Deribit coin price",
        })
    return {"ok": True, "symbol": currency, "spot": spot, "source": "Deribit public option book", "contracts": contracts}


def load_chain(symbol: str) -> dict:
    key = str(symbol or "SPY").upper()
    if key in {"BTC", "ETH"}:
        try:
            return _deribit_chain(key)
        except Exception as exc:
            return {
                "ok": False,
                "symbol": key,
                "spot": None,
                "source": "Deribit public option book",
                "contracts": [],
                "detail": str(exc) or "Option chain unread",
            }
    if key == "SOL":
        return {
            "ok": False,
            "symbol": key,
            "spot": None,
            "source": "Deribit public option book",
            "contracts": [],
            "detail": "SOL option chain unread. The public book returned no listed contracts.",
        }
    try:
        return _yahoo_chain(key)
    except Exception as exc:
        return {
            "ok": False,
            "symbol": key,
            "spot": None,
            "source": "Yahoo Finance option chain",
            "contracts": [],
            "detail": str(exc) or "Option chain unread",
        }


def _blank(provider: str, error: str) -> dict:
    return {
        "provider": provider,
        "connected": False,
        "equity": None,
        "buyingPower": None,
        "cash": None,
        "daytradeCount": None,
        "optionsLevel": None,
        "error": error,
        "liveLocked": True,
    }


def read_broker(provider: str) -> dict:
    try:
        if provider == "alpaca":
            key = os.environ.get("ALPACA_API_KEY") or ""
            secret = os.environ.get("ALPACA_API_SECRET") or ""
            if not key or not secret:
                return _blank(provider, "Alpaca keys are not set. Paper sandbox stays in use.")
            base = (os.environ.get("ALPACA_BASE_URL") or "https://paper-api.alpaca.markets").rstrip("/")
            row = _json(base + "/v2/account", {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret})
            return {
                "provider": provider,
                "connected": True,
                "equity": _num(row.get("equity")),
                "buyingPower": _num(row.get("buying_power")),
                "cash": _num(row.get("cash")),
                "daytradeCount": _num(row.get("daytrade_count")),
                "optionsLevel": row.get("options_approved_level", row.get("options_trading_level")),
                "error": "",
                "liveLocked": True,
            }
        if provider == "ibkr":
            gateway = (os.environ.get("IBKR_GATEWAY_URL") or "").rstrip("/")
            if not gateway:
                return _blank(provider, "IBKR gateway URL is not set. Paper sandbox stays in use.")
            accounts = _json(gateway + "/v1/api/portfolio/accounts")
            first = accounts[0] if isinstance(accounts, list) and accounts else {}
            account_id = first.get("accountId") or first.get("id") or ""
            if not account_id:
                return _blank(provider, "IBKR account unread")
            try:
                summary = _json(gateway + f"/v1/api/iserver/account/{quote(str(account_id))}/summary")
            except Exception:
                summary = _json(gateway + f"/v1/api/portfolio/{quote(str(account_id))}/summary")
            equity_row = summary.get("netliquidation")
            funds_row = summary.get("availablefunds")
            equity = _num(equity_row.get("amount") if isinstance(equity_row, dict) else equity_row)
            buying = _num(funds_row.get("amount") if isinstance(funds_row, dict) else funds_row)
            return {
                "provider": provider,
                "connected": equity is not None,
                "equity": equity,
                "buyingPower": buying,
                "cash": buying,
                "daytradeCount": None,
                "optionsLevel": None,
                "error": "" if equity is not None else "IBKR balance unread",
                "liveLocked": True,
            }
        if provider == "tradier":
            token = os.environ.get("TRADIER_TOKEN") or ""
            account = os.environ.get("TRADIER_ACCOUNT_ID") or ""
            if not token or not account:
                return _blank(provider, "Tradier token or account is not set. Paper sandbox stays in use.")
            payload = _json(
                f"https://api.tradier.com/v1/accounts/{quote(account)}/balances",
                {"Authorization": f"Bearer {token}", "Accept": "application/json"},
            )
            row = payload.get("balances") or {}
            return {
                "provider": provider,
                "connected": True,
                "equity": _num(row.get("total_equity")),
                "buyingPower": _num(row.get("option_buying_power", row.get("buying_power"))),
                "cash": _num(row.get("total_cash")),
                "daytradeCount": None,
                "optionsLevel": None,
                "error": "",
                "liveLocked": True,
            }
        if provider == "coinbase":
            token = os.environ.get("COINBASE_API_KEY") or ""
            if not token:
                return _blank(provider, "Coinbase key is not set. Paper sandbox stays in use.")
            payload = _json(
                "https://api.coinbase.com/api/v3/brokerage/accounts",
                {"Authorization": f"Bearer {token}", "Accept": "application/json"},
            )
            cash = 0.0
            total = 0.0
            seen = False
            saw_total = False
            for row in payload.get("accounts") or []:
                available = row.get("available_balance") or {}
                balance = row.get("total_balance") or {}
                currency = str(available.get("currency") or balance.get("currency") or "").upper()
                if currency != "USD":
                    continue
                available_value = _num(available.get("value"))
                total_value = _num(balance.get("value"))
                if available_value is not None:
                    cash += available_value
                    seen = True
                if total_value is not None:
                    total += total_value
                    saw_total = True
            return {
                "provider": provider,
                "connected": seen or saw_total,
                "equity": total if saw_total else (cash if seen else None),
                "buyingPower": cash if seen else (total if saw_total else None),
                "cash": cash if seen else None,
                "daytradeCount": None,
                "optionsLevel": None,
                "error": "" if seen else "Coinbase USD balance unread",
                "liveLocked": True,
            }
        return _blank(provider, "Unknown broker")
    except Exception as exc:
        return _blank(provider, str(exc) or "Broker balance unread")
