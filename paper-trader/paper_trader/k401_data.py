"""Market and dividend reads for the Master 401k ETF watchlist.

Anything a provider does not publish stays None. Upcoming ex-dividend dates
come only from a provider and are never projected from past payouts.
"""

from __future__ import annotations

import json
import math
import statistics
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta

from paper_trader import quotes
from paper_trader.zones import zone

_NEW_YORK = zone("America/New_York")
_FALLBACK_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?interval={interval}&range={span}&includePrePost=false"
DIP_PCT = 5.0
CROSS_LOOKBACK = 5
PERIODS = {"Weekly": 52, "Monthly": 12, "Quarterly": 4, "Semiannual": 2, "Annual": 1}
_BY_COUNT = {v: k for k, v in PERIODS.items()}


def today_ny() -> date:
    return datetime.now(_NEW_YORK).date()


def _num(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _day(stamp) -> date:
    return datetime.fromtimestamp(int(stamp), _NEW_YORK).date()


def fetch_chart(symbol: str) -> dict:
    template = getattr(quotes, "_URL", _FALLBACK_URL)
    url = template.format(symbol=urllib.parse.quote(quotes.yahoo_symbol(symbol)), interval="1d", span="2y")
    request = urllib.request.Request(url + "&events=div", headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=12) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"No market quote for {symbol}") from exc
    if not isinstance(payload, dict):
        raise ValueError("The quote feed returned an unexpected response")
    return payload


def parse_dividends(payload: dict) -> list[tuple[date, float]]:
    rows = (payload.get("chart") or {}).get("result") or []
    events = ((rows[0] or {}).get("events") or {}).get("dividends") or {} if rows else {}
    found: dict[date, float] = {}
    for item in events.values() if isinstance(events, dict) else []:
        if not isinstance(item, dict):
            continue
        amount, stamp = _num(item.get("amount")), _num(item.get("date"))
        if amount and amount > 0 and stamp:
            day = _day(stamp)
            found[day] = found.get(day, 0.0) + amount
    return sorted(found.items())


def infer_frequency(days: list[date]) -> str | None:
    recent = days[-13:]
    gaps = [(b - a).days for a, b in zip(recent, recent[1:])]
    if not gaps:
        return None
    gap = statistics.median(gaps)
    for name, low, high in (("Weekly", 5, 10), ("Monthly", 24, 38), ("Quarterly", 75, 110), ("Semiannual", 150, 215), ("Annual", 320, 410)):
        if low <= gap <= high:
            return name
    return None


def parse_schwab(payload, symbols) -> dict[str, dict]:
    out: dict[str, dict] = {}
    if not isinstance(payload, dict):
        return out
    for symbol in symbols:
        entry = payload.get(symbol)
        if not isinstance(entry, dict):
            continue
        fund = entry.get("fundamental") if isinstance(entry.get("fundamental"), dict) else {}
        quote = entry.get("quote") if isinstance(entry.get("quote"), dict) else {}
        ex_date = None
        try:
            parsed = date.fromisoformat(str(fund.get("divExDate") or "")[:10])
            if parsed.year >= 2000:
                ex_date = parsed.isoformat()
        except ValueError:
            pass
        count = _num(fund.get("divFreq"))
        last = _num(quote.get("lastPrice"))
        out[symbol] = {
            "ex_date": ex_date,
            "frequency": _BY_COUNT.get(int(count)) if count else None,
            "yield": _num(fund.get("divYield")) or None,
            "price": last if last and last > 0 else None,
            "change_pct": _num(quote.get("netPercentChange")),
            "high_52w": _num(quote.get("52WeekHigh")) or None,
            "low_52w": _num(quote.get("52WeekLow")) or None,
        }
    return out


def fetch_schwab(symbols) -> dict[str, dict]:
    """One batched read, only when Schwab is already connected."""
    try:
        from paper_trader import schwab_client

        store = schwab_client.load_store()
        if not (store.get("access_token") or store.get("refresh_token")):
            return {}
        url = schwab_client.QUOTES_URL + "?" + urllib.parse.urlencode({"symbols": ",".join(symbols), "fields": "quote,fundamental"})
        code, body, _latency = schwab_client._get(url)
        if not 200 <= code < 300:
            return {}
        return parse_schwab(schwab_client._json_body(body), symbols)
    except Exception:
        return {}


def _pct(a: float, b: float) -> float:
    return round((a / b - 1.0) * 100.0, 2)


def analyze(bars, dividends, schwab: dict | None = None, today: date | None = None, as_of: int = 0) -> dict:
    today = today or today_ny()
    schwab = schwab or {}
    row = {
        "price": None, "change_pct": None, "high_52w": None, "low_52w": None,
        "from_high_pct": None, "from_low_pct": None, "sma200": None, "vs_sma_pct": None,
        "cross_date": None, "ttm_yield": None, "ttm_div": None, "frequency": None,
        "last_ex": None, "next_ex": None, "ex_source": None, "source": None,
        "bar_date": None, "as_of": as_of or None, "signal": "Unread", "tone": "muted",
    }
    if bars:
        closes = [b.close for b in bars]
        price = closes[-1]
        last_day = date.fromisoformat(bars[-1].date[:10])
        row.update(price=round(price, 4), source="Yahoo", bar_date=last_day.isoformat())
        if len(closes) > 1:
            row["change_pct"] = _pct(price, closes[-2])
        start = last_day - timedelta(days=365)
        if date.fromisoformat(bars[0].date[:10]) <= start + timedelta(days=7):
            window = [b for b in bars if date.fromisoformat(b.date[:10]) > start]
            row["high_52w"] = round(max(b.high for b in window), 4)
            row["low_52w"] = round(min(b.low for b in window), 4)
        if len(closes) >= 200:
            sma = sum(closes[-200:]) / 200
            row["sma200"] = round(sma, 4)
            row["vs_sma_pct"] = _pct(price, sma)
            if price < sma:
                for i in range(len(closes) - 1, max(200, len(closes) - CROSS_LOOKBACK) - 1, -1):
                    now_sma = sum(closes[i - 199:i + 1]) / 200
                    prev_sma = sum(closes[i - 200:i]) / 200
                    if closes[i] < now_sma and closes[i - 1] >= prev_sma:
                        row["cross_date"] = bars[i].date[:10]
                        break
    elif schwab.get("price"):
        row.update(price=schwab["price"], change_pct=schwab.get("change_pct"), high_52w=schwab.get("high_52w"),
                   low_52w=schwab.get("low_52w"), source="Schwab")
    price = row["price"]
    if price:
        if row["high_52w"]:
            row["from_high_pct"] = _pct(price, max(row["high_52w"], price))
        if row["low_52w"]:
            row["from_low_pct"] = _pct(price, min(row["low_52w"], price))

    past = [(d, a) for d, a in dividends if d <= today]
    future = [d for d, _a in dividends if d > today]
    if future:
        row["next_ex"], row["ex_source"] = future[0].isoformat(), "Yahoo"
    if past:
        row["last_ex"] = past[-1][0].isoformat()
        row["ex_source"] = row["ex_source"] or "Yahoo"
        freq = infer_frequency([d for d, _a in past])
        row["frequency"] = freq
        window = [a for d, a in past if d > today - timedelta(days=365)]
        if freq:
            # Count the last N payouts so calendar drift or a late feed entry
            # does not add or drop one. Older payouts age out after a grace period.
            count = PERIODS[freq]
            grace = max(10, 365 // count // 2)
            window = [a for d, a in past[-count:] if d > today - timedelta(days=365 + grace)]
        if window and price:
            row["ttm_div"] = round(sum(window), 4)
            row["ttm_yield"] = round(sum(window) / price * 100, 2)
    if schwab.get("ex_date"):
        ex = date.fromisoformat(schwab["ex_date"])
        if ex > today:
            row["next_ex"], row["ex_source"] = ex.isoformat(), "Schwab"
        elif not row["last_ex"] or ex.isoformat() > row["last_ex"]:
            row["last_ex"] = ex.isoformat()
            if not row["next_ex"]:
                row["ex_source"] = "Schwab"
    if not row["frequency"]:
        row["frequency"] = schwab.get("frequency")

    if row["cross_date"]:
        row["signal"], row["tone"] = "Crossed below 200 SMA", "down"
    elif row["from_high_pct"] is not None and row["from_high_pct"] <= -DIP_PCT:
        row["signal"], row["tone"] = "Dip ≥5% off high", "warn"
    elif row["vs_sma_pct"] is not None:
        up = row["vs_sma_pct"] >= 0
        row["signal"], row["tone"] = ("Above 200 SMA", "up") if up else ("Below 200 SMA", "down")
    elif price:
        row["signal"] = "Trend unread"
    return row


def read_symbol(symbol: str, schwab: dict | None = None) -> dict:
    try:
        payload = fetch_chart(symbol)
        bars, meta = quotes.parse_chart(payload, intraday=False)
        return analyze(bars, parse_dividends(payload), schwab, as_of=int(meta.get("as_of") or 0))
    except Exception:
        return analyze([], [], schwab)
