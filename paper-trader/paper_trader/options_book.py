"""Paper option book. Fills use a real Schwab bid or ask. Missing quotes stay unread.

Shadow paper only. Live option orders are not sent. A spread stays research-only
until both legs have a real bid and ask and a later seal opens spread fills.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

MULTIPLIER = 100

# Equity and ETF products the desk already scans. Crypto has no Schwab equity chain.
OPTION_PRODUCTS = (
    "SPY",
    "QQQ",
    "IWM",
    "DIA",
    "NVDA",
    "AAPL",
    "TSLA",
    "AMZN",
    "MSFT",
    "META",
    "AMD",
    "GOOGL",
    "TQQQ",
    "GLD",
    "SMH",
    "VGT",
    "ARKW",
    "SPMO",
    "COPX",
    "ARKQ",
    "MGK",
    "CIBR",
    "UGA",
    "AIRR",
    "GRID",
)


def _num(value: Any) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if number != number:
        return None
    return number


def contract_key(symbol: str, expiration: str, strike: float, right: str) -> str:
    return f"{symbol.upper()} {expiration} {strike:g} {right.upper()}"


def empty_book(start_cash: float) -> dict[str, Any]:
    cash = float(start_cash) if start_cash and start_cash > 0 else 0.0
    return {
        "start_cash": cash,
        "cash": cash,
        "positions": [],
        "working": [],
        "fills": [],
        "closed": [],
        "fires": [],
        "next_id": 1,
        "paper_only": True,
        "live_locked": True,
    }


def load_book(path: Path, start_cash: float) -> dict[str, Any]:
    if not path.is_file():
        return empty_book(start_cash)
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return empty_book(start_cash)
    if not isinstance(raw, dict):
        return empty_book(start_cash)
    book = empty_book(start_cash)
    for key in ("start_cash", "cash", "next_id"):
        if raw.get(key) is not None:
            book[key] = raw[key]
    for key in ("positions", "working", "fills", "closed", "fires"):
        rows = raw.get(key)
        book[key] = [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
    book["paper_only"] = True
    book["live_locked"] = True
    return book


def save_book(path: Path, book: dict[str, Any]) -> None:
    path.write_text(json.dumps(book, indent=2) + "\n", encoding="utf-8")


def find_contract(contracts: list[dict[str, Any]], expiration: str, strike: float, right: str) -> dict[str, Any] | None:
    want_right = str(right or "").upper()
    want_exp = str(expiration or "")
    for row in contracts:
        if not isinstance(row, dict):
            continue
        row_strike = _num(row.get("strike"))
        if row_strike is None:
            continue
        if str(row.get("right") or "").upper() != want_right:
            continue
        if str(row.get("expiration") or "") != want_exp:
            continue
        if abs(row_strike - float(strike)) > 1e-6:
            continue
        return row
    return None


def quote_side(contract: dict[str, Any], side: str) -> float | None:
    """Buy pays the ask. Sell receives the bid. A missing side stays unread."""
    if side == "buy":
        ask = _num(contract.get("ask"))
        return ask if ask is not None and ask > 0 else None
    bid = _num(contract.get("bid"))
    return bid if bid is not None and bid > 0 else None


def _position(book: dict[str, Any], key: str) -> dict[str, Any] | None:
    for row in book.get("positions") or []:
        if row.get("key") == key:
            return row
    return None


def _record_fill(book: dict[str, Any], fill: dict[str, Any]) -> None:
    fills = list(book.get("fills") or [])
    fills.append(fill)
    book["fills"] = fills[-500:]


def record_fire(
    book: dict[str, Any],
    *,
    source: str,
    symbol: str,
    expiration: str = "",
    strike: float = 0,
    right: str = "",
    status: str,
    detail: str,
    price: float | None = None,
    now: int | None = None,
) -> dict[str, Any]:
    """Journal that a manual or auto paper option buy fired. A refusal still records the time."""
    stamp = int(now if now is not None else time.time())
    key = ""
    if symbol and expiration and strike and right:
        key = contract_key(symbol, expiration, float(strike), right)
    label = key or str(symbol or "OPTIONS").upper()
    why = f"option {source} fired · {status}"
    if detail:
        why += " · " + str(detail)
    row = {
        "at": stamp,
        "symbol": str(symbol or "").upper(),
        "label": label,
        "side": "buy",
        "qty": 1,
        "price": price,
        "pnl": 0.0,
        "reason": why,
        "asset": "option",
        "status": status,
        "expiration": expiration,
        "strike": strike,
        "right": right,
    }
    fires = list(book.get("fires") or [])
    fires.append(row)
    book["fires"] = fires[-500:]
    return row


def place_order(
    book: dict[str, Any],
    *,
    symbol: str,
    expiration: str,
    strike: float,
    right: str,
    side: str,
    contracts: int,
    kind: str,
    limit: float | None,
    source: str,
    contract: dict[str, Any] | None,
    session_open: bool,
    now: int | None = None,
    stop: float | None = None,
    tp1: float | None = None,
) -> dict[str, Any]:
    """Place one paper option order against a real contract quote.

    Returns the book plus ok/detail. Does not invent a bid, ask, or contract.
    """
    side = str(side or "").lower()
    kind = str(kind or "market").lower()
    right = str(right or "").upper()
    symbol = str(symbol or "").upper().strip()
    contracts = int(contracts or 0)
    stamp = int(now if now is not None else time.time())
    if side not in {"buy", "sell"}:
        return {"ok": False, "detail": "Side must be buy or sell.", "book": book}
    if right not in {"CALL", "PUT"}:
        return {"ok": False, "detail": "Right must be CALL or PUT.", "book": book}
    if not symbol or not expiration or strike <= 0 or contracts < 1:
        return {"ok": False, "detail": "Option order is missing symbol, expiration, strike, or contracts.", "book": book}
    if contract is None:
        return {"ok": False, "detail": "Schwab option chain is unread. No contract was invented.", "book": book}
    price = quote_side(contract, side)
    if price is None:
        which = "ask" if side == "buy" else "bid"
        return {"ok": False, "detail": f"Schwab {which} is unread. No option fill was invented.", "book": book}

    key = contract_key(symbol, expiration, float(strike), right)
    held = _position(book, key)
    if side == "sell" and (held is None or int(held.get("contracts") or 0) < contracts):
        return {"ok": False, "detail": "No open paper option position to sell.", "book": book}

    limit_price = _num(limit) if kind == "limit" else None
    if kind == "limit" and (limit_price is None or limit_price <= 0):
        return {"ok": False, "detail": "Limit price is unread.", "book": book}

    marketable = True
    if kind == "limit" and limit_price is not None:
        marketable = price <= limit_price if side == "buy" else price >= limit_price

    if not session_open or not marketable:
        order_id = int(book.get("next_id") or 1)
        book["next_id"] = order_id + 1
        working = list(book.get("working") or [])
        working.append(
            {
                "id": order_id,
                "key": key,
                "symbol": symbol,
                "expiration": expiration,
                "strike": float(strike),
                "right": right,
                "side": side,
                "kind": "limit" if kind == "limit" else "market",
                "limit": limit_price if limit_price is not None else price,
                "contracts": contracts,
                "source": source,
                "tif": "DAY",
                "asset": "option",
                "stop": _num(stop) or 0,
                "tp1": _num(tp1),
            }
        )
        book["working"] = working
        why = "options hours closed" if not session_open else "limit not marketable"
        return {
            "ok": True,
            "filled": False,
            "detail": f"Paper option order {order_id} is working · {why}. Journal lists it under Working orders.",
            "book": book,
        }

    return _fill(
        book,
        symbol,
        expiration,
        float(strike),
        right,
        side,
        contracts,
        price,
        source,
        stamp,
        key,
        stop=_num(stop),
        tp1=_num(tp1),
    )


def _fill(
    book: dict[str, Any],
    symbol: str,
    expiration: str,
    strike: float,
    right: str,
    side: str,
    contracts: int,
    price: float,
    source: str,
    stamp: int,
    key: str,
    stop: float | None = None,
    tp1: float | None = None,
) -> dict[str, Any]:
    cost = price * MULTIPLIER * contracts
    cash = float(book.get("cash") or 0)
    held = _position(book, key)
    pnl = 0.0
    if side == "buy":
        if cost > cash + 1e-9:
            return {"ok": False, "detail": "Paper option cash cannot cover this premium. Nothing was filled.", "book": book}
        book["cash"] = round(cash - cost, 4)
        if held is None:
            positions = list(book.get("positions") or [])
            positions.append(
                {
                    "key": key,
                    "symbol": symbol,
                    "expiration": expiration,
                    "strike": strike,
                    "right": right,
                    "contracts": contracts,
                    "entry": price,
                    "opened": stamp,
                    "source": source,
                    "stop": stop,
                    "tp1": tp1,
                }
            )
            book["positions"] = positions
        else:
            total = int(held.get("contracts") or 0) + contracts
            entry = float(held.get("entry") or price)
            held["entry"] = ((entry * int(held.get("contracts") or 0)) + (price * contracts)) / total
            held["contracts"] = total
            if stop is not None:
                held["stop"] = stop
            if tp1 is not None:
                held["tp1"] = tp1
    else:
        assert held is not None
        entry = float(held.get("entry") or 0)
        pnl = round((price - entry) * MULTIPLIER * contracts, 4)
        book["cash"] = round(cash + cost, 4)
        left = int(held.get("contracts") or 0) - contracts
        if left <= 0:
            book["positions"] = [row for row in book.get("positions") or [] if row.get("key") != key]
            closed = list(book.get("closed") or [])
            closed.append(
                {
                    "key": key,
                    "symbol": symbol,
                    "entry": entry,
                    "exit": price,
                    "contracts": contracts,
                    "pnl": pnl,
                    "opened": held.get("opened"),
                    "closed": stamp,
                    "why": source,
                }
            )
            book["closed"] = closed[-300:]
        else:
            held["contracts"] = left
    fill = {
        "at": stamp,
        "symbol": symbol,
        "label": key,
        "side": side,
        "qty": contracts,
        "price": price,
        "pnl": pnl if side == "sell" else 0.0,
        "reason": f"option {source}",
        "asset": "option",
        "expiration": expiration,
        "strike": strike,
        "right": right,
    }
    _record_fill(book, fill)
    return {
        "ok": True,
        "filled": True,
        "detail": f"Paper option {side} filled · {key} · {contracts} · {price}",
        "fill": fill,
        "book": book,
    }


def cancel_working(book: dict[str, Any], order_id: int) -> dict[str, Any]:
    before = list(book.get("working") or [])
    book["working"] = [row for row in before if int(row.get("id") or 0) != int(order_id)]
    if len(book["working"]) == len(before):
        return {"ok": False, "detail": "That working option order was not found.", "book": book}
    return {"ok": True, "detail": f"Canceled working option order {order_id}.", "book": book}


def work_orders(
    book: dict[str, Any],
    quotes: dict[str, dict[str, Any]],
    *,
    session_open: bool,
    now: int | None = None,
) -> dict[str, Any]:
    """Fill working option orders only when the session is open and the quote is real."""
    if not session_open:
        return {
            "ok": True,
            "filled": 0,
            "fills_new": [],
            "book": book,
            "detail": "Options hours are closed. Working option orders stay working.",
        }
    stamp = int(now if now is not None else time.time())
    filled = 0
    fills_new: list[dict[str, Any]] = []
    keep: list[dict[str, Any]] = []
    notes: list[str] = []
    pending = list(book.get("working") or [])
    book["working"] = []
    for order in pending:
        key = str(order.get("key") or "")
        contract = quotes.get(key)
        side = str(order.get("side") or "")
        price = quote_side(contract, side) if isinstance(contract, dict) else None
        limit_price = _num(order.get("limit"))
        kind = str(order.get("kind") or "market")
        marketable = price is not None
        if marketable and kind == "limit" and limit_price is not None and price is not None:
            marketable = price <= limit_price if side == "buy" else price >= limit_price
        if not marketable or price is None:
            keep.append(order)
            continue
        result = _fill(
            book,
            str(order.get("symbol") or ""),
            str(order.get("expiration") or ""),
            float(order.get("strike") or 0),
            str(order.get("right") or ""),
            side,
            int(order.get("contracts") or 0),
            price,
            str(order.get("source") or "working"),
            stamp,
            key,
            stop=_num(order.get("stop")),
            tp1=_num(order.get("tp1")),
        )
        if result.get("ok") and result.get("filled"):
            filled += 1
            if isinstance(result.get("fill"), dict):
                fills_new.append(result["fill"])
            notes.append(str(result.get("detail") or ""))
        else:
            keep.append(order)
            notes.append(str(result.get("detail") or "Working option order stayed working."))
    book["working"] = keep
    return {
        "ok": True,
        "filled": filled,
        "fills_new": fills_new,
        "book": book,
        "detail": " · ".join(notes) if notes else "No working option order filled.",
    }


def mark_positions(book: dict[str, Any], quotes: dict[str, dict[str, Any]]) -> None:
    for row in book.get("positions") or []:
        contract = quotes.get(str(row.get("key") or ""))
        bid = _num(contract.get("bid")) if isinstance(contract, dict) else None
        row["last"] = bid if bid is not None and bid > 0 else None
        entry = _num(row.get("entry"))
        contracts = int(row.get("contracts") or 0)
        if bid is None or entry is None:
            row["pnl"] = None
        else:
            row["pnl"] = round((bid - entry) * MULTIPLIER * contracts, 4)


def journal_rows(book: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    positions = []
    for row in book.get("positions") or []:
        positions.append(
            {
                "symbol": row.get("symbol"),
                "label": row.get("key"),
                "shares": row.get("contracts"),
                "entry": row.get("entry"),
                "last": row.get("last"),
                "pnl": row.get("pnl"),
                "current": True,
                "opened": row.get("opened"),
                "source": "option " + str(row.get("source") or "manual"),
                "asset": "option",
                "expiration": row.get("expiration"),
                "strike": row.get("strike"),
                "right": row.get("right"),
            }
        )
    working = []
    for row in book.get("working") or []:
        working.append(
            {
                "symbol": row.get("key") or row.get("symbol"),
                "underlying": row.get("symbol"),
                "id": "OPT-" + str(row.get("id")),
                "side": row.get("side"),
                "kind": row.get("kind"),
                "stop": row.get("stop") or 0,
                "limit": row.get("limit"),
                "tif": row.get("tif") or "DAY",
                "asset": "option",
                "option_id": row.get("id"),
                "source": row.get("source") or "manual",
            }
        )
    fills = []
    for row in reversed(list(book.get("fills") or [])):
        fills.append(
            {
                "at": row.get("at"),
                "symbol": row.get("symbol"),
                "label": row.get("label") or row.get("symbol"),
                "side": row.get("side"),
                "qty": row.get("qty"),
                "price": row.get("price"),
                "pnl": row.get("pnl"),
                "reason": row.get("reason"),
                "asset": "option",
            }
        )
    for row in reversed(list(book.get("fires") or [])):
        fills.append(
            {
                "at": row.get("at"),
                "symbol": row.get("symbol"),
                "label": row.get("label") or row.get("symbol"),
                "side": "buy",
                "qty": row.get("qty") or 1,
                "price": row.get("price"),
                "pnl": 0.0,
                "reason": row.get("reason"),
                "asset": "option",
            }
        )
    closed = []
    for row in reversed(list(book.get("closed") or [])):
        closed.append(
            {
                "entry_date": _denver(row.get("opened")),
                "exit_date": _denver(row.get("closed")),
                "entry_price": row.get("entry"),
                "exit_price": row.get("exit"),
                "pnl": row.get("pnl"),
                "reason": "option " + str(row.get("why") or "sell") + " · " + str(row.get("key") or row.get("symbol") or ""),
                "asset": "option",
            }
        )
    return {"positions": positions, "working": working, "fills": fills, "closed": closed}


def _denver(stamp: Any) -> str:
    try:
        value = int(stamp or 0)
    except (TypeError, ValueError):
        return ""
    if value <= 0:
        return ""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    try:
        zone = ZoneInfo("America/Denver")
    except Exception:
        zone = None
    when = datetime.fromtimestamp(value, zone) if zone else datetime.fromtimestamp(value)
    return when.strftime("%Y-%m-%d %H:%M")


def book_equity(book: dict[str, Any]) -> float:
    cash = float(book.get("cash") or 0)
    marked = 0.0
    for row in book.get("positions") or []:
        last = _num(row.get("last"))
        entry = _num(row.get("entry")) or 0.0
        price = last if last is not None else entry
        marked += price * MULTIPLIER * int(row.get("contracts") or 0)
    return round(cash + marked, 4)
