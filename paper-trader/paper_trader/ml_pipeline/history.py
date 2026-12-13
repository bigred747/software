"""Persistent record of real daily bars the desk has seen, and of the fills it has made.

Training reads only from here. The quote layer writes to it each time it loads genuine daily bars,
so nothing in this file is ever generated.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import tempfile
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

from paper_trader.model import Bar

log = logging.getLogger("paper_trader.ml.history")
_WRITE_LOCK = threading.Lock()
_SAFE = re.compile(r"[^A-Za-z0-9._-]+")
_MAX_FILE_BYTES = 8_000_000


def _file_name(symbol: str) -> str:
    return _SAFE.sub("_", symbol.strip().upper()) + ".json"


def _valid(bar: Bar) -> bool:
    values = (bar.open, bar.high, bar.low, bar.close, bar.volume)
    if not all(math.isfinite(value) for value in values):
        return False
    return bar.low > 0 and bar.high >= bar.low and bar.high >= max(bar.open, bar.close) and bar.low <= min(bar.open, bar.close) and bar.volume >= 0


class QuoteHistory:
    """One JSON file per symbol: a list of ``[date, open, high, low, close, volume]`` rows."""

    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)

    def path(self, symbol: str) -> Path:
        return self.folder / _file_name(symbol)

    def load(self, symbol: str) -> list[Bar]:
        path = self.path(symbol)
        try:
            if path.stat().st_size > _MAX_FILE_BYTES:
                log.warning("quote history too large, ignored", extra={"symbol": symbol})
                return []
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        out: list[Bar] = []
        for row in raw.get("bars") or []:
            try:
                bar = Bar(str(row[0]), float(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[5]))
            except (IndexError, TypeError, ValueError):
                continue
            if _valid(bar):
                out.append(bar)
        out.sort(key=lambda bar: bar.date)
        return out

    def symbols(self) -> list[str]:
        try:
            names = sorted(path.stem for path in self.folder.glob("*.json"))
        except OSError:
            return []
        return names

    def record(self, symbol: str, bars: Iterable[Bar]) -> int:
        """Merge closed daily bars into the file. A newer print of the same date replaces the older one.

        Returns the number of bars stored for the symbol. Never raises on disk trouble: a missed write
        only means the bar is picked up on the next load.
        """
        fresh = {bar.date: bar for bar in bars if _valid(bar)}
        if not fresh:
            return 0
        try:
            with _WRITE_LOCK:
                merged = {bar.date: bar for bar in self.load(symbol)}
                merged.update(fresh)
                ordered = [merged[date] for date in sorted(merged)]
                self.folder.mkdir(exist_ok=True)
                payload: dict[str, Any] = {
                    "symbol": symbol.strip().upper(),
                    "bars": [[b.date, b.open, b.high, b.low, b.close, b.volume] for b in ordered],
                }
                handle, name = tempfile.mkstemp(dir=str(self.folder), prefix=".hist-", suffix=".tmp")
                try:
                    with os.fdopen(handle, "w", encoding="utf-8") as stream:
                        json.dump(payload, stream, separators=(",", ":"))
                    os.replace(name, self.path(symbol))
                except BaseException:
                    try:
                        os.unlink(name)
                    except OSError:
                        pass
                    raise
                return len(ordered)
        except OSError as exc:
            log.warning("quote history write failed: %s", exc)
            return 0


@dataclass(frozen=True)
class RoundTrip:
    symbol: str
    entry_bar: str
    exit_bar: str
    entry_price: float
    exit_price: float
    qty: float
    fee: float
    simulated: bool

    @property
    def net_return(self) -> float:
        if self.entry_price <= 0 or self.qty <= 0:
            return 0.0
        gross = (self.exit_price - self.entry_price) * self.qty
        return (gross - self.fee) / (self.entry_price * self.qty)


def read_fill_events(log_path: Path) -> list[dict[str, Any]]:
    """FILL and PARTIAL payloads from a hash-verified event log. A log that fails verification yields nothing."""
    from paper_trader.event_log import verify_log_file

    path = Path(log_path)
    if not path.exists():
        return []
    ok, _tip, _seq = verify_log_file(path)
    if not ok:
        log.warning("event log failed verification; fills ignored")
        return []
    fills: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            raw = json.loads(line)
        except json.JSONDecodeError:
            continue
        if raw.get("type") in {"FILL", "PARTIAL"} and isinstance(raw.get("payload"), dict):
            fills.append(raw["payload"])
    return fills


def round_trips(fills: Iterable[dict[str, Any]]) -> list[RoundTrip]:
    """Pair logged buys with the sells that close them, per symbol, at the volume-weighted entry price."""
    open_qty: dict[str, float] = {}
    open_cost: dict[str, float] = {}
    open_fee: dict[str, float] = {}
    open_bar: dict[str, str] = {}
    out: list[RoundTrip] = []
    for fill in fills:
        try:
            symbol = str(fill["symbol"])
            side = str(fill["side"])
            qty = float(fill.get("qty") or fill.get("filled_qty") or 0)
            price = float(fill["price"])
            fee = float(fill.get("fee") or 0)
            bar = str(fill.get("bar") or "")
        except (KeyError, TypeError, ValueError):
            continue
        simulated = str(fill.get("venue") or "paper") != "broker"
        if qty <= 0 or price <= 0:
            continue
        if side == "buy":
            if open_qty.get(symbol, 0.0) <= 0:
                open_bar[symbol] = bar
            open_qty[symbol] = open_qty.get(symbol, 0.0) + qty
            open_cost[symbol] = open_cost.get(symbol, 0.0) + qty * price
            open_fee[symbol] = open_fee.get(symbol, 0.0) + fee
        elif side == "sell" and open_qty.get(symbol, 0.0) > 0:
            held = open_qty[symbol]
            closing = min(qty, held)
            entry = open_cost[symbol] / held
            share = closing / held
            out.append(
                RoundTrip(symbol, open_bar.get(symbol, ""), bar, entry, price, closing, open_fee[symbol] * share + fee * (closing / qty), simulated)
            )
            open_qty[symbol] = held - closing
            open_cost[symbol] -= entry * closing
            open_fee[symbol] -= open_fee[symbol] * share
    return out


def attach_history(folder: Path) -> QuoteHistory:
    """Start storing every genuine daily load from the quote feed under ``folder``.

    Today's bar is still moving, so only closed bars are kept.
    """
    from paper_trader import quotes
    from paper_trader.learn import closed_bars

    history = QuoteHistory(folder)

    def sink(symbol: str, bars: list[Bar]) -> None:
        history.record(symbol, closed_bars(bars, symbol))

    quotes.set_history_sink(sink)
    return history
