"""Follow live orders to a terminal state and mirror Schwab positions every 60 seconds."""

from __future__ import annotations

import threading
import time

from paper_trader import execution_guard as guard

INTERVAL_SEC = 60


def record_submitted(ledger: guard.Ledger, order: dict, result: dict, key: str = "") -> dict:
    row = {**{k: order.get(k) for k in ("symbol", "side", "kind", "qty", "limit", "stop", "asset", "tif")},
           "order_id": result.get("order_id") or "", "status": "SUBMITTED" if result.get("order_id") else "UNKNOWN",
           "key": key, "at": int(time.time())}
    ledger.update(lambda d: d["live_working"].append(row))
    ledger.mark(key, row["status"])
    return row


def apply_status(ledger: guard.Ledger, order_id: str, state: dict) -> None:
    def change(d):
        row = next((r for r in d["live_working"] if r.get("order_id") == order_id), None)
        if row is None:
            return
        row["status"] = state["status"]
        key = row.get("key")
        if not state["terminal"]:
            if key:
                d["keys"][key] = "WORKING"
            return
        d["live_working"].remove(row)
        filled = state.get("filled_qty") and state.get("fill_price")
        if filled:
            d["live_fills"].append({**row, "qty": state["filled_qty"], "price": state["fill_price"],
                                    "status": "FILLED", "at": int(time.time())})
            d["live_fills"] = d["live_fills"][-500:]
        elif state["status"] == "FILLED":
            # Broker says filled but sent no price: keep it visible, never invent one.
            d["live_working"].append({**row, "status": "FILLED_PRICE_UNREAD"})
            return
        if state["status"] in {"REJECTED", "CANCELED", "EXPIRED"} and not filled:
            d["rejections"].append({"at": int(time.time()), "day": guard.denver_day(), "symbol": row.get("symbol"),
                                    "side": row.get("side"), "mode": "LIVE", "status": state["status"],
                                    "source": "schwab", "count": 1,
                                    "reason": state.get("detail") or f"Schwab order {state['status'].lower()}."})
        if key:
            d["keys"][key] = "FILLED" if filled else state["status"]
    ledger.update(change)


def poll_order(ledger, broker, order_id: str, tries: int = 30, wait: float = 2.0, sleep=time.sleep) -> dict:
    state: dict = {}
    for attempt in range(tries):
        try:
            state = broker.order(order_id)
        except Exception:
            state = {}
        else:
            apply_status(ledger, order_id, state)
            if state["terminal"]:
                return state
        if attempt + 1 < tries:
            sleep(wait)
    return state


def follow(ledger, broker, order_id: str) -> None:
    if order_id:
        threading.Thread(target=poll_order, args=(ledger, broker, order_id), daemon=True, name="live-order").start()


def reconcile(ledger, broker, on_error=None) -> dict:
    try:
        for row in ledger.load()["live_working"]:
            if row.get("order_id"):
                apply_status(ledger, row["order_id"], broker.order(row["order_id"]))
        snap = broker.positions()
    except Exception as exc:
        ledger.update(lambda d: d.__setitem__("live_error", str(exc)[:200]))
        if ledger.broker_error() and on_error:
            on_error("3 broker errors in a row")
        return {"ok": False, "detail": str(exc)}
    ledger.broker_ok()

    def change(d):
        d["live_account"] = snap
        d["live_error"] = ""
    ledger.update(change)
    equity = guard._pos(snap.get("equity"))
    if equity:
        pnl = ledger.live_day_pnl(equity)
        cap = guard.number("MAX_DAILY_LOSS_USD")
        if cap and pnl <= -cap and on_error:
            on_error(f"Live account is down ${-pnl:,.2f} today")
    return {"ok": True, **snap}


def expiring(positions: list, now=None) -> list[dict]:
    out = []
    for row in positions:
        occ = guard.parse_occ(row.get("symbol"))
        if occ and float(row.get("qty") or 0) >= 1 and guard.expiry_close_due(occ["root"], occ["expiration"], now):
            out.append({**row, **occ})
    return out


def execute_live(ledger, broker, order: dict, *, confirmed: bool, strategy: str = "", on_error=None,
                 now=None, background: bool = True) -> dict:
    """Guarded live path: checks, claim key, submit, then follow the order."""
    symbol, side = str(order["symbol"]), str(order["side"])
    opening = bool(order.get("opening", side == "buy"))
    try:
        guard.require_live_mode()
        if not broker.armed():
            raise ValueError("Live Trading is not armed. Nothing was sent.")
        if confirmed is not True:
            raise ValueError("Confirm first. A live order needs the second warning.")
        try:
            quote = broker.quote(symbol)
            snap = broker.positions()
        except Exception as exc:
            if ledger.broker_error() and on_error:
                on_error("3 broker errors in a row")
            raise ValueError(f"Schwab did not answer: {exc}") from exc
        account = {"open_positions": len(snap["positions"])}
        reason = guard.check_order(order, quote, account, now=now)
        if reason:
            raise ValueError(reason)
        if opening and guard._pos(snap.get("equity")):
            cap = guard.number("MAX_DAILY_LOSS_USD")
            if cap and ledger.live_day_pnl(float(snap["equity"])) <= -cap:
                if on_error:
                    on_error("Live daily loss limit reached")
                raise ValueError("Live daily loss limit reached. Nothing was sent.")
        if any(r.get("symbol") == symbol and r.get("side") == side for r in ledger.load()["live_working"]):
            raise ValueError(f"A live {side} order for {symbol} is still working. Nothing was sent.")
        key = guard.idem_key("LIVE", symbol, side, strategy) if strategy else ""
        if key:
            prior = ledger.claim(key)
            if prior:
                raise ValueError(f"Duplicate live signal blocked (already {prior} today).")
    except ValueError as exc:
        ledger.refuse(symbol, side, str(exc), strategy or "ticket", "LIVE")
        raise
    try:
        result = broker.submit(order, confirmed=True)
    except Exception as exc:
        from paper_trader.schwab_adapter import BrokerError, BrokerUnknown

        if isinstance(exc, BrokerUnknown):
            record_submitted(ledger, order, {}, key)
        else:
            ledger.mark(key, "REJECTED")
        ledger.refuse(symbol, side, str(exc), strategy or "ticket", "LIVE")
        if isinstance(exc, BrokerError) and ledger.broker_error() and on_error:
            on_error("3 broker errors in a row")
        raise ValueError(str(exc)) from exc
    ledger.broker_ok()
    row = record_submitted(ledger, order, result, key)
    if background:
        follow(ledger, broker, row["order_id"])
    return row
