"""Night futures board. Closed bars only. A missing quote stays unread."""

from __future__ import annotations

from typing import Any

from paper_trader.learn import closed_bars, mood
from paper_trader.model import Bar
from paper_trader.samples import market_row


def catalog_futures() -> list[str]:
    from paper_trader.samples import search_symbols

    found = search_symbols("", "future", 80)
    rows = found.get("symbols") if isinstance(found, dict) else None
    names: list[str] = []
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, dict) and row.get("symbol"):
                names.append(str(row["symbol"]).upper())
    return names


def night_read(symbol: str, bars: list[Bar], price: float | None = None) -> dict[str, Any]:
    """GREEN when the last closed bar is up and the closed-bar mood is Greed."""
    text = str(symbol or "").upper()
    closed = closed_bars(list(bars or []), text)
    live = float(price) if price and float(price) > 0 else (float(bars[-1].close) if bars else 0.0)
    if len(closed) < 21 or live <= 0:
        return {
            "symbol": text,
            "green": False,
            "score": None,
            "price": live if live > 0 else None,
            "change_pct": None,
            "detail": "Night read unread. Not enough closed bars.",
        }
    tone = mood(closed)
    score = tone.get("score")
    last = closed[-1]
    prev = closed[-2]
    change = ((last.close / prev.close) - 1.0) * 100.0 if prev.close else None
    green = score is not None and int(score) >= 65 and last.close > prev.close
    name = text
    try:
        name = str(market_row(text).get("name") or text)
    except ValueError:
        name = text
    return {
        "symbol": text,
        "name": name,
        "green": green,
        "score": score,
        "price": live,
        "change_pct": None if change is None else round(change, 2),
        "as_of": last.date,
        "detail": ("GREEN" if green else "RED") + " · closed-bar mood " + str(tone.get("label") or "unread"),
    }


def rank_night(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Best GREEN futures first. Circle 1 is the best night trade."""
    ready = [row for row in rows if row.get("green") and row.get("score") is not None]
    ready.sort(key=lambda row: (-int(row.get("score") or 0), -float(row.get("change_pct") or 0), str(row.get("symbol") or "")))
    ranked: list[dict[str, Any]] = []
    for index, row in enumerate(ready, start=1):
        item = dict(row)
        item["rank"] = index if index <= 3 else None
        ranked.append(item)
    return ranked


def buy_block(symbol: str, bars: list[Bar], price: float | None = None) -> str:
    read = night_read(symbol, bars, price)
    if read.get("green"):
        return ""
    if read.get("score") is None:
        return str(read.get("detail") or "Night read unread. No futures buy was invented.")
    return f"{str(symbol or '').upper()} is RED on the closed-bar night read. Paper futures buy waits for GREEN."
