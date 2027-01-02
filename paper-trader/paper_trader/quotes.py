"""Market quotes for the paper desk. Orders are never sent to a broker."""

from __future__ import annotations

import http.client
import json
import math
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

from paper_trader import quote_frames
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
_GOOD: dict[tuple[str, str], tuple[float, dict]] = {}
_FAILED: dict[tuple[str, str], tuple[float, str]] = {}
_ROUTES: dict[tuple[str, str], tuple[float, tuple[str, str]]] = {}
_FLIGHTS: dict[tuple[str, str], threading.Lock] = {}
_GOOD_LIMIT = 400
_CACHE_LIMIT = 120
_FAIL_TTL = 10.0
_ROUTE_TTL = 1800.0
_RETRY_WAIT = 0.4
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
    "1W": ("1wk", "5y-cal"),
    "1M": ("1mo", "all"),
    "1Q": ("1mo", "all"),
}


def frame_ids() -> tuple[str, ...]:
    """The ten standard windows. Carter windows are listed by all_frame_ids."""
    return tuple(frame for frame in _FRAMES if frame not in {"39m", "78m", "195m"})


def all_frame_ids() -> tuple[str, ...]:
    return tuple(_FRAMES)


INTERNAL_SYMBOLS = frozenset({"^VIX", "^VXN", "^VIX9D", "^TNX", "DX-Y.NYB", "RSP"})


def yahoo_symbol(symbol: str) -> str:
    if symbol in INTERNAL_SYMBOLS:
        return symbol
    row = market_row(symbol)
    if str(row["category"]) == "future":
        return symbol + "=F"
    return symbol.replace(".", "-")  # Yahoo writes share classes as BRK-B.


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
    payload = _fresh_frame(symbol, "1D", refresh=refresh)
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
    row = {"ok": False, "stamps": [], "closes": [], "meta": {}}
    for span in (("7d", "8d") if yahoo.endswith("=F") else ("5d", "7d")):
        url = (
            "https://query1.finance.yahoo.com/v8/finance/chart/"
            + urllib.request.quote(yahoo)
            + "?interval=1m&range=" + span + "&includePrePost="
            + flag
        )
        try:
            payload = _get_json(url)
            result = ((payload.get("chart") or {}).get("result") or [None])[0] or {}
            quote = ((result.get("indicators") or {}).get("quote") or [{}])[0]
            row = {
                "ok": True,
                "stamps": result.get("timestamp") or [],
                "closes": quote.get("close") or [],
                "meta": result.get("meta") or {},
            }
        except (OSError, http.client.HTTPException, ValueError, AttributeError, IndexError, TypeError):
            break
        if any(close is not None for close in row["closes"]):
            break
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
        return _futures_session_price(base, stamps, closes, meta, moment, crypto=True)
    if future_symbol(text):
        return _futures_session_price(base, stamps, closes, meta, moment)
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


def _futures_session_price(base: dict, stamps: list, closes: list, meta: dict, moment: datetime, crypto: bool = False) -> dict:
    """Futures and crypto trade around the clock, so the box follows their own clock."""
    from paper_trader.session_guard import futures_night_open

    is_open = crypto or futures_night_open(moment)
    base["mode"] = "regular" if is_open else "after_hours"
    base["label"] = "24H MARKET" if crypto else "FUTURES SESSION" if is_open else "FUTURES CLOSED"
    stamp, price = _latest_matching(stamps, closes, lambda local: True)
    try:
        meta_price = float(meta.get("regularMarketPrice") or 0)
        meta_time = int(meta.get("regularMarketTime") or 0)
    except (TypeError, ValueError):
        meta_price, meta_time = 0.0, 0
    if meta_price > 0 and meta_time > stamp:
        stamp, price = meta_time, meta_price
    if stamp <= 0 or price <= 0:
        base["detail"] = ("Crypto" if crypto else "Futures") + " price is unread. No price was invented."
        return base
    age = moment.timestamp() - float(stamp)
    live = is_open and 0 <= age <= QUOTE_STALE_SEC
    if crypto:
        detail = "Crypto trades around the clock." + ("" if live else " A newer print has not arrived.")
    elif live:
        detail = "Futures session price, live."
    elif is_open:
        detail = "Latest real futures print. A newer print has not arrived."
    else:
        detail = "Last real futures print. The futures session is closed."
    base.update(ok=True, price=price, as_of=stamp, live=live, best_buy=price, best_sell=price, detail=detail)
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
    chart = _chart_bars(text, include_prepost=phase != "core" and not crypto_symbol(text))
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
        + "?interval=1m&range=" + ("7d" if yahoo.endswith("=F") else "1d") + "&includePrePost=true"
    )
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (OSError, http.client.HTTPException, ValueError):
        return {"ok": False, "detail": "After-hours quote is unread. No price was invented."}
    try:
        result = ((payload.get("chart") or {}).get("result") or [None])[0] or {}
        quote = ((result.get("indicators") or {}).get("quote") or [{}])[0]
        stamps = result.get("timestamp") or []
        closes = quote.get("close") or []
    except (AttributeError, IndexError, TypeError):
        return {"ok": False, "detail": "After-hours quote is unread. No price was invented."}
    return after_hours_print(stamps, closes, now=now)


def _fresh_frame(symbol: str, frame: str, refresh: bool = False) -> dict:
    """Bars for orders and signals. Cached bars from a failed read are refused."""
    payload = fetch_frame(symbol, frame, refresh=refresh)
    if payload.get("stale"):
        raise ValueError(str(payload.get("stale_reason") or "The quote feed did not answer."))
    return payload


def buy_quote_block(symbol: str, refresh: bool = True) -> str:
    """Live quote gate for a paper buy. Sample-bar tests replace load_bars and skip this clock."""
    if _REAL_LOAD_BARS is not None and load_bars is not _REAL_LOAD_BARS:
        return ""
    try:
        payload = fetch_frame(symbol, "1D", refresh=refresh)
    except ValueError as exc:
        return str(exc) or "The quote feed did not answer. Paper buy waits for a fresh quote."
    if payload.get("stale"):
        return "The quote feed did not answer and only stale cached bars are left. Paper buy waits for a fresh quote."
    try:
        as_of = int(payload.get("as_of") or 0)
    except (TypeError, ValueError):
        as_of = 0
    return stale_buy_reason(symbol, as_of)


def load_bars(symbol: str, refresh: bool = False) -> list[Bar]:
    payload = _fresh_frame(symbol, "1D", refresh=refresh)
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


def _market_kind(symbol: str) -> str:
    if crypto_symbol(symbol):
        return "crypto"
    if symbol in INTERNAL_SYMBOLS:
        return "cash" if symbol == "RSP" else "index"
    category = str(market_row(symbol).get("category") or "")
    if category in {"stock", "etf"}:
        return "cash"
    return category


def _shape(bars: list[Bar], frame: str, symbol: str, kind: str) -> list[Bar]:
    if frame == "4h":
        return quote_frames.session_buckets(bars, 240, symbol, kind)
    if frame in {"39m", "78m", "195m"}:
        return aggregate_session(bars, int(frame[:-1]), symbol)
    if frame == "1Q":
        return aggregate_quarters(bars)
    return bars


def _read(yahoo: str, interval: str, span: str, refresh: bool) -> tuple[list[Bar], dict]:
    raw = _request(yahoo, interval, span, refresh=refresh)
    return parse_chart(raw, intraday=interval not in {"1d", "1wk", "1mo"}, interval=interval)


def _rebuilt(yahoo: str, interval: str, kind: str, refresh: bool) -> tuple[list[Bar], dict]:
    """Daily, weekly, or monthly bars from real hourly bars when the feed has none."""
    hourly, meta = _read(yahoo, "60m", "730d", refresh)
    daily = quote_frames.daily_from_intraday(hourly, kind)
    if len(daily) > 1 and kind == "future":
        daily = daily[1:]  # The window usually opens mid-session.
    if daily and meta.get("live", 0) > 0:
        daily[-1] = _with_price(daily[-1], meta["live"])
    return (daily if interval == "1d" else quote_frames.regroup(daily, interval)), meta


def _load_frame(symbol: str, frame: str, refresh: bool) -> dict:
    yahoo = yahoo_symbol(symbol)
    kind = _market_kind(symbol)
    interval, span = quote_frames.primary(frame, _FRAMES[frame], kind, symbol)
    daily_kind = interval in {"1d", "1wk", "1mo"}
    floor = quote_frames.THIN_FUTURES.get(interval, 1) if kind == "future" else 1
    tries = [(interval, span)] + [item for item in quote_frames.FALLBACKS[frame] if item != (interval, span)]
    route = (yahoo, frame)
    with _LOCK:
        known = _ROUTES.get(route)
    if known and time.monotonic() - known[0] < _ROUTE_TTL:
        tries = [known[1]] + [item for item in tries if item != known[1] and item != (interval, span)]
    bars: list[Bar] = []
    meta: dict = {}
    source = "feed"
    error: ValueError | None = None
    for attempt in tries:
        try:
            if attempt[0] == "rebuilt":
                raw_bars, found = _rebuilt(yahoo, interval, kind, refresh)
            else:
                raw_bars, found = _read(yahoo, attempt[0], attempt[1], refresh)
        except FeedDown:
            raise
        except ValueError as exc:
            error = error or exc
            if attempt == tries[0] and str(getattr(exc, "code", "")) == "404":
                raise
            continue
        if len(raw_bars) > len(bars) or (raw_bars and len(raw_bars) >= floor):
            bars, meta = raw_bars, found
            source = "hourly" if attempt[0] == "rebuilt" else "feed"
        if len(bars) >= floor:
            if attempt != (interval, span) and attempt != tries[0]:
                with _LOCK:
                    _ROUTES[route] = (time.monotonic(), attempt)
            break
        if kind == "future" and daily_kind and attempt[0] != "rebuilt":
            break  # Another range of the same missing history will not help.
    if daily_kind and len(bars) < floor and source == "feed":
        try:
            rebuilt, found = _rebuilt(yahoo, interval, kind, refresh)
        except FeedDown:
            raise
        except ValueError:
            rebuilt, found = [], {}
        if len(rebuilt) > len(bars):
            bars, meta, source = rebuilt, found, "hourly"
            with _LOCK:
                _ROUTES[route] = (time.monotonic(), ("rebuilt", "730d"))
    if interval == "1mo" and source == "feed" and kind == "future" and bars:
        since = (datetime.now(timezone.utc) - timedelta(days=700)).date().isoformat()
        if quote_frames.has_month_gap(bars, since):
            try:
                daily, _ = _read(yahoo, "1d", "2y", False)
                bars = quote_frames.fill_months(bars, daily)
            except ValueError:
                pass
    bars = _shape(bars, frame, symbol, kind)
    if not bars:
        if error is not None and not meta:
            raise error
        raise ValueError(f"No market quote for {symbol}")
    if not daily_kind and len(bars) > quote_frames.MAX_INTRADAY_BARS:
        bars = bars[-quote_frames.MAX_INTRADAY_BARS:]
    note = "Market quote. Paper orders stay on this device."
    if source == "hourly":
        note = "Built from real hourly bars because the feed has no daily history. Paper orders stay on this device."
    return {
        "symbol": symbol,
        "frame": frame,
        "bars": [_bar_dict(bar) for bar in bars],
        "as_of": meta["as_of"],
        "price": meta["price"],
        "exchange": meta["exchange"],
        "note": note,
        "source": source,
        "stale": False,
    }


def _stale_copy(payload: dict, saved: float, reason: str) -> dict:
    out = dict(payload)
    out.update(
        stale=True,
        cached_at=int(saved),
        stale_reason=reason,
        note="STALE: the quote feed did not answer. These are the last real bars received. Buys wait for a fresh quote.",
    )
    return out


def fetch_frame(symbol: str, frame: str, refresh: bool = False) -> dict:
    """Bars for one timeframe. A failed read serves the last good bars marked stale."""
    if frame not in _FRAMES:
        raise ValueError("Unknown timeframe")
    yahoo_symbol(symbol)
    key = (symbol, frame)
    with _LOCK:
        lock = _FLIGHTS.setdefault(key, threading.Lock())
        before = _GOOD.get(key)
    with lock:
        with _LOCK:
            good = _GOOD.get(key)
            failed = _FAILED.get(key)
        if good and good is not before:
            return good[1]  # Another caller just fetched the same bars.
        if good and failed and not refresh and time.monotonic() - failed[0] < _FAIL_TTL:
            return _stale_copy(good[1], good[0], failed[1])
        try:
            payload = _load_frame(symbol, frame, refresh)
        except ValueError as exc:
            if not good:
                raise
            with _LOCK:
                _FAILED[key] = (time.monotonic(), str(exc))
            return _stale_copy(good[1], good[0], str(exc))
        with _LOCK:
            _FAILED.pop(key, None)
            _GOOD.pop(key, None)
            _GOOD[key] = (time.time(), payload)
            while len(_GOOD) > _GOOD_LIMIT:
                old = next(iter(_GOOD))
                _GOOD.pop(old, None)
                _FAILED.pop(old, None)
                _FLIGHTS.pop(old, None)
        return payload


def _with_price(bar: Bar, live: float) -> Bar:
    return Bar(bar.date, bar.open, max(bar.high, live, bar.open), min(bar.low, live, bar.open), live, bar.volume)


def parse_chart(payload: dict, intraday: bool, interval: str = "") -> tuple[list[Bar], dict]:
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
    tz = quote_frames.chart_zone(meta)
    grain = str(meta.get("dataGranularity") or "")
    kind = str(meta.get("instrumentType") or "").upper()
    future = kind == "FUTURE" or str(meta.get("symbol") or "").endswith("=F")
    cash = kind in {"EQUITY", "ETF", "MUTUALFUND"}
    step = quote_frames.STEP_MINUTES.get(interval or grain, 0) * 60
    period = interval or grain
    if period == "1mo" and grain in {"1d", "5d", "1wk"}:
        period = grain
    elif period == "1mo" and grain == "3mo":
        period = "3mo"
    rows_out: list[tuple[int, datetime, Bar]] = []
    limit = min(len(stamps), len(opens), len(highs), len(lows), len(closes))
    for index in range(limit):
        if stamps[index] is None or None in (opens[index], highs[index], lows[index], closes[index]):
            continue
        open_ = float(opens[index])
        high = float(highs[index])
        low = float(lows[index])
        close = float(closes[index])
        if not all(math.isfinite(v) and v > 0 for v in (open_, high, low, close)):
            continue
        high = max(high, open_, close)
        low = min(low, open_, close)
        volume = float(volumes[index] or 0) if index < len(volumes) else 0.0
        if not math.isfinite(volume) or volume < 0:
            volume = 0.0
        stamp = int(stamps[index])
        moment = quote_frames.local_time(stamp, tz)
        if intraday:
            label = moment.strftime("%Y-%m-%d %H:%M")
        else:
            label = _day_label(moment, period, future, grain)
        bar = Bar(label, open_, high, low, close, volume)
        if rows_out:
            prev_stamp, prev_moment, prev = rows_out[-1]
            same = label <= prev.date
            if intraday and step and not same and stamp - prev_stamp <= step:
                gap = stamp - prev_stamp
                closing = cash and volume == 0 and gap == step and index == len(stamps) - 1 and open_ == close
                same = gap < step or closing
            if same:
                if intraday and not step:
                    continue
                if not intraday and label < prev.date:
                    continue
                rows_out[-1] = (prev_stamp, prev_moment, quote_frames.fold(prev, bar, overlap=not intraday))
                continue
        rows_out.append((stamp, moment, bar))
    bars = [row[2] for row in rows_out]
    as_of, live = _latest_price(meta, [s for s in stamps if s is not None])
    if bars and live > 0 and not intraday:
        apply = True
        if grain and as_of > 0 and period in {"1d", "1wk", "1mo"}:
            apply = _day_label(quote_frames.local_time(as_of, tz), period, future, grain) <= bars[-1].date
        if apply:
            bars[-1] = _with_price(bars[-1], live)
    if period in {"1d", "5d", "1wk"} and interval == "1mo":
        bars = quote_frames.regroup(bars, "1mo")
    shown = live if live > 0 else (bars[-1].close if bars else 0.0)
    return bars, {
        "as_of": as_of,
        "price": shown,
        "exchange": str(meta.get("exchangeName") or ""),
        "live": live,
    }


def _day_label(moment: datetime, period: str, future: bool, grain: str) -> str:
    day = moment.date()
    minute = moment.hour * 60 + moment.minute
    if grain and period in {"1wk", "1mo", "3mo"} and minute >= 22 * 60 and not future:
        day += timedelta(days=1)  # A fixed-offset midnight that slipped back an hour.
    elif future and grain and minute >= 18 * 60:
        day = quote_frames.futures_day(day, minute)
    elif future and grain and period == "1d" and day.weekday() >= 5:
        day = quote_frames.futures_day(day, minute)
    return quote_frames.period_key(day, period).isoformat()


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
    kind = _market_kind(symbol)
    return quote_frames.session_buckets(bars, bucket, symbol, kind)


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


class FeedDown(ValueError):
    """The feed itself is unreachable or throttling, so other ranges will not help."""


def _get_json(url: str):
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=12) as response:
        return json.loads(response.read().decode("utf-8"))


def _ttl(interval: str, span: str) -> float:
    if span == "730d":
        return 30.0
    return 30.0 if interval in {"1wk", "1mo"} else _TTL


def _request(yahoo: str, interval: str, span: str, refresh: bool) -> dict:
    key = (yahoo, interval, span)
    now = time.monotonic()
    with _LOCK:
        cached = _CACHE.get(key)
        if cached and not refresh and now - cached[0] < _ttl(interval, span):
            return cached[1]
    url = _URL.format(symbol=urllib.request.quote(yahoo), interval=interval, span=span)
    url = url.replace("range=" + span, quote_frames.span_query(span, time.time()))
    for attempt in range(2):
        try:
            payload = _get_json(url)
            break
        except urllib.error.HTTPError as exc:
            if exc.code == 429 or exc.code >= 500:
                if attempt == 0:
                    time.sleep(_RETRY_WAIT)
                    continue
                raise FeedDown(f"The quote feed is busy (HTTP {exc.code}). Try again shortly.") from exc
            error = ValueError(f"No market quote for {yahoo}")
            error.code = exc.code
            raise error from exc
        except (OSError, http.client.HTTPException, ValueError) as exc:
            if attempt == 0:
                time.sleep(_RETRY_WAIT)
                continue
            raise FeedDown("The quote feed did not answer. Check this computer's connection.") from exc
    if not isinstance(payload, dict):
        raise ValueError("The quote feed returned an unexpected response")
    with _LOCK:
        _CACHE.pop(key, None)
        _CACHE[key] = (time.monotonic(), payload)
        while len(_CACHE) > _CACHE_LIMIT:
            _CACHE.pop(next(iter(_CACHE)))
    return payload
