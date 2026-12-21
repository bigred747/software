import { fetchChain, fetchChart } from "./marketData";
import { readCarter } from "./indicators";
import { aPlusReady, dailyBreaker, sizeContracts } from "./riskEngine";
import { syncBalance } from "./brokerAdapters";
import { routeOrder } from "./executionRouter";
import type { HealthId } from "../types";

export type CheckResult = { id: HealthId; ok: boolean; detail: string };

export async function runVerification(paperBalance: number | null): Promise<CheckResult[]> {
  const results: CheckResult[] = [];

  const broker = await syncBalance("paper");
  results.push({
    id: "broker",
    ok: paperBalance != null && broker.equity === paperBalance,
    detail: paperBalance == null ? "Set the paper balance, then run the test again." : `Paper equity ${broker.equity}`,
  });

  const sized = sizeContracts(
    {
      symbol: "TEST",
      right: "CALL",
      strike: 100,
      bid: 1,
      ask: 1.2,
      mid: 1.1,
      iv: 20,
      openInterest: 100,
      volume: 10,
      expiration: "2099-01-01",
      dte: 10,
      style: "Monthly",
      multiplier: 100,
      delta: 0.4,
      gamma: 0.01,
      theta: -0.02,
      vega: 0.1,
      greeksSource: "test fixture, not a market quote",
    },
    [],
    {
      balance: 25000,
      buyingPower: 25000,
      riskPct: 2,
      heatPct: 6,
      dailyLossPct: 3,
      aPlusCeiling: 4,
      startOfDay: 25000,
      equity: 25000,
    },
    false,
    [],
  );
  results.push({
    id: "risk",
    ok: sized.ok && sized.contracts === 4 && sized.maxDollarRisk === 500,
    detail: `Max risk 500 on a 25000 paper fixture sizes ${sized.contracts} contracts.`,
  });

  const locked = !aPlusReady({
    stack30: "GREEN",
    stack195: "MIXED",
    stackDaily: "GREEN",
    direction: "GREEN",
    squeezeFired: true,
    momentumRising: true,
    breakerArmed: true,
    liquid: true,
  });
  const open = aPlusReady({
    stack30: "GREEN",
    stack195: "GREEN",
    stackDaily: "GREEN",
    direction: "GREEN",
    squeezeFired: true,
    momentumRising: true,
    breakerArmed: true,
    liquid: true,
  });
  results.push({
    id: "aplus",
    ok: locked && open,
    detail: locked && open ? "A+ gate stays locked until all four rules are green." : "A+ gate did not match the four rules.",
  });

  const breaker = dailyBreaker({
    balance: 25000,
    buyingPower: 25000,
    riskPct: 2,
    heatPct: 6,
    dailyLossPct: 3,
    aPlusCeiling: 4,
    startOfDay: 25000,
    equity: 24200,
  });
  results.push({
    id: "breaker",
    ok: breaker.tripped,
    detail: breaker.tripped ? "A 3.2% paper loss trips the daily breaker." : "Daily breaker did not trip.",
  });

  try {
    const chart = await fetchChart("SPY", "30m");
    const session = await fetchChart("SPY", "39m");
    const half = await fetchChart("SPY", "195m");
    const quarter = await fetchChart("SPY", "1Q");
    results.push({
      id: "timeframe",
      ok: chart.bars.length > 20 && session.bars.length > 10 && half.bars.length > 10 && quarter.bars.length > 8 && chart.price > 0 && quarter.price > 0,
      detail: `SPY 30m ${chart.bars.length} bars, 39m ${session.bars.length}, 195m ${half.bars.length}, 1Q ${quarter.bars.length}, last ${chart.price}. Zoom default is 80 bars.`,
    });
    const carter = readCarter(chart.bars);
    results.push({
      id: "carter",
      ok: carter.stack !== "UNREAD" && carter.stopLong != null,
      detail: `EMA stack ${carter.stack}. 2 ATR long stop ${carter.stopLong?.toFixed(2) ?? "unread"}.`,
    });
  } catch (error) {
    const detail = error instanceof Error ? error.message : "Chart unread";
    results.push({ id: "timeframe", ok: false, detail });
    results.push({ id: "carter", ok: false, detail });
  }

  try {
    const [etf, tech, crypto] = await Promise.all([fetchChain("SPY"), fetchChain("NVDA"), fetchChain("BTC")]);
    const sample = (chain: typeof etf) => chain.contracts.find((row) => row.ask != null && row.bid != null && row.delta != null);
    const ok = Boolean(etf.ok && tech.ok && crypto.ok && sample(etf) && sample(tech) && sample(crypto));
    results.push({
      id: "chains",
      ok,
      detail: ok
        ? `SPY ${etf.contracts.length}, NVDA ${tech.contracts.length}, BTC ${crypto.contracts.length} contracts with listed bid, ask, and delta.`
        : etf.detail || tech.detail || crypto.detail || "A multi-asset option chain was unread",
    });
  } catch (error) {
    results.push({ id: "chains", ok: false, detail: error instanceof Error ? error.message : "Chain unread" });
  }

  const refused = routeOrder(
    {
      symbol: "DRY-RUN",
      right: "CALL",
      strike: 1,
      bid: 1,
      ask: 1,
      mid: 1,
      iv: null,
      openInterest: null,
      volume: null,
      expiration: "",
      dte: null,
      style: "Monthly",
      multiplier: 100,
      delta: null,
      gamma: null,
      theta: null,
      vega: null,
      greeksSource: "unread",
    },
    { side: "BUY_TO_OPEN", orderType: "Market", qty: 1, limit: null, liveRequested: true },
    null,
  );
  results.push({
    id: "router",
    ok: !refused.ok && refused.detail.includes("Live stays locked"),
    detail: refused.detail,
  });

  return results;
}
