"""Execution rules mixed into the desk: sizing, resting orders, guards, AI buys."""

from __future__ import annotations

import time
from contextlib import contextmanager
from datetime import datetime, timezone

from paper_trader import bot_guards, brackets, market_calendar, quotes, reconciler, risk_manager, session_guard
from paper_trader import execution_guard as guard
from paper_trader.journal import AI_FIELDS, journal_from_dict, journal_to_dict, save_journal, view_journal
from paper_trader.learn import desk_day

# Yahoo publishes CME futures about 10 minutes late.
FUTURES_STALE_SEC = 15 * 60
AUTO_SOURCES = {"auto", "latchdesk", "ai"}


def ai_hook(name: str, *args, default=None):
    try:
        from paper_trader import ext_ai

        return getattr(ext_ai, name)(*args)
    except Exception:
        return default


def _srv():
    from paper_trader import server

    return server


class ExecMixin:
    # Tests on sample bars keep the legacy fractional sizing unless this is set.
    strict_exec = False

    def _strict(self) -> bool:
        return self.strict_exec or not session_guard.sample_clock_skipped()

    @property
    def ledger(self) -> guard.Ledger:
        return guard.Ledger(self.state_path.parent)

    # ---- guards
    @property
    def guard_dir(self):
        return self.state_path.parent

    def master_kill_on(self) -> bool:
        return bot_guards.master_kill_on(self.guard_dir)

    def set_master_kill(self, on: bool) -> int:
        """Halt or resume new buys. Turning it on cancels waiting entries and leaves open positions alone."""
        from paper_trader import options_book

        bot_guards.set_master_kill(self.guard_dir, on)
        if not on:
            return 0
        ai_hook("on_halt", self)
        try:
            from paper_trader.schwab_auth import set_live_trading

            set_live_trading(False, confirmed=True)
        except Exception:
            pass
        canceled = 0
        with self.lock:
            keep = [t for t in self.journal.working if t.get("side") != "buy"]
            canceled += len(self.journal.working) - len(keep)
            if canceled:
                self.journal.working = keep
                save_journal(self.state_path, self.journal)
            rows = self._read_shelf()
            shelved = 0
            for row in rows.values():
                book = row.get("journal") if isinstance(row, dict) else None
                if isinstance(book, dict) and book.get("working"):
                    keep = [t for t in book["working"] if t.get("side") != "buy"]
                    shelved += len(book["working"]) - len(keep)
                    book["working"] = keep
            if shelved:
                self._write_shelf(rows)
            canceled += shelved
        book = self._load_options()
        waiting = list(book.get("working") or [])
        keep = [row for row in waiting if not bot_guards.opens_position(row)]
        if len(keep) != len(waiting):
            canceled += len(waiting) - len(keep)
            book["working"] = keep
            options_book.save_book(self.options_path, book)
        return canceled

    def option_block(self, source: str = "") -> str:
        """Why a new option entry must wait, or an empty string."""
        if self.master_kill_on():
            return bot_guards.MASTER_NOTE
        if risk_manager.kill_state(self.kill_path, desk_day()).get("armed"):
            return bot_guards.DAILY_NOTE
        if self.breaker().get("tripped"):
            return bot_guards.BREAKER_NOTE
        if bot_guards.is_auto_entry(source) and self._strict() and not bot_guards.is_us_options_market_open():
            return bot_guards.CLOSED_NOTE
        return ""

    def _gate_option(self, symbol: str, source: str, side: str = "buy", **contract) -> None:
        reason = self.option_block(source)
        if reason:
            self._record_option_fire(source=source, symbol=symbol, status="refused", detail=reason,
                                     side=side or "buy", **contract)
            raise ValueError(reason)

    def kill_reason(self) -> str:
        if self.master_kill_on():
            return bot_guards.MASTER_NOTE
        if self.breaker()["tripped"]:
            return _srv().BREAKER_NOTE
        if risk_manager.kill_state(self.kill_path, desk_day()).get("armed"):
            return "Kill switch is on. New paper buys stay stopped."
        return ""

    def is_kill_switch_active(self) -> bool:
        return bool(self.kill_reason())

    def _refuse(self, side: str, reason: str, source: str = "ticket", symbol: str = "") -> None:
        self.ledger.refuse(symbol or self.journal.symbol, side, str(reason), source or "ticket")

    def _quote_block(self, refresh: bool) -> str:
        symbol = self.journal.symbol
        reason = quotes.buy_quote_block(symbol, refresh=refresh)
        if reason and session_guard.future_symbol(symbol):
            try:
                stamp = quotes.quote_as_of(symbol, refresh=False)
            except ValueError:
                return reason
            if stamp and time.time() - stamp <= FUTURES_STALE_SEC:
                return ""
        return reason

    def _risk_trades(self, view: dict) -> list:
        trades = list(view.get("trades") or [])
        return guard.recent_trades(trades, desk_day()) if self._strict() else trades

    def _auto_preflight(self, source: str) -> str:
        """Checks for an automated buy before any order is built. Returns the idempotency key."""
        symbol = self.journal.symbol
        if self.is_kill_switch_active():
            raise ValueError(self.kill_reason() or "Kill switch is on.")
        if not session_guard.sample_clock_skipped():
            market = market_calendar.market_for(symbol)
            if not (self._after_hours_active() or self._night_futures_active()):
                session = market_calendar.check_session(
                    market, None, guard.number("OPEN_BUFFER_MIN"), guard.number("CLOSE_BUFFER_MIN"))
                if not session["open"]:
                    raise ValueError(f"Auto buy waits: {session['detail']}.")
        key = guard.idem_key("PAPER", symbol, "buy", source, desk_day())
        prior = self.ledger.seen(key)
        if prior:
            raise ValueError(f"Duplicate {source} buy for {symbol} blocked (already {prior} today).")
        return key

    # ---- sizing
    def whole_units_on(self, symbol: str = "") -> bool:
        symbol = symbol or self.journal.symbol
        return self._strict() and not quotes.crypto_symbol(symbol) and self.ledger.whole_units_on()

    def _size(self, bars: list, price: float, size_mult: float = 1.0, stop_mult: float | None = None) -> float:
        from paper_trader.backtest import _atr14
        from paper_trader.sizing import shares_for_buy

        cash = float(view_journal(self.journal)["cash"])
        fee = self.journal.params.fee_bps / 10_000.0
        qty = shares_for_buy(cash, price, fee_rate=fee, atr=_atr14(bars, len(bars) - 1), stop_atr_mult=stop_mult)
        qty *= max(0.0, min(1.0, float(size_mult)))
        if self.whole_units_on():
            whole = guard.whole_units(qty)
            if whole < 1:
                raise ValueError(
                    f"One whole unit of {self.journal.symbol} at {price:,.2f} is above the 1% risk / 18% size cap "
                    f"(allowed {qty:.2f}). Raise the paper cash in Strategy settings or allow fractional paper units."
                )
            return float(whole)
        if not qty > 0:
            raise ValueError("Paper size is zero after the risk cap. Nothing was bought.")
        return qty

    def _book_fill(self, bars, side, last, price, before, reason, size_mult=1.0, stop_mult=None, target_mult=None):
        """Record one paper fill with a fixed size and keep its bracket in step."""
        if not price > 0:
            raise ValueError("No real price. Nothing was filled.")
        day = bars[-1].date
        if side == "buy":
            qty = self._size(bars, price, size_mult, stop_mult)
            self.journal.close_orders.append((day, side, price, qty))
            if view_journal(self.journal)["shares"] <= 0:
                self.journal.close_orders.pop()
                raise ValueError("The paper buy could not be recorded. Nothing was bought.")
        else:
            self.journal.close_orders.append((day, side, price))
        self._log_fill(side, last, price, before, reason)
        if side == "buy":
            plan = brackets.plan(price, risk_manager.atr14(bars), stop_mult or 1.5)
            atr = risk_manager.atr14(bars)
            if target_mult and atr > 0:
                plan["tp2"] = round(price + atr * target_mult, 4)
            brackets.save(self.journal.symbol, plan, self.bracket_path)
            fill = self.journal.fills[-1] if self.journal.fills else None
            if atr > 0 and fill and fill.get("side") == "buy":
                fill["risk"] = round(float(fill["qty"]) * plan["trail"], 4)
        else:
            brackets.clear(self.journal.symbol, self.bracket_path)
            self._drop_protective()

    def _drop_protective(self) -> None:
        self.journal.working = [t for t in self.journal.working if t.get("source") != "protective"]

    def _ai_stamp(self) -> dict:
        stamp = ai_hook("fill_stamp", self, self.journal.symbol, default=None) or {}
        out = {name: stamp.get(name) for name in AI_FIELDS}
        out["hmm_regime"] = out["hmm_regime"] or "UNREAD"
        return out

    # ---- resting orders
    def _fill_window(self) -> tuple[bool, float | None, str]:
        """Can a resting order fill now? Returns (open, override price, why not)."""
        if session_guard.sample_clock_skipped():
            return True, None, ""
        symbol = self.journal.symbol
        market = market_calendar.market_for(symbol)
        if self._after_hours_active():
            row = quotes.after_hours_quote(symbol, refresh=False)
            if row.get("ok"):
                return True, float(row["price"]), ""
            return False, None, "Waiting for a fresh after-hours print"
        if market == "US_FUTURE":
            if session_guard.paper_order_block(symbol, "market", after_hours=self.after_hours):
                return False, None, "Waits for the futures session (turn AFTER HOURS on for night fills)"
            return True, None, ""
        session = market_calendar.check_session(market)
        if session["open"]:
            return True, None, ""
        return False, None, f"Queued · {session['label']} closed ({session['reason']})"

    def _order_day(self) -> str:
        if session_guard.sample_clock_skipped():
            return desk_day()
        return max(desk_day(), market_calendar.next_session_day(self.journal.symbol))

    def _work_locked(self, bars: list) -> bool:
        """Check working orders against the latest real trade. Paper fills only."""
        if not self.journal.working or not bars:
            return False
        srv = _srv()
        day = desk_day()
        is_open, override, closed_note = self._fill_window()
        last = override if override else float(bars[-1].close)
        held = view_journal(self.journal)["shares"] > 0
        stopped = self.kill_reason()
        changed = False
        keep: list[dict] = []

        def wait(ticket, note):
            nonlocal changed
            if ticket.get("wait", "") != note:
                ticket["wait"] = note
                changed = True
            keep.append(ticket)

        for ticket in list(self.journal.working):
            side = str(ticket["side"])
            if ticket.get("tif") == "DAY" and ticket.get("day") and ticket["day"] < day:
                self.ledger.refuse(self.journal.symbol, side, f"DAY order {ticket.get('id')} expired.", "working")
                changed = True
                continue
            if side == "buy" and stopped:
                self._refuse(side, f"Working buy {ticket.get('id')} canceled. {stopped}", "working")
                changed = True
                continue
            if side == "sell" and not held and ticket.get("source") == "protective":
                changed = True
                continue
            if (side == "buy" and held) or (side == "sell" and not held):
                wait(ticket, "Waits until flat" if side == "buy" else "Waits for an open position")
                continue
            if not is_open:
                wait(ticket, closed_note)
                continue
            fills, price, triggered = srv.ticket_decision(ticket, last, srv.fill_price(last, side))
            if triggered and not ticket.get("triggered"):
                ticket["triggered"] = True
                changed = True
            if not fills:
                wait(ticket, "Waiting for price")
                continue
            try:
                if side == "buy":
                    self._refuse_buy(bars, resting=True, quiet=True)
                    if self._night_futures_active():
                        from paper_trader import night_futures

                        blocked = night_futures.buy_block(self.journal.symbol, bars, last)
                        if blocked:
                            raise ValueError(blocked)
                elif override is None and self._quote_block(False) and not quotes.crypto_symbol(self.journal.symbol):
                    raise ValueError("Waiting for a fresh quote")
                if ticket.get("kind") == "stop":
                    price = self._fill_for(side, last)
                before = view_journal(self.journal)["shares"]
                label = f"{str(ticket.get('kind')).replace('_', ' ')} order {ticket.get('id')}"
                self._book_fill(bars, side, last, price, before, "working order" if not self._strict() else label)
            except ValueError as exc:
                wait(ticket, str(exc)[:160])
                continue
            held = side == "buy"
            changed = True
            note = srv.fill_note(side, last, price, self.journal.params.fee_bps)
            note.update({"order_id": ticket.get("id", ""), "kind": ticket.get("kind", ""), "symbol": self.journal.symbol})
            self.ticket_fills = (self.ticket_fills + [note])[-12:]
            srv.alert_dispatcher.enqueue("fill", {
                "title": "Paper working order filled", "tone": side, "symbol": self.journal.symbol, "price": price,
                "text": f"{side} {self.journal.symbol} at {price:.4f}. Paper only."})
        if not held:
            keep = [t for t in keep if t.get("source") != "protective"]
        self.journal.working = keep
        if changed:
            save_journal(self.state_path, self.journal)
        return changed

    @contextmanager
    def _on_market(self, symbol: str, create: bool = False):
        """Run desk logic against another market's paper account. Caller holds the lock."""
        if symbol == self.journal.symbol:
            yield
            return
        rows = self._read_shelf()
        row = rows.get(symbol)
        if isinstance(row, dict) and isinstance(row.get("journal"), dict):
            other = journal_from_dict(row["journal"])
        elif create:
            other = _srv().Journal(symbol, self.journal.params, self.journal.params.slow + 1)
        else:
            raise ValueError(f"No paper account for {symbol}.")
        current = self.journal
        self.journal = other
        self._borrowed = True
        try:
            yield
            view = view_journal(other)
            rows = self._read_shelf()
            rows[symbol] = {"at": int(time.time()), "journal": journal_to_dict(other), "summary": {
                "symbol": symbol, "shares": float(view.get("shares") or 0), "entry": view.get("entry_price"),
                "opened": view.get("entry_date"), "last": view.get("last_close"), "equity": view.get("equity"),
                "cash": view.get("cash"), "start": view.get("start_cash") or other.params.cash}}
            self._write_shelf(rows)
        finally:
            self.journal = current
            self._borrowed = False
            save_journal(self.state_path, current)

    def work_all(self) -> None:
        """Background pass over working orders and brackets in every market."""
        with self.lock:
            targets = [self.journal.symbol]
            held_brackets = brackets.load(self.bracket_path)
            for symbol, row in self._read_shelf().items():
                if isinstance(row, dict) and symbol != self.journal.symbol:
                    working = (row.get("journal") or {}).get("working")
                    if working or (symbol.upper() in held_brackets and (row.get("summary") or {}).get("shares")):
                        targets.append(symbol)
        for symbol in targets:
            try:
                bars = quotes.load_bars(symbol)
                with self.lock:
                    with self._on_market(symbol):
                        self._work_locked(bars)
                        self._enforce_bracket(bars)
            except Exception:
                continue

    # ---- AI buys
    def ai_buy(self, symbol: str, size_mult: float, stop_mult: float, target_mult: float, reason: str = "ai") -> dict:
        """Paper-only buy for the AI desk. The caller has already confirmed and checked consensus."""
        srv = _srv()
        symbol = str(symbol or "").upper()
        try:
            size_mult, stop_mult, target_mult = float(size_mult), float(stop_mult), float(target_mult)
            if not (0 < size_mult <= 1.0 and 1.0 <= stop_mult <= 2.5 and 2.0 <= target_mult <= 4.0):
                raise ValueError("AI size, stop, or target is outside the allowed range.")
            with self.lock:
                stop = self.kill_reason()
                if stop:
                    raise ValueError(stop)
                bars = quotes.load_bars(symbol, refresh=True)
                with self._on_market(symbol, create=True):
                    key = self._auto_preflight("ai")
                    self._session_block("market")
                    view = view_journal(self.journal)
                    if view["shares"] > 0:
                        raise ValueError(f"A paper long in {symbol} is already open.")
                    self._refuse_buy(bars)
                    self._ai_firewall(view, bars, size_mult, stop_mult)
                    last = self._paper_last(bars)
                    if self._night_futures_active():
                        from paper_trader import night_futures

                        blocked = night_futures.buy_block(symbol, bars, last)
                        if blocked:
                            raise ValueError(blocked)
                    price = self._fill_for("buy", last)
                    prior = self.ledger.claim(key)
                    if prior:
                        raise ValueError(f"Duplicate AI buy for {symbol} blocked (already {prior} today).")
                    try:
                        self._book_fill(bars, "buy", last, price, 0.0, str(reason or "ai")[:40],
                                        size_mult, stop_mult, target_mult)
                    except Exception:
                        self.ledger.mark(key, "REJECTED")
                        raise
                    self.ledger.mark(key, "FILLED")
                    save_journal(self.state_path, self.journal)
                    fill = dict(self.journal.fills[-1])
                payload = self._guard(view_journal(self.journal))
        except (TypeError, ValueError) as exc:
            self._refuse("buy", str(exc), "ai", symbol=symbol)
            raise ValueError(str(exc)) from exc
        srv.alert_dispatcher.enqueue("fill", {"title": "AI paper fill", "tone": "buy", "symbol": symbol,
                                              "price": price, "text": f"AI buy {symbol} at {price:.4f}. Paper only."})
        payload.update({"ok": True, "ai_fill": fill, "last_action": "buy",
                        "fill": srv.fill_note("buy", last, price, self.journal.params.fee_bps)})
        return payload

    def _ai_firewall(self, view: dict, bars: list, size_mult: float, stop_mult: float) -> None:
        """Portfolio-wide limits for AI buys: open count, exposure, and spread."""
        book = self.account_book(view)
        positions = book["positions"]
        if getattr(self, "_borrowed", False):
            positions = [p for p in positions if p.get("symbol") != self.journal.symbol]
        equity = float(view.get("equity") or 0)
        price = float(bars[-1].close)
        notional = self._size(bars, price, size_mult, stop_mult) * price
        used = sum(float(p.get("shares") or 0) * float(p.get("last") or p.get("entry") or 0)
                   for p in positions if p.get("asset") != "option")
        quote = self._schwab_book() or {}
        check = risk_manager.check_entry({
            "equity": equity, "price": price, "bars": bars, "open_positions": len(positions),
            "portfolio_exposure_pct": (used + notional) / equity if equity > 0 else 1.0,
            "symbol_allocation_pct": notional / equity if equity > 0 else 1.0,
            "bid": quote.get("bid"), "ask": quote.get("ask"), "day": desk_day(), "kill_path": self.kill_path,
        })
        if not check["ok"]:
            raise ValueError(check["reasons"][0])

    # ---- live
    def _live_trip(self, reason: str) -> None:
        """Stop live trading without touching the paper book."""
        from paper_trader.schwab_auth import set_live_trading

        set_live_trading(False, confirmed=True)
        risk_manager.set_kill(True, reason, path=self.kill_path, day=desk_day())
        ai_hook("on_halt", self)
        _srv().alert_dispatcher.enqueue("risk", {"title": "Live kill switch", "text": reason, "tone": "risk"})

    def _send_live(self, order: dict, confirmed: bool, strategy: str = "") -> dict:
        from paper_trader.schwab_adapter import SchwabLiveBrokerAdapter

        if order.get("side") == "buy" and self.master_kill_on():
            raise ValueError(bot_guards.MASTER_NOTE)
        row = reconciler.execute_live(self.ledger, SchwabLiveBrokerAdapter(), order, confirmed=confirmed,
                                      strategy=strategy, on_error=self._live_trip)
        return {"ok": True, "live": True, "paper": False, "symbol": row["symbol"], "side": row["side"],
                "quantity": row["qty"], "kind": row["kind"], "order_id": row["order_id"], "status": row["status"],
                "note": "Live Schwab order submitted. The fill shows in Journal once Schwab confirms it."}

    def live_option(self, raw: dict) -> dict:
        if guard.setting("LIVE_OPTIONS") != "1":
            raise ValueError("Live options are off. Set LIVE_OPTIONS=1 in .env to allow them.")
        side = str(raw.get("side") or "").lower()
        root = str(raw.get("symbol") or "").upper()
        expiration = str(raw.get("expiration") or "")[:10]
        occ = guard.occ_symbol(root, expiration, raw.get("right"), float(raw.get("strike") or 0))
        if side == "buy" and self.kill_reason():
            raise ValueError(self.kill_reason())
        qty = guard.whole_units(raw.get("qty"))
        if side == "sell":
            from paper_trader.schwab_orders import position_quantity

            if qty > position_quantity(occ):
                raise ValueError("Schwab does not show that many contracts to sell.")
        order = {"symbol": occ, "underlying": root, "asset": "option", "side": side, "qty": qty,
                 "kind": str(raw.get("kind") or "limit"), "limit": float(raw.get("limit") or 0),
                 "expiration": expiration, "opening": side == "buy"}
        return self._send_live(order, raw.get("confirmed") is True)

    def close_expiring(self, now: datetime | None = None) -> list[str]:
        """Close paper options 30 minutes before the close on expiry day, at the real bid."""
        from paper_trader import options_book

        done = []
        book = self._load_options()
        for pos in list(book.get("positions") or []):
            symbol, exp = str(pos.get("symbol") or ""), str(pos.get("expiration") or "")
            if not guard.expiry_close_due(symbol, exp, now):
                continue
            contract = self._option_contract(symbol, exp, float(pos.get("strike") or 0), str(pos.get("right") or ""))
            result = options_book.place_order(
                book, symbol=symbol, expiration=exp, strike=float(pos.get("strike") or 0),
                right=str(pos.get("right") or ""), side="sell", contracts=int(pos.get("contracts") or 0),
                kind="market", limit=None, source="expiry close", contract=contract, session_open=True)
            if result.get("filled"):
                book = result["book"]
                self._save_options(book)
                done.append(str(pos.get("key")))
            else:
                self._refuse("sell", f"Expiry close failed: {result.get('detail')}", "expiry", symbol)
        for pos in list(book.get("structures") or []):
            symbol, exp, name = str(pos.get("symbol") or ""), str(pos.get("expiration") or ""), str(pos.get("structure") or "")
            if not guard.expiry_close_due(symbol, exp, now):
                continue
            if not name.endswith("CREDIT_SPREAD"):
                self._refuse("sell", f"{name} expires today. Review it before the close.", "expiry", symbol)
                continue
            legs = {}
            for leg in pos.get("legs") or []:
                c = self._option_contract(symbol, exp, float(leg.get("strike") or 0), str(leg.get("right") or ""))
                if c:
                    legs[options_book.contract_key(symbol, exp, float(leg["strike"]), str(leg["right"]))] = c
            result = options_book.place_structure(
                book, structure=name, symbol=symbol, expiration=exp, legs=list(pos.get("legs") or []), side="buy",
                contracts=int(pos.get("contracts") or 0), source="expiry close", quotes=legs, session_open=True)
            if result.get("filled"):
                book = result["book"]
                self._save_options(book)
                done.append(str(pos.get("key")))
        return done

    def close_expiring_live(self, broker, positions: list, now: datetime | None = None) -> None:
        if guard.setting("LIVE_OPTIONS") != "1" or not broker.armed():
            return
        for row in reconciler.expiring(positions, now):
            try:
                bid = guard._pos(broker.quote(row["symbol"]).get("bid"))
                order = {"symbol": row["symbol"], "underlying": row["root"], "asset": "option", "side": "sell",
                         "qty": guard.whole_units(row["qty"]), "kind": "limit", "limit": bid,
                         "expiration": row["expiration"], "opening": False}
                reconciler.execute_live(self.ledger, broker, order, confirmed=True, strategy="expiry",
                                        on_error=self._live_trip, now=now)
            except Exception as exc:
                self.ledger.refuse(row["symbol"], "sell", f"Live expiry close failed: {exc}", "expiry", "LIVE")

    def _check_daily_loss(self) -> None:
        """Trip the kill switch when realized paper losses today reach MAX_DAILY_LOSS_USD."""
        if not self._strict() or self.breaker()["tripped"]:
            return
        cap = guard.number("MAX_DAILY_LOSS_USD")
        if not cap:
            return
        today = desk_day()
        rows = list(self.journal.fills)
        for symbol, row in self._read_shelf().items():
            if symbol != self.journal.symbol and isinstance(row, dict):
                rows += (row.get("journal") or {}).get("fills") or []
        try:
            rows += self._option_journal_rows()["fills"]
        except ValueError:
            pass
        pnl = sum(float(r.get("pnl") or 0) for r in rows if isinstance(r, dict) and r.get("at")
                  and guard.denver_day(datetime.fromtimestamp(int(r["at"]), timezone.utc)) == today)
        if pnl <= -cap:
            self._halt_locked(f"Realized paper loss today ${-pnl:,.2f} reached MAX_DAILY_LOSS_USD")
