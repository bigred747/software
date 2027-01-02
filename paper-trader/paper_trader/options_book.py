"""Paper option book. Fills use a real Schwab bid or ask. Missing quotes stay unread.

Shadow paper only. Live option orders are not sent. A spread or butterfly fills
only when every leg has a real bid and ask. A butterfly is buy-only.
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
        "structures": [],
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
    for key in ("positions", "working", "fills", "closed", "fires", "structures"):
        rows = raw.get(key)
        book[key] = [row for row in rows if isinstance(row, dict)] if isinstance(rows, list) else []
    book["paper_only"] = True
    book["live_locked"] = True
    collapse_duplicate_working(book)
    return book


def working_signature(row: dict[str, Any]) -> str:
    return "|".join(
        [
            str(row.get("key") or ""),
            str(row.get("side") or ""),
            str(row.get("structure") or row.get("right") or ""),
        ]
    )


def collapse_duplicate_working(book: dict[str, Any]) -> int:
    """Keep the first working order for each contract and side. Drop later copies."""
    kept: list[dict[str, Any]] = []
    seen: set[str] = set()
    dropped = 0
    for row in book.get("working") or []:
        if not isinstance(row, dict):
            continue
        mark = working_signature(row)
        if mark in seen:
            dropped += 1
            continue
        seen.add(mark)
        kept.append(row)
    book["working"] = kept
    return dropped


def existing_working(book: dict[str, Any], key: str, side: str, structure: str = "") -> dict[str, Any] | None:
    want = working_signature({"key": key, "side": side, "structure": structure, "right": structure})
    for row in book.get("working") or []:
        if isinstance(row, dict) and working_signature(row) == want:
            return row
    return None


def drop_refusals(book: dict[str, Any], through: int | None = None) -> int:
    """Remove refused fires, all of them or those at or before `through`."""
    rows = list(book.get("fires") or [])
    keep = [r for r in rows if not (r.get("status") == "refused"
                                    and (through is None or (_num(r.get("at")) or 0) <= through))]
    book["fires"] = keep
    return len(rows) - len(keep)


def save_book(path: Path, book: dict[str, Any]) -> None:
    text = json.dumps(book, indent=2) + "\n"
    for attempt in range(6):
        try:
            path.write_text(text, encoding="utf-8")
            return
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(0.05 * (attempt + 1))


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
    side: str = "buy",
) -> dict[str, Any]:
    """Journal that a manual or auto paper option order fired. A refusal still records the time."""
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
        "side": "sell" if str(side or "").lower() == "sell" else "buy",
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
    if status == "refused":
        for old in reversed(fires[-200:]):
            if (old.get("label"), old.get("side"), old.get("reason")) == (label, row["side"], why) \
                    and _denver(old.get("at"))[:10] == _denver(stamp)[:10]:
                old["count"] = int(old.get("count") or 1) + 1
                old["at"] = stamp
                book["fires"] = fires
                return old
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
        already = existing_working(book, key, side, right)
        if already is not None:
            return {
                "ok": True,
                "filled": False,
                "detail": f"Paper option order {already.get('id')} is already working for {key}. A second copy was not added.",
                "book": book,
            }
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
        if order.get("structure"):
            result = place_structure(
                book,
                structure=str(order.get("structure") or ""),
                symbol=str(order.get("symbol") or ""),
                expiration=str(order.get("expiration") or ""),
                legs=list(order.get("legs") or []),
                side=str(order.get("side") or ""),
                contracts=int(order.get("contracts") or 0),
                source=str(order.get("source") or "working"),
                quotes=quotes,
                session_open=True,
                now=stamp,
            )
            if result.get("ok") and result.get("filled"):
                filled += 1
                if isinstance(result.get("fill"), dict):
                    fills_new.append(result["fill"])
                notes.append(str(result.get("detail") or ""))
            else:
                keep.append(order)
                notes.append(str(result.get("detail") or "Working option order stayed working."))
            continue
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
    for row in book.get("structures") or []:
        positions.append(
            {
                "symbol": row.get("symbol"),
                "label": row.get("key"),
                "shares": row.get("contracts"),
                "entry": row.get("entry_cash"),
                "last": row.get("last"),
                "pnl": row.get("pnl"),
                "current": True,
                "opened": row.get("opened"),
                "source": "option " + str(row.get("source") or "manual"),
                "asset": "option",
                "expiration": row.get("expiration"),
                "strike": row.get("strike"),
                "right": row.get("structure"),
                "structure": row.get("structure"),
            }
        )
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
    fills = [row for row in fills if (_num(row.get("price")) or 0) > 0]
    rejections = []
    for row in reversed(list(book.get("fires") or [])):
        if row.get("status") != "refused":
            continue
        rejections.append(
            {
                "at": row.get("at"),
                "symbol": row.get("label") or row.get("symbol"),
                "side": row.get("side") or "buy",
                "reason": row.get("reason"),
                "source": "options",
                "mode": "PAPER",
                "status": "REFUSED",
                "count": int(row.get("count") or 1),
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
    return {"positions": positions, "working": working, "fills": fills, "closed": closed, "rejections": rejections}


def _denver(stamp: Any) -> str:
    try:
        value = int(stamp or 0)
    except (TypeError, ValueError):
        return ""
    if value <= 0:
        return ""
    from datetime import datetime
    from paper_trader.zones import zone

    when = datetime.fromtimestamp(value, zone("America/Denver"))
    return when.strftime("%Y-%m-%d %H:%M")


def _structure_key(symbol: str, expiration: str, structure: str, strike: float) -> str:
    return f"{symbol.upper()} {expiration} {structure} {strike:g}"


def _leg_quote(quotes: dict[str, dict[str, Any]], symbol: str, leg: dict[str, Any]) -> dict[str, Any] | None:
    key = contract_key(symbol, str(leg.get("expiration") or ""), float(leg.get("strike") or 0), str(leg.get("right") or ""))
    row = quotes.get(key)
    return row if isinstance(row, dict) else None


def place_structure(
    book: dict[str, Any],
    *,
    structure: str,
    symbol: str,
    expiration: str,
    legs: list[dict[str, Any]],
    side: str,
    contracts: int,
    source: str,
    quotes: dict[str, dict[str, Any]],
    session_open: bool,
    now: int | None = None,
) -> dict[str, Any]:
    """Open or close one paper spread or butterfly. Every leg needs a real bid and ask."""
    name = str(structure or "").upper()
    side = str(side or "").lower()
    symbol = str(symbol or "").upper().strip()
    contracts = int(contracts or 0)
    stamp = int(now if now is not None else time.time())
    if name == "CALL_BUTTERFLY" and side != "buy":
        return {"ok": False, "detail": "Butterflies are buy only. Selling a butterfly is off.", "book": book}
    if name not in {"PUT_CREDIT_SPREAD", "CALL_CREDIT_SPREAD", "CALL_BUTTERFLY"}:
        return {"ok": False, "detail": "That Options structure is not on this desk.", "book": book}
    if side not in {"buy", "sell"} or not symbol or not expiration or contracts < 1 or not legs:
        return {"ok": False, "detail": "Structure order is missing a side, expiration, or legs.", "book": book}
    if name in {"PUT_CREDIT_SPREAD", "CALL_CREDIT_SPREAD"} and side not in {"buy", "sell"}:
        return {"ok": False, "detail": "Credit spread side must be buy or sell.", "book": book}
    strike = float(legs[0].get("strike") or 0)
    for leg in legs:
        if name.endswith("CREDIT_SPREAD") and str(leg.get("action") or "") == "sell":
            strike = float(leg.get("strike") or strike)
        if name == "CALL_BUTTERFLY" and int(leg.get("qty") or 1) == 2:
            strike = float(leg.get("strike") or strike)
    key = _structure_key(symbol, expiration, name, strike)
    held = next((row for row in book.get("structures") or [] if row.get("key") == key), None)
    opening = (name == "CALL_BUTTERFLY" and side == "buy" and held is None) or (
        name.endswith("CREDIT_SPREAD") and side == "sell" and held is None
    )
    closing = held is not None and (
        (name == "CALL_BUTTERFLY" and side == "sell")
        or (name.endswith("CREDIT_SPREAD") and side == "buy")
    )
    if name == "CALL_BUTTERFLY" and side == "sell":
        return {"ok": False, "detail": "Butterflies are buy only. Selling a butterfly is off.", "book": book}
    if not opening and not closing:
        if held is None:
            return {"ok": False, "detail": "No open paper " + name.replace("_", " ").lower() + " to close.", "book": book}
        return {"ok": False, "detail": "That paper structure is already open.", "book": book}
    priced = []
    for leg in legs:
        quote = _leg_quote(quotes, symbol, {**leg, "expiration": expiration})
        action = str(leg.get("action") or "")
        # Closing reverses each leg.
        trade_action = action if opening else ("buy" if action == "sell" else "sell")
        price = quote_side(quote, trade_action) if quote else None
        if price is None:
            which = "ask" if trade_action == "buy" else "bid"
            return {"ok": False, "detail": f"Schwab {which} is unread on a leg. No structure fill was invented.", "book": book}
        priced.append({**leg, "expiration": expiration, "trade_action": trade_action, "price": price, "qty": int(leg.get("qty") or 1)})
    if not session_open:
        already = existing_working(book, key, side, name)
        if already is not None:
            return {
                "ok": True,
                "filled": False,
                "detail": f"Paper option order {already.get('id')} is already working for {key}. A second copy was not added.",
                "book": book,
            }
        order_id = int(book.get("next_id") or 1)
        book["next_id"] = order_id + 1
        working = list(book.get("working") or [])
        working.append(
            {
                "id": order_id,
                "key": key,
                "symbol": symbol,
                "expiration": expiration,
                "strike": strike,
                "right": name,
                "side": side,
                "kind": "market",
                "contracts": contracts,
                "source": source,
                "tif": "DAY",
                "asset": "option",
                "structure": name,
                "legs": legs,
            }
        )
        book["working"] = working
        return {
            "ok": True,
            "filled": False,
            "detail": f"Paper option order {order_id} is working · options hours closed. Journal lists it under Working orders.",
            "book": book,
        }
    cash_flow = 0.0
    for leg in priced:
        signed = -1.0 if leg["trade_action"] == "buy" else 1.0
        cash_flow += signed * float(leg["price"]) * int(leg["qty"])
    cash_flow = round(cash_flow * MULTIPLIER * contracts, 4)
    cash = float(book.get("cash") or 0)
    if cash_flow < 0 and cash + cash_flow < -1e-9:
        return {"ok": False, "detail": "Paper option cash cannot cover this structure. Nothing was filled.", "book": book}
    book["cash"] = round(cash + cash_flow, 4)
    structures = [row for row in book.get("structures") or [] if row.get("key") != key]
    pnl = 0.0
    if opening:
        structures.append(
            {
                "key": key,
                "symbol": symbol,
                "expiration": expiration,
                "strike": strike,
                "structure": name,
                "contracts": contracts,
                "legs": legs,
                "entry_cash": cash_flow,
                "opened": stamp,
                "source": source,
            }
        )
    else:
        pnl = round(float(held.get("entry_cash") or 0) + cash_flow, 4)
        closed = list(book.get("closed") or [])
        closed.append(
            {
                "key": key,
                "symbol": symbol,
                "entry": held.get("entry_cash"),
                "exit": cash_flow,
                "contracts": contracts,
                "pnl": pnl,
                "opened": held.get("opened"),
                "closed": stamp,
                "why": source,
            }
        )
        book["closed"] = closed[-300:]
    book["structures"] = structures
    fill = {
        "at": stamp,
        "symbol": symbol,
        "label": key,
        "side": side,
        "qty": contracts,
        "price": round(abs(cash_flow) / (MULTIPLIER * contracts), 4),
        "pnl": pnl if not opening else 0.0,
        "reason": f"option {source}",
        "asset": "option",
        "expiration": expiration,
        "strike": strike,
        "right": name,
    }
    _record_fill(book, fill)
    return {
        "ok": True,
        "filled": True,
        "detail": f"Paper {name.replace('_', ' ').lower()} {side} filled · {key} · {contracts}",
        "fill": fill,
        "book": book,
    }


def mark_structures(book: dict[str, Any], quotes: dict[str, dict[str, Any]]) -> None:
    for row in book.get("structures") or []:
        symbol = str(row.get("symbol") or "")
        expiration = str(row.get("expiration") or "")
        close_cash = 0.0
        ready = True
        for leg in row.get("legs") or []:
            quote = _leg_quote(quotes, symbol, {**leg, "expiration": expiration})
            action = str(leg.get("action") or "")
            trade_action = "buy" if action == "sell" else "sell"
            price = quote_side(quote, trade_action) if quote else None
            if price is None:
                ready = False
                break
            signed = -1.0 if trade_action == "buy" else 1.0
            close_cash += signed * price * int(leg.get("qty") or 1)
        if not ready:
            row["last"] = None
            row["pnl"] = None
            continue
        close_cash = round(close_cash * MULTIPLIER * int(row.get("contracts") or 0), 4)
        row["last"] = close_cash
        row["pnl"] = round(float(row.get("entry_cash") or 0) + close_cash, 4)


def book_equity(book: dict[str, Any]) -> float:
    cash = float(book.get("cash") or 0)
    marked = 0.0
    for row in book.get("positions") or []:
        last = _num(row.get("last"))
        entry = _num(row.get("entry")) or 0.0
        price = last if last is not None else entry
        marked += price * MULTIPLIER * int(row.get("contracts") or 0)
    for row in book.get("structures") or []:
        last = _num(row.get("last"))
        if last is None:
            marked += 0.0
        else:
            marked += last
    return round(cash + marked, 4)
