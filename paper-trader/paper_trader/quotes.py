"""Market quotes for the paper desk. Orders are never sent to a broker."""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

from paper_trader.model import Bar, validate_bars
from paper_trader.samples import market_row
from paper_trader.zones import zone

_CACHE: dict[tuple[str, str, str], tuple[float, dict]] = {}
_LOCK = threading.Lock()
_REAL_LOAD_BARS = None
QUOTE_STALE_SEC = 120
QUOTE_CLOSE_MAX_SEC = 5 * 24 * 3600
_NEW_YORK = zone("America/New_York")
# Short TTL keeps the open chart fresh in RTH without hammering the feed on every click.
_TTL = 6.0
_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval={interval}&range={span}&includePrePost=false"

_FRAMES = {
    "1m": ("1m", "5d"),
    "5m": ("5m", "1mo"),
    "15m": ("15m", "1mo"),
    "30m": ("30m", "60d"),
    "39m": ("2m", "60d"),
    "1h": ("60m", "3mo"),
    "78m": ("5m", "60d"),
    "195m": ("5m", "60d"),
    "4h": ("60m", "6mo"),
    "1D": ("1d", "2y"),
    "1W": ("1wk", "5y"),
    "1M": ("1mo", "max"),
    "1Q": ("1mo", "max"),
}


def frame_ids() -> tuple[str, ...]:
    return tuple(_FRAMES)


INTERNAL_SYMBOLS = frozenset({"^VIX", "^VXN", "^VIX9D", "^TNX", "DX-Y.NYB", "RSP"})


def yahoo_symbol(symbol: str) -> str:
    if symbol in INTERNAL_SYMBOLS:
        return symbol
    row = market_row(symbol)
    if str(row["category"]) == "future":
        return symbol + "=F"
    return symbol


def cash_session_open(now: datetime | None = None) -> bool:
    """US cash session, 9:30–16:00 America/New_York, weekdays."""
    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    local = moment.astimezone(_NEW_YORK)
    if local.weekday() >= 5:
        return False
    mins = local.hour * 60 + local.minute
    return 9 * 60 + 30 <= mins < 16 * 60


def crypto_symbol(symbol: str) -> bool:
    text = str(symbol or "").upper()
    return text.endswith("-USD") or text.endswith("-USDT") or text.endswith("-USDC")


def quote_as_of(symbol: str, refresh: bool = False) -> int:
    """Unix time of the newest published price. Never invents a time."""
    payload = fetch_frame(symbol, "1D", refresh=refresh)
    try:
        return int(payload.get("as_of") or 0)
    except (TypeError, ValueError):
        return 0


def stale_buy_reason(symbol: str, as_of: int, now: float | None = None) -> str:
    """Refuse a paper buy when the live quote time is missing or too old.

    Crypto and the US cash session need a quote no older than 120 seconds.
    After the cash close, the session close may fill a stock paper buy for up
    to 5 days. A missing quote time is refused. Sells are not checked here.
    """
    if not as_of or as_of <= 0:
        return "The quote time is missing. Paper buy waits for a fresh quote."
    age = (time.time() if now is None else float(now)) - float(as_of)
    if age <= QUOTE_STALE_SEC:
        return ""
    if crypto_symbol(symbol) or cash_session_open():
        return "The quote is stale. Paper buy waits for a fresh quote."
    try:
        from paper_trader.session_guard import future_symbol, futures_night_open

        if future_symbol(symbol) and futures_night_open():
            return "The futures quote is stale. Paper buy waits for a fresh futures print."
    except Exception:
        pass
    if age > QUOTE_CLOSE_MAX_SEC:
        return "The quote is stale. Paper buy waits for a fresh quote."
    return ""


def after_hours_print(stamps: list, closes: list, now: datetime | None = None) -> dict:
    """Last real after-hours print from a pre/post chart. A missing or old print stays unread."""
    from paper_trader.session_guard import AFTER_HOURS_CLOSE, CORE_CLOSE, NEW_YORK, after_hours_window

    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    if not after_hours_window(moment):
        return {"ok": False, "detail": "After hours is closed. After hours runs 4:00 PM to 8:00 PM Eastern on a trading day."}
    local_now = moment.astimezone(NEW_YORK)
    chosen_stamp = 0
    chosen_price = 0.0
    for stamp, close in zip(stamps or [], closes or []):
        if stamp is None or close is None:
            continue
        try:
            price = float(close)
            when = int(stamp)
        except (TypeError, ValueError):
            continue
        if price <= 0 or when <= 0:
            continue
        local = datetime.fromtimestamp(when, timezone.utc).astimezone(NEW_YORK)
        if local.date() != local_now.date():
            continue
        if not (CORE_CLOSE <= local.time() < AFTER_HOURS_CLOSE):
            continue
        if when >= chosen_stamp:
            chosen_stamp = when
            chosen_price = price
    if chosen_stamp <= 0 or chosen_price <= 0:
        return {"ok": False, "detail": "After-hours quote is unread. No price was invented."}
    age = moment.timestamp() - float(chosen_stamp)
    if age > QUOTE_STALE_SEC or age < -QUOTE_STALE_SEC:
        return {"ok": False, "detail": "The after-hours quote is stale. Paper trade waits for a fresh after-hours print."}
    return {"ok": True, "price": chosen_price, "as_of": chosen_stamp, "detail": "After-hours print"}


_SESSION_CHART: dict[tuple[str, bool], tuple[float, dict]] = {}
_SESSION_TTL = 5.0


def _chart_bars(symbol: str, include_prepost: bool) -> dict:
    """Minute chart for the session price box. A failed read stays unread."""
    yahoo = yahoo_symbol(symbol)
    key = (yahoo, include_prepost)
    now = time.monotonic()
    with _LOCK:
        cached = _SESSION_CHART.get(key)
        if cached and now - cached[0] < _SESSION_TTL:
            return cached[1]
    flag = "true" if include_prepost else "false"
    url = (
        "https://query1.finance.yahoo.com/v8/finance/chart/"
        + urllib.request.quote(yahoo)
        + "?interval=1m&range=5d&includePrePost="
        + flag
    )
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            payload = json.loads(response.read().decode("utf-8"))
        result = ((payload.get("chart") or {}).get("result") or [None])[0] or {}
        quote = ((result.get("indicators") or {}).get("quote") or [{}])[0]
        row = {
            "ok": True,
            "stamps": result.get("timestamp") or [],
            "closes": quote.get("close") or [],
            "meta": result.get("meta") or {},
        }
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, json.JSONDecodeError, ValueError, AttributeError, IndexError, TypeError):
        row = {"ok": False, "stamps": [], "closes": [], "meta": {}}
    with _LOCK:
        _SESSION_CHART[key] = (now, row)
    return row


def _latest_matching(stamps: list, closes: list, keep) -> tuple[int, float]:
    chosen_stamp = 0
    chosen_price = 0.0
    for stamp, close in zip(stamps or [], closes or []):
        if stamp is None or close is None:
            continue
        try:
            price = float(close)
            when = int(stamp)
        except (TypeError, ValueError):
            continue
        if price <= 0 or when <= 0:
            continue
        local = datetime.fromtimestamp(when, timezone.utc).astimezone(_NEW_YORK)
        if not keep(local):
            continue
        if when >= chosen_stamp:
            chosen_stamp = when
            chosen_price = price
    return chosen_stamp, chosen_price


def session_price_from_chart(
    symbol: str,
    stamps: list,
    closes: list,
    meta: dict | None = None,
    now: datetime | None = None,
) -> dict:
    """Pick the real session price. Regular hours win as soon as the cash session opens."""
    from paper_trader.session_guard import (
        AFTER_HOURS_CLOSE,
        CORE_CLOSE,
        CORE_OPEN,
        future_symbol,
        futures_night_open,
        session_state,
    )

    moment = now or datetime.now(timezone.utc)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    text = str(symbol or "").upper()
    meta = meta if isinstance(meta, dict) else {}
    regular_close = None
    try:
        if meta.get("regularMarketPrice") is not None:
            regular_close = float(meta.get("regularMarketPrice"))
    except (TypeError, ValueError):
        regular_close = None
    if regular_close is not None and regular_close <= 0:
        regular_close = None
    base = {
        "ok": False,
        "symbol": text,
        "mode": "after_hours",
        "label": "AFTER HOURS",
        "price": None,
        "as_of": None,
        "live": False,
        "regular_close": regular_close,
        "bid": None,
        "ask": None,
        "best_buy": None,
        "best_sell": None,
        "detail": "Session price is unread. No price was invented.",
    }
    if crypto_symbol(text):
        base["mode"] = "regular"
        base["label"] = "REGULAR HOURS"
        base["detail"] = "Crypto has no stock after-hours box."
        return base
    phase = str(session_state(moment).get("phase") or "")
    local_now = moment.astimezone(_NEW_YORK)
    if phase == "core":
        stamp, price = _latest_matching(
            stamps,
            closes,
            lambda local: local.date() == local_now.date() and CORE_OPEN <= local.time() < CORE_CLOSE,
        )
        if stamp <= 0:
            try:
                meta_price = float(meta.get("regularMarketPrice"))
                meta_time = int(meta.get("regularMarketTime") or 0)
            except (TypeError, ValueError):
                meta_price = 0.0
                meta_time = 0
            if meta_price > 0 and meta_time > 0:
                meta_local = datetime.fromtimestamp(meta_time, timezone.utc).astimezone(_NEW_YORK)
                if meta_local.date() == local_now.date() and meta_local.time() >= CORE_OPEN:
                    stamp, price = meta_time, meta_price
        base["mode"] = "regular"
        base["label"] = "REGULAR HOURS"
        if stamp <= 0 or price <= 0:
            base["detail"] = "Regular-hours price is unread. No price was invented."
            return base
        age = moment.timestamp() - float(stamp)
        live = 0 <= age <= QUOTE_STALE_SEC
        base.update(
            {
                "ok": True,
                "price": price,
                "as_of": stamp,
                "live": live,
                "best_buy": price,
                "best_sell": price,
                "detail": "Regular hours. The box switched back at the open."
                if live
                else "Regular-hours print is the latest real price. A newer print has not arrived.",
            }
        )
        return base

    if future_symbol(text) and futures_night_open(moment):
        stamp, price = _latest_matching(stamps, closes, lambda local: True)
        base["label"] = "AFTER HOURS"
        if stamp <= 0 or price <= 0:
            base["detail"] = "Futures night price is unread. No price was invented."
            return base
        age = moment.timestamp() - float(stamp)
        live = 0 <= age <= QUOTE_STALE_SEC
        base.update(
            {
                "ok": True,
                "price": price,
                "as_of": stamp,
                "live": live,
                "best_buy": price,
                "best_sell": price,
                "detail": "Futures night price, live."
                if live
                else "Latest real futures night print. The box switches to regular hours at the stock open.",
            }
        )
        return base

    stamp, price = _latest_matching(
        stamps,
        closes,
        lambda local: local.weekday() <= 4 and CORE_CLOSE <= local.time() < AFTER_HOURS_CLOSE,
    )
    if stamp <= 0 or price <= 0:
        base["detail"] = "After-hours price is unread. No price was invented."
        return base
    age = moment.timestamp() - float(stamp)
    window_open = False
    try:
        from paper_trader.session_guard import after_hours_window

        window_open = after_hours_window(moment)
    except Exception:
        window_open = False
    live = window_open and 0 <= age <= QUOTE_STALE_SEC
    if live:
        detail = "After-hours price, live."
    elif window_open:
        detail = "Latest real after-hours print. Waiting for a fresh after-hours price."
    else:
        detail = "Last real after-hours print. After hours is closed. The box switches to regular hours at the open."
    base.update(
        {
            "ok": True,
            "price": price,
            "as_of": stamp,
            "live": live,
            "best_buy": price,
            "best_sell": price,
            "detail": detail,
        }
    )
    return base


def session_price_box(symbol: str, now: datetime | None = None) -> dict:
    """Best real session price for the desk box. Missing prints stay unread."""
    text = str(symbol or "").upper()
    if _REAL_LOAD_BARS is not None and load_bars is not _REAL_LOAD_BARS:
        return {
            "ok": False,
            "symbol": text,
            "mode": "after_hours",
            "label": "AFTER HOURS",
            "price": None,
            "detail": "Session price is unread. No price was invented.",
        }
    from paper_trader.session_guard import session_state

    phase = str(session_state(now).get("phase") or "")
    chart = _chart_bars(text, include_prepost=phase != "core")
    if not chart.get("ok"):
        return session_price_from_chart(text, [], [], {}, now=now)
    return session_price_from_chart(text, chart.get("stamps") or [], chart.get("closes") or [], chart.get("meta") or {}, now=now)


def after_hours_quote(symbol: str, refresh: bool = True, now: datetime | None = None) -> dict:
    """Read the latest after-hours minute print. Does not invent a price."""
    if _REAL_LOAD_BARS is not None and load_bars is not _REAL_LOAD_BARS:
        return {"ok": False, "detail": "After-hours quote is unread. No price was invented."}
    if crypto_symbol(symbol):
        return {"ok": False, "detail": "Crypto does not use the after-hours button."}
    yahoo = yahoo_symbol(symbol)
    url = (
        "https://query1.finance.yahoo.com/v8/finance/chart/"
        + urllib.request.quote(yahoo)
        + "?interval=1m&range=1d&includePrePost=true"
    )
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, json.JSONDecodeError, ValueError):
        return {"ok": False, "detail": "After-hours quote is unread. No price was invented."}
    try:
        result = ((payload.get("chart") or {}).get("result") or [None])[0] or {}
        quote = ((result.get("indicators") or {}).get("quote") or [{}])[0]
        stamps = result.get("timestamp") or []
        closes = quote.get("close") or []
    except (AttributeError, IndexError, TypeError):
        return {"ok": False, "detail": "After-hours quote is unread. No price was invented."}
    return after_hours_print(stamps, closes, now=now)


def buy_quote_block(symbol: str, refresh: bool = True) -> str:
    """Live quote gate for a paper buy. Sample-bar tests replace load_bars and skip this clock."""
    if _REAL_LOAD_BARS is not None and load_bars is not _REAL_LOAD_BARS:
        return ""
    try:
        as_of = quote_as_of(symbol, refresh=refresh)
    except ValueError as exc:
        return str(exc) or "The quote feed did not answer. Paper buy waits for a fresh quote."
    return stale_buy_reason(symbol, as_of)


def load_bars(symbol: str, refresh: bool = False) -> list[Bar]:
    payload = fetch_frame(symbol, "1D", refresh=refresh)
    bars = [
        Bar(str(bar["date"]), float(bar["open"]), float(bar["high"]), float(bar["low"]), float(bar["close"]), float(bar["volume"]))
        for bar in payload["bars"]
    ]
    if len(bars) < 40:
        raise ValueError(f"The quote for {symbol} does not have enough daily bars yet")
    validate_bars(bars)
    return bars


_REAL_LOAD_BARS = load_bars


def ping() -> str:
    bars = load_bars("SPY")
    if len(bars) < 30:
        raise ValueError("The quote feed returned too little history")
    return bars[-1].date


def fetch_frame(symbol: str, frame: str, refresh: bool = False) -> dict:
    if frame not in _FRAMES:
        raise ValueError("Unknown timeframe")
    interval, span = _FRAMES[frame]
    yahoo = yahoo_symbol(symbol)
    try:
        raw = _request(yahoo, interval, span, refresh=refresh)
        bars, meta = parse_chart(raw, intraday=interval not in {"1d", "1wk", "1mo"})
    except (ValueError, urllib.error.URLError, TimeoutError, json.JSONDecodeError):
        # Yahoo 2-minute history is the thin feed. 39-minute bars can be built from 1-minute prints.
        if frame != "39m":
            raise
        raw = _request(yahoo, "1m", "7d", refresh=refresh)
        bars, meta = parse_chart(raw, intraday=True)
    if frame == "4h":
        bars = aggregate_hours(bars, 4)
    elif frame in {"39m", "78m", "195m"}:
        bars = aggregate_session(bars, int(frame[:-1]), symbol)
        if frame == "39m" and len(bars) < 20:
            raw = _request(yahoo, "1m", "7d", refresh=True)
            bars, meta = parse_chart(raw, intraday=True)
            bars = aggregate_session(bars, 39, symbol)
    elif frame == "1Q":
        bars = aggregate_quarters(bars)
    if not bars:
        raise ValueError(f"No market quote for {symbol}")
    return {
        "symbol": symbol,
        "frame": frame,
        "bars": [_bar_dict(bar) for bar in bars],
        "as_of": meta["as_of"],
        "price": meta["price"],
        "exchange": meta["exchange"],
        "note": "Market quote. Paper orders stay on this device.",
    }


def parse_chart(payload: dict, intraday: bool) -> tuple[list[Bar], dict]:
    chart = payload.get("chart") or {}
    rows = chart.get("result") or []
    if not rows:
        error = chart.get("error") or {}
        detail = error.get("description") if isinstance(error, dict) else None
        raise ValueError(detail or "No market quote")
    result = rows[0]
    meta = result.get("meta") or {}
    quote = ((result.get("indicators") or {}).get("quote") or [{}])[0]
    stamps = result.get("timestamp") or []
    opens = quote.get("open") or []
    highs = quote.get("high") or []
    lows = quote.get("low") or []
    closes = quote.get("close") or []
    volumes = quote.get("volume") or []
    offset = int(meta.get("gmtoffset") or 0)
    zone = timezone(timedelta(seconds=offset))
    bars: list[Bar] = []
    previous = ""
    for index, stamp in enumerate(stamps):
        if index >= len(opens) or index >= len(highs) or index >= len(lows) or index >= len(closes):
            continue
        if None in (opens[index], highs[index], lows[index], closes[index]):
            continue
        moment = datetime.fromtimestamp(int(stamp), zone)
        label = moment.strftime("%Y-%m-%d %H:%M") if intraday else moment.strftime("%Y-%m-%d")
        if label <= previous:
            continue
        open_ = float(opens[index])
        high = float(highs[index])
        low = float(lows[index])
        close = float(closes[index])
        if min(open_, high, low, close) <= 0:
            continue
        high = max(high, open_, close)
        low = min(low, open_, close)
        volume = float(volumes[index] or 0) if index < len(volumes) else 0.0
        if volume < 0:
            volume = 0.0
        bars.append(Bar(label, open_, high, low, close, volume))
        previous = label
    as_of, live = _latest_price(meta, stamps)
    if bars and live > 0 and not intraday:
        last = bars[-1]
        bars[-1] = Bar(
            last.date,
            last.open,
            max(last.high, live, last.open),
            min(last.low, live, last.open),
            live,
            last.volume,
        )
    shown = live if live > 0 else (bars[-1].close if bars else 0.0)
    return bars, {
        "as_of": as_of,
        "price": shown,
        "exchange": str(meta.get("exchangeName") or ""),
    }


def _latest_price(meta: dict, stamps: list) -> tuple[int, float]:
    """The newest price the feed published: regular session, or a later pre/post trade."""
    regular_time = int(meta.get("regularMarketTime") or (stamps[-1] if stamps else 0))
    choices: list[tuple[int, float]] = []
    regular = meta.get("regularMarketPrice")
    if regular is not None:
        try:
            price = float(regular)
        except (TypeError, ValueError):
            price = 0.0
        if price > 0:
            choices.append((regular_time, price))
    for time_key, price_key in (("postMarketTime", "postMarketPrice"), ("preMarketTime", "preMarketPrice")):
        try:
            moment = int(meta.get(time_key) or 0)
            price = float(meta.get(price_key) or 0)
        except (TypeError, ValueError):
            continue
        if moment > 0 and price > 0:
            choices.append((moment, price))
    if not choices:
        return regular_time, 0.0
    return max(choices, key=lambda item: item[0])


def aggregate_session(bars: list[Bar], bucket: int, symbol: str) -> list[Bar]:
    """John Carter session bars. Cash stocks and ETFs use 9:30 New York buckets."""
    row = market_row(symbol)
    cash = str(row.get("category") or "") in {"stock", "etf"}
    groups: dict[str, list[Bar]] = {}
    order: list[str] = []
    for bar in bars:
        if " " not in bar.date:
            continue
        day, clock = bar.date.split(" ", 1)
        hour_text, minute_text = clock.split(":")[:2]
        minute = int(hour_text) * 60 + int(minute_text)
        weekday = datetime.strptime(day, "%Y-%m-%d").weekday()
        if cash:
            if weekday >= 5 or minute < 9 * 60 + 30 or minute >= 16 * 60:
                continue
            slot = (minute - (9 * 60 + 30)) // bucket
        else:
            slot = minute // bucket
        key = f"{day}:{slot}"
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(bar)
    return [_merge(groups[key]) for key in order]


def aggregate_hours(bars: list[Bar], size: int) -> list[Bar]:
    grouped: list[Bar] = []
    chunk: list[Bar] = []
    for bar in bars:
        chunk.append(bar)
        if len(chunk) == size:
            grouped.append(_merge(chunk))
            chunk = []
    if chunk:
        grouped.append(_merge(chunk))
    return grouped


def aggregate_quarters(bars: list[Bar]) -> list[Bar]:
    groups: dict[str, list[Bar]] = {}
    order: list[str] = []
    for bar in bars:
        month = int(bar.date[5:7])
        key = bar.date[:4] + "-Q" + str((month - 1) // 3 + 1)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(bar)
    return [_merge(groups[key], label=key) for key in order]


def _merge(chunk: list[Bar], label: str | None = None) -> Bar:
    return Bar(
        label or chunk[-1].date,
        chunk[0].open,
        max(bar.high for bar in chunk),
        min(bar.low for bar in chunk),
        chunk[-1].close,
        sum(bar.volume for bar in chunk),
    )


def _bar_dict(bar: Bar) -> dict[str, float | str]:
    return {
        "date": bar.date,
        "open": bar.open,
        "high": bar.high,
        "low": bar.low,
        "close": bar.close,
        "volume": bar.volume,
    }


def _request(yahoo: str, interval: str, span: str, refresh: bool) -> dict:
    key = (yahoo, interval, span)
    now = time.monotonic()
    with _LOCK:
        cached = _CACHE.get(key)
        if cached and not refresh and now - cached[0] < _TTL:
            return cached[1]
    url = _URL.format(symbol=urllib.request.quote(yahoo), interval=interval, span=span)
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise ValueError(f"No market quote for {yahoo}") from exc
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        raise ValueError("The quote feed did not answer. Check this computer's connection.") from exc
    if not isinstance(payload, dict):
        raise ValueError("The quote feed returned an unexpected response")
    with _LOCK:
        _CACHE[key] = (now, payload)
    return payload
