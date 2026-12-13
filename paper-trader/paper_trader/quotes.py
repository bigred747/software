"""Market quotes for the paper desk. Orders are never sent to a broker."""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import datetime, timedelta, timezone

from paper_trader.model import Bar, validate_bars
from paper_trader.samples import market_row

_CACHE: dict[tuple[str, str, str], tuple[float, dict]] = {}
_LOCK = threading.Lock()
# Short TTL keeps the open chart fresh in RTH without hammering the feed on every click.
_TTL = 6.0
_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval={interval}&range={span}&includePrePost=false"

_FRAMES = {
    "1m": ("1m", "5d"),
    "5m": ("5m", "1mo"),
    "15m": ("15m", "1mo"),
    "30m": ("30m", "60d"),
    "1h": ("60m", "3mo"),
    "4h": ("60m", "6mo"),
    "1D": ("1d", "2y"),
    "1W": ("1wk", "5y"),
    # "max" makes Yahoo answer with 3-month bars, which would make the monthly frame a quarterly one.
    "1M": ("1mo", "20y"),
    "1Q": ("1mo", "20y"),
}


_HISTORY_SINK: Callable[[str, list[Bar]], None] | None = None


def set_history_sink(sink: Callable[[str, list[Bar]], None] | None) -> None:
    """Receive every validated daily load. The ML store uses it to keep real bars for training."""
    global _HISTORY_SINK
    _HISTORY_SINK = sink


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


def load_bars(symbol: str, refresh: bool = False) -> list[Bar]:
    payload = fetch_frame(symbol, "1D", refresh=refresh)
    bars = [
        Bar(str(bar["date"]), float(bar["open"]), float(bar["high"]), float(bar["low"]), float(bar["close"]), float(bar["volume"]))
        for bar in payload["bars"]
    ]
    if len(bars) < 40:
        raise ValueError(f"The quote for {symbol} does not have enough daily bars yet")
    validate_bars(bars)
    sink = _HISTORY_SINK
    if sink is not None:
        try:
            sink(symbol, bars)
        except Exception:  # noqa: BLE001 - storing history must never break a quote
            log.warning("history sink failed", exc_info=True)
    return bars


def cached_as_of(symbol: str) -> int:
    """Epoch seconds of the newest print in the daily-quote cache, or 0. Never touches the network."""
    key = (yahoo_symbol(symbol), "1d", "2y")
    with _LOCK:
        cached = _CACHE.get(key)
    if not cached:
        return 0
    try:
        result = (cached[1].get("chart") or {}).get("result") or []
        meta = result[0].get("meta") or {}
        stamps = result[0].get("timestamp") or []
        return int(_latest_price(meta, stamps)[0])
    except (AttributeError, IndexError, TypeError, ValueError):
        return 0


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
    raw = _request(yahoo, interval, span, refresh=refresh)
    bars, meta = parse_chart(
        raw, intraday=interval not in {"1d", "1wk", "1mo"}, symbol=symbol, period=interval in {"1wk", "1mo"}
    )
    if interval in {"1wk", "1mo"}:
        bars = merge_duplicate_period(bars, interval)
    if frame == "4h":
        bars = aggregate_hours(bars, 4)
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
        "live_price": meta.get("live_price"),
        "note": "Market quote. Paper orders stay on this device.",
    }


def _period_key(date_label: str, interval: str) -> str:
    if interval == "1mo":
        return date_label[:7]
    try:
        year, week, _ = datetime.strptime(date_label[:10], "%Y-%m-%d").isocalendar()
    except ValueError:
        return date_label
    return f"{year}-W{week:02d}"


def merge_duplicate_period(bars: list[Bar], interval: str) -> list[Bar]:
    """Yahoo ends weekly and monthly history with the current period AND a second row for today.

    Left alone, the forming week or month shows up twice, so the newest bar looks like a new period
    and every swing, pivot and settled-bar rule reads the wrong bar. Fold today's row into the period.
    """
    if len(bars) < 2:
        return bars
    period, today = bars[-2], bars[-1]
    if _period_key(period.date, interval) != _period_key(today.date, interval):
        return bars
    merged = Bar(
        period.date,
        period.open,
        max(period.high, today.high),
        min(period.low, today.low),
        today.close,
        period.volume,
    )
    return [*bars[:-2], merged]


def parse_chart(payload: dict, intraday: bool, symbol: str = "", period: bool = False) -> tuple[list[Bar], dict]:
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
        if period and moment.hour >= 20:
            # Weekly and monthly rows are stamped at local midnight; the fixed winter offset reads a
            # summer-time stamp as 23:00 the evening before, which would file July under June.
            moment += timedelta(hours=12)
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
    # Only overlay a live print onto today's *forming* bar. Never mutate a closed
    # historical bar (that was a lookahead / history-corruption leak).
    if bars and live > 0 and not intraday:
        from paper_trader.clock import bar_is_forming

        last = bars[-1]
        probe = symbol or str(meta.get("symbol") or "SPY")
        if bar_is_forming(probe, last.date):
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
        "live_price": live if live > 0 else None,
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


ATTEMPTS = 3
_BACKOFF_S = 0.5
_RETRY_STATUS = frozenset({429, 500, 502, 503, 504})
log = logging.getLogger("paper_trader.quotes")


def _fetch_json(url: str, yahoo: str) -> object:
    """GET with bounded retries on transient failures. A missing symbol (404) fails at once."""
    request = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    last: Exception | None = None
    for attempt in range(ATTEMPTS):
        if attempt:
            time.sleep(_BACKOFF_S * (2 ** (attempt - 1)))
        try:
            with urllib.request.urlopen(request, timeout=8) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code not in _RETRY_STATUS:
                raise ValueError(f"No market quote for {yahoo}") from exc
            last = exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last = exc
        log.warning("quote request retry", extra={"symbol": yahoo, "attempt": attempt + 1})
    if isinstance(last, urllib.error.HTTPError):
        raise ValueError(f"No market quote for {yahoo}") from last
    raise ValueError("The quote feed did not answer. Check this computer's connection.") from last


def _request(yahoo: str, interval: str, span: str, refresh: bool) -> dict:
    key = (yahoo, interval, span)
    now = time.monotonic()
    with _LOCK:
        cached = _CACHE.get(key)
        if cached and not refresh and now - cached[0] < _TTL:
            return cached[1]
    url = _URL.format(symbol=urllib.request.quote(yahoo), interval=interval, span=span)
    payload = _fetch_json(url, yahoo)
    if not isinstance(payload, dict):
        raise ValueError("The quote feed returned an unexpected response")
    with _LOCK:
        _CACHE[key] = (now, payload)
    return payload
