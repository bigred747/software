import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";
import test from "node:test";

const context = { console };
context.globalThis = context;
vm.createContext(context);
for (const file of ["accounting.js", "engine.js"]) {
  vm.runInContext(fs.readFileSync(new URL("./" + file, import.meta.url), "utf8"), context);
}
const A = context.PaperAccounting;
const E = context.PaperEngine;

test("ES is fifty dollars a point, same as the Python book", () => {
  const es = A.specFor("ES=F", "future");
  assert.equal(es.multiplier, 50);
  assert.equal(es.contract, true);
  const spec = A.bookSpec("ES", "future", "contract");
  assert.equal(A.unrealized(2, 7600, 7610, spec), 1000);
  assert.equal(A.markEquity(49995, 2, 7600, 7610, spec), 49995 + 1000);
  assert.equal(A.feeFor(2, 7600, spec, 5), 5);
});

test("whole contracts on margin, fractional cash for stocks", () => {
  const es = A.specFor("ES", "future");
  assert.equal(A.affordableQty(10000, 7600, es, 5), 0);
  assert.equal(A.affordableQty(100000, 7600, es, 5), 4);
  const stock = A.specFor("AAPL", "stock");
  const qty = A.affordableQty(1000, 100, stock, 10);
  assert.ok(Math.abs(qty * 100 * 1.001 - 1000) < 1e-6);
});

test("legacy futures positions keep fractional 1x books", () => {
  const legacy = A.bookSpec("ES", "future", undefined);
  assert.equal(legacy.contract, false);
  assert.equal(legacy.multiplier, 1);
  assert.equal(A.unrealized(1.3086, 7600, 7700, legacy), 1.3086 * 100);
});

test("drawdown matches the server rule", () => {
  assert.equal(A.drawdown([100, 120, 90, 110]), 0.25);
  assert.equal(A.drawdown([]), 0);
  assert.equal(A.drawdown([100, 110, 120]), 0);
  assert.equal(A.drawdownFromPeak(120, 90), 0.25);
});

test("tick rounding goes the unfavourable way", () => {
  const es = A.specFor("ES", "future");
  assert.equal(A.roundTick(7600.1, es, "up"), 7600.25);
  assert.equal(A.roundTick(7600.1, es, "down"), 7600);
});

test("quote age is judged per product and only while the session is open", () => {
  const now = 1_700_000_000_000;
  const open = { open: true, session: "GLOBEX", limit_s: 1200, as_of: now / 1000 - 300 };
  assert.equal(A.quoteVerdict(open, open.as_of, now).state, "fresh");
  assert.equal(A.quoteVerdict(open, now / 1000 - 1500, now).state, "stale");
  assert.equal(A.quoteVerdict({ ...open, open: false }, now / 1000 - 99999, now).state, "closed");
  assert.equal(A.quoteVerdict(null, 0, now).state, "unknown");
});

test("chips surface session, quote, instrument, legacy, drift and broker state", () => {
  const now = 1_700_000_000_000;
  const paper = {
    symbol: "ES",
    equity: 10000,
    max_drawdown_pct: 9.5,
    legacy_fractional: true,
    instrument: { symbol: "ES", contract: false, accounting: "cash", multiplier: 1, tick_size: 0.25 },
    quote_status: { open: true, session: "GLOBEX", limit_s: 1200, as_of: now / 1000 - 60 },
    integrity: { status: "drift", share_gap: 1, cash_gap: 2 },
    broker_reconcile: { status: "dry_run", breaks: [] },
  };
  const ids = A.chips(paper, now).map((chip) => chip.id);
  for (const id of ["session", "quote", "instrument", "legacy", "drawdown", "integrity", "reconcile"]) assert.ok(ids.includes(id), id);
  const quiet = A.chips({ ...paper, integrity: { status: "ok" } }, now).map((chip) => chip.id);
  assert.ok(!quiet.includes("integrity"));
});

const rows = E.parseCatalog("ES=F\tE-mini S&P\tfuture\nMES=F\tMicro E-mini S&P\tfuture\nAAPL\tApple\tstock");

test("phone engine trades futures in whole contracts with the multiplier", () => {
  const session = E.open(rows, "MES=F", { cash: 200000 });
  const view = E.fill(session, "buy", 0);
  assert.equal(view.accounting, "contract");
  assert.equal(view.multiplier, 5);
  assert.equal(Number.isInteger(view.shares), true);
  assert.ok(view.shares >= 1);
  const entry = session.entryPrice;
  const price = session.bars[session.cursor - 1].close;
  assert.ok(Math.abs(view.open_pnl - view.shares * 5 * (price - entry)) < 1e-6);
  assert.ok(Math.abs(view.equity - (session.cash + view.open_pnl)) < 1e-6);
  const closed = E.fill(session, "sell", 0);
  assert.equal(closed.shares, 0);
  assert.ok(session.trades.length === 1);
  const entryFee = view.shares * A.specFor("MES", "future").feePerContract;
  assert.ok(Math.abs(session.cash - (200000 - entryFee + session.trades[0].pnl)) < 1e-6);
});

test("phone engine refuses a futures buy the margin cannot cover", () => {
  const session = E.open(rows, "MES=F", { cash: 500 });
  assert.throws(() => E.fill(session, "buy", 0), /margin/);
});

test("stock path keeps the fractional fully funded math", () => {
  const session = E.open(rows, "AAPL", { cash: 10000, fee_bps: 10 });
  const view = E.fill(session, "buy", 0);
  assert.equal(view.accounting, "cash");
  assert.equal(view.multiplier, 1);
  assert.ok(view.shares > 0);
  assert.ok(Math.abs(session.cash) < 1e-6 || session.cash >= 0);
});

test("drawdown survives a snapshot and restore", () => {
  const session = E.open(rows, "AAPL", { cash: 10000 });
  E.fill(session, "buy", 0);
  E.view(session);
  session.peakEquity = session.peakEquity * 1.1;
  const saved = E.snapshot(session);
  const again = E.open(rows, "AAPL", { cash: 10000 });
  E.restore(again, saved);
  assert.equal(again.peakEquity, session.peakEquity);
  assert.ok(E.view(again).max_drawdown_pct > 8);
});
