"""Replay rules for the paper desk."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from paper_trader.backtest import max_drawdown, run_backtest
from paper_trader.indicators import rsi, sma, squeeze_alert
from paper_trader.journal import load_journal, save_journal, view_journal
from paper_trader.model import Bar, Params
from paper_trader.indicators import squeeze_marks
from paper_trader.samples import catalog_size, load_symbol, search_symbols


def bar(day: str, price: float, low: float | None = None, high: float | None = None, open_: float | None = None) -> Bar:
    open_ = price if open_ is None else open_
    high = price if high is None else high
    low = price if low is None else low
    high = max(high, open_, price)
    low = min(low, open_, price)
    return Bar(day, open_, high, low, price, 1)


def hand_bars() -> list[Bar]:
    prices = [10, 10, 10, 14, 14, 8, 8]
    return [bar(f"2024-01-0{index}", price) for index, price in enumerate(prices, start=1)]


class IndicatorTests(unittest.TestCase):
    def test_sma_uses_only_completed_bars(self) -> None:
        self.assertEqual(sma([1, 2, 3, 4], 2), [None, 1.5, 2.5, 3.5])

    def test_rsi_extremes(self) -> None:
        rising = list(range(1, 18))
        falling = list(range(18, 0, -1))
        self.assertEqual(rsi(rising, 14)[-1], 100)
        self.assertEqual(rsi(falling, 14)[-1], 0)

    def test_five_squeeze_dots_warn_before_a_release(self) -> None:
        levels = [0, 1, 1, 2, 3, 3]
        rising = [None, 0.1, 0.2, 0.3, 0.4, 0.5]
        warning = squeeze_alert(levels, rising)
        self.assertEqual(warning["kind"], "dots")
        self.assertEqual(warning["side"], "buy")
        self.assertEqual(warning["index"], 5)
        falling = [None, -0.1, -0.2, -0.2, -0.3, -0.4]
        self.assertEqual(squeeze_alert(levels, falling)["side"], "sell")
        self.assertEqual(squeeze_alert(levels + [3], rising + [0.6])["index"], 5)

    def test_a_fade_after_strength_is_the_sell(self) -> None:
        levels = [0, 3, 3, 3, 2]
        peaked = [0.1, 0.4, 0.8, 0.5, 0.2]
        first = squeeze_alert(levels[:4], peaked[:4])
        self.assertEqual(first["kind"], "steam")
        self.assertEqual(first["side"], "sell")
        later = squeeze_alert(levels, peaked)
        self.assertEqual(later["side"], "")
        quiet = squeeze_alert([0, 0, 0, 0], [0.2, 0.4, 0.3, 0.1])
        self.assertEqual(quiet["side"], "")

    def test_drawdown(self) -> None:
        self.assertAlmostEqual(max_drawdown([100, 120, 90]), 0.25)


class BacktestTests(unittest.TestCase):
    def test_crossover_fills_on_the_next_open(self) -> None:
        params = Params(fast=2, slow=3, rsi_period=0, cash=10_000, fee_bps=0, stop_pct=0)
        result = run_backtest(hand_bars(), params)
        self.assertEqual(len(result.trades), 1)
        trade = result.trades[0]
        self.assertEqual(trade.entry_price, 14)
        self.assertEqual(trade.exit_price, 8)
        self.assertEqual(trade.reason, "signal")
        self.assertAlmostEqual(result.cash, 10_000 * 8 / 14)

    def test_fee_reduces_cash(self) -> None:
        free = Params(fast=2, slow=3, rsi_period=0, cash=10_000, fee_bps=0, stop_pct=0)
        paid = Params(fast=2, slow=3, rsi_period=0, cash=10_000, fee_bps=100, stop_pct=0)
        free_cash = run_backtest(hand_bars(), free).cash
        paid_result = run_backtest(hand_bars(), paid)
        shares = 10_000 / (14 * 1.01)
        self.assertAlmostEqual(paid_result.cash, shares * 8 * 0.99)
        self.assertLess(paid_result.cash, free_cash)

    def test_stop_exits_inside_the_bar(self) -> None:
        bars = hand_bars()
        bars[5] = bar("2024-01-06", 8, low=1, high=14, open_=14)
        params = Params(fast=2, slow=3, rsi_period=0, cash=10_000, fee_bps=0, stop_pct=10)
        result = run_backtest(bars, params)
        self.assertEqual(len(result.trades), 1)
        self.assertEqual(result.trades[0].reason, "stop")
        self.assertAlmostEqual(result.trades[0].exit_price, 12.6)

    def test_gap_through_stop_fills_at_the_open(self) -> None:
        bars = hand_bars()
        bars[5] = bar("2024-01-06", 9, low=9, high=10, open_=10)
        params = Params(fast=2, slow=3, rsi_period=0, cash=10_000, fee_bps=0, stop_pct=10)
        result = run_backtest(bars, params)
        self.assertAlmostEqual(result.trades[0].exit_price, 10)

    def test_later_bars_do_not_change_closed_trades(self) -> None:
        bars = hand_bars() + [bar("2024-01-08", 8), bar("2024-01-09", 7)]
        params = Params(fast=2, slow=3, rsi_period=0, cash=10_000, fee_bps=0, stop_pct=0)
        early = run_backtest(bars[:7], params)
        later = run_backtest(bars, params)
        self.assertEqual(later.trades[: len(early.trades)], early.trades)

    def test_trade_button_order_fills_on_the_chosen_bar(self) -> None:
        params = Params(fast=2, slow=3, rsi_period=0, cash=10_000, fee_bps=0, stop_pct=0)
        result = run_backtest(hand_bars(), params, manual={1: "buy", 2: "sell"})
        self.assertEqual(result.trades[0].reason, "trade")
        self.assertEqual(result.trades[0].entry_price, 10)
        self.assertEqual(result.trades[0].exit_price, 10)

    def test_breaker_days_block_every_buy_and_leave_sells_alone(self) -> None:
        params = Params(fast=2, slow=3, rsi_period=0, cash=10_000, fee_bps=0, stop_pct=0)
        self.assertEqual(run_backtest(hand_bars(), params, halt_days=None).trades, run_backtest(hand_bars(), params).trades)
        for day in ("2024-01-04", "2024-01-05"):
            halted = run_backtest(hand_bars(), params, halt_days={day})
            self.assertEqual(halted.trades, [])
            self.assertEqual(halted.shares, 0)
            self.assertEqual(halted.cash, 10_000)
        blocked = run_backtest(hand_bars(), params, close_orders=[("2024-01-02", "buy")], halt_days={"2024-01-02"})
        self.assertEqual(blocked.shares, 0)
        sold = run_backtest(
            hand_bars(), params, close_orders=[("2024-01-02", "buy"), ("2024-01-03", "sell")], halt_days={"2024-01-03"}
        )
        self.assertEqual(sold.trades[0].reason, "trade")
        self.assertEqual(sold.trades[0].exit_date, "2024-01-03")

    def test_a_paper_fill_keeps_the_price_it_was_given(self) -> None:
        params = Params(fast=2, slow=3, rsi_period=0, cash=10_000, fee_bps=0, stop_pct=0)
        bars = hand_bars()
        locked = run_backtest(bars, params, close_orders=[("2024-01-02", "buy", 10.005), ("2024-01-03", "sell", 9.995)])
        self.assertAlmostEqual(locked.trades[0].entry_price, 10.005)
        self.assertAlmostEqual(locked.trades[0].exit_price, 9.995)
        bars[2] = bar("2024-01-03", 11)
        moved = run_backtest(bars, params, close_orders=[("2024-01-02", "buy", 10.005), ("2024-01-03", "sell", 9.995)])
        self.assertEqual(moved.trades[0], locked.trades[0])

    def test_bad_settings_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            run_backtest(hand_bars(), Params(fast=10, slow=5, rsi_period=0))


class SampleTests(unittest.TestCase):
    def test_samples_are_weekday_bars_and_can_trade(self) -> None:
        self.assertGreaterEqual(catalog_size(), 7500)
        for symbol in ("BTC-USD", "XRP-USD", "XLM-USD", "ETH-USD", "AAPL", "SPY", "ES"):
            bars = load_symbol(symbol)
            self.assertGreaterEqual(len(bars), 200)
            dates = [bar.date for bar in bars]
            self.assertEqual(dates, sorted(set(dates)))
        result = run_backtest(load_symbol("BTC-USD"), Params())
        self.assertGreaterEqual(len(result.trades), 1)
        self.assertGreater(result.equity_curve[-1][1], 0)
        self.assertTrue(any(trade.reason == "squeeze" for trade in result.trades))

    def test_search_finds_the_requested_names(self) -> None:
        xrp = search_symbols("xrp")
        self.assertEqual(xrp["symbols"][0]["symbol"], "XRP-USD")
        xlm = search_symbols("stellar")
        self.assertEqual(xlm["symbols"][0]["symbol"], "XLM-USD")
        bitcoin = search_symbols("bitcoin", "crypto")
        self.assertEqual(bitcoin["symbols"][0]["symbol"], "BTC-USD")
        futures = search_symbols("es", "future")
        self.assertEqual(futures["symbols"][0]["symbol"], "ES")
        self.assertEqual(search_symbols("", "stock")["total"], 7510)
        self.assertEqual(search_symbols("vgt")["symbols"][0]["symbol"], "VGT")
        self.assertEqual(search_symbols("uga")["symbols"][0]["symbol"], "UGA")

    def test_squeeze_releases_mark_a_direction(self) -> None:
        bars = load_symbol("XRP-USD")
        buys, sells, state = squeeze_marks([bar.high for bar in bars], [bar.low for bar in bars], [bar.close for bar in bars])
        self.assertEqual(len(state["level"]), len(bars))
        self.assertTrue(buys or sells)

    def test_partial_replay_matches_the_full_prefix(self) -> None:
        bars = load_symbol("AAPL")
        params = Params()
        partial = run_backtest(bars, params, end=80)
        full = run_backtest(bars, params)
        self.assertEqual(full.trades[: len(partial.trades)], partial.trades)

    def test_journal_round_trip(self) -> None:
        from paper_trader import quotes

        original = quotes.load_bars
        quotes.load_bars = lambda symbol, refresh=False: load_symbol(symbol)
        try:
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "paper_state.json"
                journal = load_journal(path)
                journal.cursor += 5
                save_journal(path, journal)
                loaded = load_journal(path)
                self.assertEqual(loaded.cursor, journal.cursor)
                journal.halt_days.append("2024-01-02")
                save_journal(path, journal)
                self.assertEqual(load_journal(path).halt_days, ["2024-01-02"])
                loaded = load_journal(path)
                view = view_journal(loaded)
                self.assertEqual(view["symbol"], "BTC-USD")
                self.assertEqual(view["cursor"], len(load_symbol("BTC-USD")))
                self.assertEqual(view["quote"], "market")
        finally:
            quotes.load_bars = original


class StudyAndPhoneTests(unittest.TestCase):
    def test_study_runner_stays_local(self) -> None:
        completed = subprocess.run(
            ["node", "--test", "web/study.test.mjs"],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_ten_timeframes_stay_inside_the_daily_sample(self) -> None:
        completed = subprocess.run(
            ["node", "--test", "web/frames.test.mjs"],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)

    def test_phone_fill_pays_slippage_like_a_market_order(self) -> None:
        script = r"""
import fs from "node:fs";
import vm from "node:vm";
const context = {};
context.globalThis = context;
vm.createContext(context);
vm.runInContext(fs.readFileSync("web/accounting.js", "utf8"), context);
vm.runInContext(fs.readFileSync("web/engine.js", "utf8"), context);
const bars = [];
for (let i = 0; i < 40; i += 1) bars.push({ date: "2024-02-" + String(i + 1).padStart(2, "0"), open: 100, high: 100, low: 100, close: 100, volume: 1 });
const session = context.PaperEngine.sessionFromBars("BTC-USD", bars, { fee_bps: 0 });
const bought = context.PaperEngine.trade(session, 5);
const sold = context.PaperEngine.fill(session, "sell", 5);
console.log(JSON.stringify({ buy: bought.fill, sell: sold.fill, cash: sold.cash }));
"""
        completed = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            cwd=Path(__file__).resolve().parents[1],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        got = json.loads(completed.stdout)
        self.assertAlmostEqual(got["buy"]["price"], 100.05)
        self.assertAlmostEqual(got["sell"]["price"], 99.95)
        self.assertEqual(got["buy"]["quote"], 100)
        self.assertLess(got["cash"], 10_000)

    def test_phone_prices_match_the_computer_samples(self) -> None:
        root = Path(__file__).resolve().parents[1]
        script = r"""
import fs from "node:fs";
import vm from "node:vm";
const context = {};
context.globalThis = context;
vm.createContext(context);
vm.runInContext(fs.readFileSync("web/accounting.js", "utf8"), context);
vm.runInContext(fs.readFileSync("web/engine.js", "utf8"), context);
const text = fs.readFileSync("paper_trader/catalog.txt", "utf8");
const rows = context.PaperEngine.parseCatalog(text);
const out = {};
for (const symbol of ["XRP-USD", "XLM-USD", "AAPL"]) {
  const row = rows.find((item) => item.symbol === symbol);
  out[symbol] = context.PaperEngine.buildBars(symbol, row, 220).map((bar) => bar.close);
}
console.log(JSON.stringify(out));
"""
        completed = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        got = json.loads(completed.stdout)
        for symbol, closes in got.items():
            expected = [bar.close for bar in load_symbol(symbol)]
            self.assertEqual(len(closes), len(expected))
            for left, right in zip(closes, expected):
                self.assertAlmostEqual(left, right, places=6)

    def test_catalog_keeps_every_original_market_and_the_new_etfs(self) -> None:
        rows = search_symbols("", "")
        self.assertEqual(rows["total"], 7510)
        for kind, floor in (("crypto", 60), ("stock", 4000), ("etf", 2500), ("future", 25)):
            self.assertGreaterEqual(search_symbols("", kind, 80)["matched"], floor)
        for ticker in ("XRP-USD", "XLM-USD", "BTC-USD", "ES", "NQ", "CL", "GC", "SPY", "AAPL"):
            self.assertEqual(search_symbols(ticker, "", 5)["symbols"][0]["symbol"], ticker)
        for ticker in ("VOO", "VTI", "VXUS", "QQQM", "SCHD", "SMH", "XLK", "VGT", "QQQ", "IVW", "SCHG", "IWF", "VUG", "QUAL", "IJH"):
            found = search_symbols(ticker, "etf", 5)["symbols"]
            self.assertEqual(found[0]["symbol"], ticker)

    def test_phone_ticket_follows_the_same_order_rules(self) -> None:
        root = Path(__file__).resolve().parents[1]
        script = r"""
import fs from "node:fs";
import vm from "node:vm";
const context = {};
context.globalThis = context;
vm.createContext(context);
vm.runInContext(fs.readFileSync("web/accounting.js", "utf8"), context);
vm.runInContext(fs.readFileSync("web/engine.js", "utf8"), context);
const E = context.PaperEngine;
const make = (last) => Array.from({ length: 60 }, (_, i) => ({
  date: "2024-01-" + String((i % 28) + 1).padStart(2, "0") + "-" + i, open: 100, high: Math.max(101, last), low: Math.min(99, last), close: i === 59 ? last : 100, volume: 1,
}));
const out = {};
const s = E.sessionFromBars("TEST", make(100), { fast: 10, slow: 30, rsi: 14, cash: 10000, fee_bps: 0, stop_pct: 0 });
const placed = E.place(s, { side: "buy", kind: "limit", limit: 95, tif: "GTC" }, 5, "2024-01-01");
out.working = placed.working.length;
out.flat = placed.shares;
E.replaceBars(s, make(94));
out.filled = E.work(s, 5, "2024-01-01", false);
const after = E.view(s);
out.shares = after.shares > 0;
out.left = after.working.length;
out.price = after.entry_price;
let err = "";
try { E.place(s, { side: "sell", kind: "stop", stop: 95 }, 5, "d"); } catch (e) { err = e.message; }
out.stopErr = err;
E.place(s, { side: "sell", kind: "stop", stop: 90, tif: "GTC" }, 5, "d");
E.replaceBars(s, make(89));
E.work(s, 5, "d", false);
out.sold = E.view(s).shares === 0;
E.place(s, { side: "buy", kind: "limit", limit: 50, tif: "DAY" }, 5, "d");
out.dayKept = E.view(s).working.length;
E.work(s, 5, "next-day", false);
out.dayGone = E.view(s).working.length;
E.place(s, { side: "buy", kind: "limit", limit: 50, tif: "GTC" }, 5, "d");
E.work(s, 5, "next-day", true);
out.breaker = E.view(s).working.length;
console.log(JSON.stringify(out));
"""
        completed = subprocess.run(
            ["node", "--input-type=module", "-e", script],
            cwd=root,
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        got = json.loads(completed.stdout)
        self.assertEqual(got["working"], 1)
        self.assertEqual(got["flat"], 0)
        self.assertTrue(got["filled"])
        self.assertTrue(got["shares"])
        self.assertEqual(got["left"], 0)
        self.assertAlmostEqual(got["price"], 94)
        self.assertIn("below the last price", got["stopErr"])
        self.assertTrue(got["sold"])
        self.assertEqual(got["dayKept"], 1)
        self.assertEqual(got["dayGone"], 0)
        self.assertEqual(got["breaker"], 0)


if __name__ == "__main__":
    unittest.main()
