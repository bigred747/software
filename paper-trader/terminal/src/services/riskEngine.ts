import type { Contract, Position } from "../types";

export type RiskSettings = {
  balance: number | null;
  buyingPower: number | null;
  riskPct: number;
  heatPct: number;
  dailyLossPct: number;
  aPlusCeiling: number;
  startOfDay: number | null;
  equity: number | null;
};

export type SizeResult = {
  ok: boolean;
  maxDollarRisk: number | null;
  contracts: number;
  reason: string;
  closestOtm: Contract | null;
};

export function maxTradeDollarRisk(settings: RiskSettings, aPlusActive: boolean): number | null {
  if (settings.balance == null || !(settings.balance > 0)) return null;
  const ceiling = Math.min(5, Math.max(0.1, settings.aPlusCeiling));
  const pct = aPlusActive ? ceiling : settings.riskPct;
  return settings.balance * (pct / 100);
}

export function dailyBreaker(settings: RiskSettings): { tripped: boolean; lossPct: number | null; label: string } {
  if (settings.startOfDay == null || settings.equity == null || !(settings.startOfDay > 0)) {
    return { tripped: false, lossPct: null, label: "UNREAD" };
  }
  const lossPct = ((settings.equity - settings.startOfDay) / settings.startOfDay) * 100;
  const tripped = lossPct <= -Math.abs(settings.dailyLossPct);
  return { tripped, lossPct, label: tripped ? "TRIPPED" : "GREEN / ARMED" };
}

export function openHeat(positions: Position[]): number {
  return positions.reduce((sum, position) => {
    const premium = position.entry * position.multiplier * position.qty;
    if (position.right !== "SPOT") return sum + premium;
    if (position.stop == null) return sum + premium;
    return sum + Math.abs(position.entry - position.stop) * position.qty;
  }, 0);
}

export function sizeContracts(
  contract: Contract,
  chain: Contract[],
  settings: RiskSettings,
  aPlusActive: boolean,
  positions: Position[],
): SizeResult {
  const budget = maxTradeDollarRisk(settings, aPlusActive);
  if (budget == null) {
    return { ok: false, maxDollarRisk: null, contracts: 0, reason: "Account balance unread. Set the paper balance before sizing.", closestOtm: null };
  }
  const breaker = dailyBreaker(settings);
  if (breaker.tripped) {
    return { ok: false, maxDollarRisk: budget, contracts: 0, reason: "Daily drawdown circuit breaker is tripped.", closestOtm: null };
  }
  if (contract.ask == null || !(contract.ask > 0) || !(contract.multiplier > 0)) {
    return { ok: false, maxDollarRisk: budget, contracts: 0, reason: "Ask unread. No contract size was invented.", closestOtm: null };
  }
  const unit = contract.ask * contract.multiplier;
  const buying = settings.buyingPower ?? settings.balance ?? 0;
  const byRisk = Math.floor(budget / unit);
  const byPower = Math.floor(buying / unit);
  const contracts = Math.max(0, Math.min(byRisk, byPower));
  const heatCap = (settings.balance ?? 0) * (settings.heatPct / 100);
  const heat = openHeat(positions);
  const closestOtm = closestAffordableOtm(contract, chain, budget);
  if (contracts < 1) {
    return {
      ok: false,
      maxDollarRisk: budget,
      contracts: 0,
      reason: `One contract costs ${unit.toFixed(2)}, above the max risk ${budget.toFixed(2)} or buying power.`,
      closestOtm,
    };
  }
  if (heat + unit * contracts > heatCap) {
    return { ok: false, maxDollarRisk: budget, contracts: 0, reason: "Portfolio heat would exceed the account cap.", closestOtm };
  }
  return { ok: true, maxDollarRisk: budget, contracts, reason: "Sized to max risk and buying power.", closestOtm };
}

export function closestAffordableOtm(contract: Contract, chain: Contract[], budget: number): Contract | null {
  const same = chain.filter((row) => row.right === contract.right && row.ask != null && row.strike != null && row.expiration === contract.expiration);
  const affordable = same.filter((row) => (row.ask as number) * row.multiplier <= budget);
  if (!affordable.length || contract.strike == null) return null;
  const otm = affordable.filter((row) => {
    if (contract.right === "CALL") return (row.strike as number) >= contract.strike!;
    return (row.strike as number) <= contract.strike!;
  });
  const pool = otm.length ? otm : affordable;
  return pool.slice().sort((a, b) => Math.abs((a.strike as number) - contract.strike!) - Math.abs((b.strike as number) - contract.strike!))[0] ?? null;
}

export function liquidityOk(contract: Contract): boolean {
  if (contract.bid == null || contract.ask == null || !(contract.ask > 0)) return false;
  const mid = (contract.bid + contract.ask) / 2;
  if (!(mid > 0)) return false;
  const spread = (contract.ask - contract.bid) / mid;
  const oi = contract.openInterest ?? 0;
  return spread <= 0.12 && oi >= 50;
}

export function aPlusReady(input: {
  stack30: string;
  stack195: string;
  stackDaily: string;
  direction: "GREEN" | "RED";
  squeezeFired: boolean;
  momentumRising: boolean;
  breakerArmed: boolean;
  liquid: boolean;
}): boolean {
  return (
    input.stack30 === input.direction &&
    input.stack195 === input.direction &&
    input.stackDaily === input.direction &&
    input.squeezeFired &&
    input.momentumRising &&
    input.breakerArmed &&
    input.liquid
  );
}
