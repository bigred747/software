import type { Contract, Position } from "../types";
import { readPaperBalance, savePaperBalance } from "./brokerAdapters";

const BOOK_KEY = "terminal.paper.positions";
const AUDIT_KEY = "terminal.paper.audit";
const WORKING_KEY = "terminal.paper.working";

export type WorkingOrder = {
  id: string;
  contract: Contract;
  ticket: Ticket;
  stop: number | null;
  trailPct: number | null;
  peak: number | null;
};

export function loadWorking(): WorkingOrder[] {
  try {
    const raw = localStorage.getItem(WORKING_KEY);
    return raw ? (JSON.parse(raw) as WorkingOrder[]) : [];
  } catch {
    return [];
  }
}

function saveWorking(rows: WorkingOrder[]): void {
  localStorage.setItem(WORKING_KEY, JSON.stringify(rows));
}

function restOrder(contract: Contract, ticket: Ticket, stop: number | null, detail: string): { ok: boolean; detail: string; positions: Position[] } {
  const rows = loadWorking();
  rows.push({
    id: `${contract.symbol}-${Date.now()}`,
    contract,
    ticket,
    stop,
    trailPct: ticket.orderType === "Trailing Stop %" ? ticket.limit : null,
    peak: contract.bid,
  });
  saveWorking(rows);
  writeAudit(detail);
  return { ok: true, detail, positions: loadPositions() };
}

export type Ticket = {
  side: "BUY_TO_OPEN" | "SELL_TO_CLOSE" | "SELL_TO_OPEN";
  orderType: "Market" | "Limit" | "Stop-Loss" | "Trailing Stop %";
  qty: number;
  limit: number | null;
  liveRequested: boolean;
};

export function loadPositions(): Position[] {
  try {
    const raw = localStorage.getItem(BOOK_KEY);
    const rows = raw ? (JSON.parse(raw) as Position[]) : [];
    return rows.map((row) => ({
      ...row,
      side: row.side === "short" ? "short" : "long",
      peak: row.peak ?? row.entry,
    }));
  } catch {
    return [];
  }
}

function savePositions(rows: Position[]): void {
  localStorage.setItem(BOOK_KEY, JSON.stringify(rows));
}

export function loadAudit(): string[] {
  try {
    const raw = localStorage.getItem(AUDIT_KEY);
    return raw ? (JSON.parse(raw) as string[]) : [];
  } catch {
    return [];
  }
}

export function writeAudit(text: string): void {
  const rows = loadAudit();
  rows.unshift(`${new Date().toISOString()} ${text}`);
  localStorage.setItem(AUDIT_KEY, JSON.stringify(rows.slice(0, 200)));
}

export function routeOrder(contract: Contract, ticket: Ticket, stop: number | null): { ok: boolean; detail: string; positions: Position[] } {
  if (ticket.liveRequested) {
    writeAudit("Live order refused. Live stays locked.");
    return { ok: false, detail: "Live stays locked. The order was not sent.", positions: loadPositions() };
  }
  const balance = readPaperBalance();
  if (balance == null) return { ok: false, detail: "Paper balance unread.", positions: loadPositions() };
  if (!(ticket.qty >= 1)) return { ok: false, detail: "Quantity must be at least 1.", positions: loadPositions() };
  const positions = loadPositions();
  if (ticket.orderType === "Limit") {
    if (ticket.limit == null || !(ticket.limit > 0)) return { ok: false, detail: "Enter a limit price.", positions };
    const marketable =
      ticket.side === "SELL_TO_OPEN" || ticket.side === "SELL_TO_CLOSE"
        ? contract.bid != null && contract.bid >= ticket.limit
        : contract.ask != null && contract.ask <= ticket.limit;
    if (!marketable) return restOrder(contract, ticket, stop, `Paper limit resting at ${ticket.limit.toFixed(2)}.`);
  }
  if (ticket.orderType === "Stop-Loss") {
    if (ticket.limit == null || !(ticket.limit > 0)) return { ok: false, detail: "Enter the stop price.", positions };
    return restOrder(contract, ticket, stop, `Paper stop resting at ${ticket.limit.toFixed(2)}.`);
  }
  if (ticket.orderType === "Trailing Stop %") {
    if (ticket.side !== "SELL_TO_CLOSE") return { ok: false, detail: "Trailing stop applies to an open paper position.", positions };
    if (ticket.limit == null || !(ticket.limit > 0)) return { ok: false, detail: "Enter the trailing stop percent.", positions };
    return restOrder(contract, ticket, stop, `Paper trailing stop resting at ${ticket.limit.toFixed(2)}%.`);
  }
  if (ticket.side === "SELL_TO_OPEN") {
    const price = contract.bid;
    if (price == null || !(price > 0)) return { ok: false, detail: "Bid unread. No fill price was invented.", positions };
    const credit = price * contract.multiplier * ticket.qty;
    positions.push({
      id: `${contract.symbol}-short-${Date.now()}`,
      symbol: contract.symbol,
      contract: contract.symbol,
      right: contract.right,
      qty: ticket.qty,
      entry: price,
      multiplier: contract.multiplier,
      stop,
      openedAt: new Date().toISOString(),
      side: "short",
      peak: price,
    });
    savePaperBalance(balance + credit);
    savePositions(positions);
    writeAudit(`Paper SELL TO OPEN ${ticket.qty} ${contract.symbol} at ${price.toFixed(2)}`);
    return { ok: true, detail: `Paper short fill ${ticket.qty} at ${price.toFixed(2)}.`, positions };
  }
  if (ticket.side === "BUY_TO_OPEN") {
    const price = contract.ask;
    if (price == null || !(price > 0)) return { ok: false, detail: "Ask unread. No fill price was invented.", positions };
    const cost = price * contract.multiplier * ticket.qty;
    if (cost > balance) return { ok: false, detail: "Paper buying power is below the order cost.", positions };
    savePaperBalance(balance - cost);
    positions.push({
      id: `${contract.symbol}-${Date.now()}`,
      symbol: contract.symbol,
      contract: contract.symbol,
      right: contract.right,
      qty: ticket.qty,
      entry: price,
      multiplier: contract.multiplier,
      stop,
      openedAt: new Date().toISOString(),
      side: "long",
      peak: price,
    });
    savePositions(positions);
    writeAudit(`Paper BUY TO OPEN ${ticket.qty} ${contract.symbol} at ${price.toFixed(2)}`);
    return { ok: true, detail: `Paper fill ${ticket.qty} at ${price.toFixed(2)}.`, positions };
  }
  const short = positions.find((row) => row.contract === contract.symbol && row.side === "short");
  if (short) {
    const price = contract.ask;
    if (price == null || !(price > 0)) return { ok: false, detail: "Ask unread. No exit price was invented.", positions };
    const cost = price * short.multiplier * short.qty;
    if (cost > balance) return { ok: false, detail: "Paper buying power is below the close cost.", positions };
    savePaperBalance(balance - cost);
    const next = positions.filter((row) => row.id !== short.id);
    savePositions(next);
    writeAudit(`Paper BUY TO CLOSE ${short.qty} ${contract.symbol} at ${price.toFixed(2)}`);
    return { ok: true, detail: `Paper short close at ${price.toFixed(2)}.`, positions: next };
  }
  const open = positions.find((row) => row.contract === contract.symbol && row.side !== "short");
  if (!open) return { ok: false, detail: "No paper position to close.", positions };
  const price = contract.bid;
  if (price == null || !(price > 0)) return { ok: false, detail: "Bid unread. No exit price was invented.", positions };
  savePaperBalance(balance + price * open.multiplier * open.qty);
  const next = positions.filter((row) => row.id !== open.id);
  savePositions(next);
  writeAudit(`Paper SELL TO CLOSE ${open.qty} ${contract.symbol} at ${price.toFixed(2)}`);
  return { ok: true, detail: `Paper close at ${price.toFixed(2)}.`, positions: next };
}

export function routeSpot(
  symbol: string,
  price: number | null,
  ticket: { side: "BUY_TO_OPEN" | "SELL_TO_CLOSE"; qty: number; liveRequested: boolean },
  stop: number | null,
): { ok: boolean; detail: string; positions: Position[] } {
  if (ticket.liveRequested) {
    writeAudit("Live order refused. Live stays locked.");
    return { ok: false, detail: "Live stays locked. The order was not sent.", positions: loadPositions() };
  }
  const balance = readPaperBalance();
  if (balance == null) return { ok: false, detail: "Paper balance unread.", positions: loadPositions() };
  if (price == null || !(price > 0)) return { ok: false, detail: "Last price unread. No fill price was invented.", positions: loadPositions() };
  if (!(ticket.qty >= 1)) return { ok: false, detail: "Quantity must be at least 1.", positions: loadPositions() };
  const positions = loadPositions();
  if (ticket.side === "BUY_TO_OPEN") {
    const cost = price * ticket.qty;
    if (cost > balance) return { ok: false, detail: "Paper buying power is below the share cost.", positions };
    savePaperBalance(balance - cost);
    positions.push({
      id: `${symbol}-spot-${Date.now()}`,
      symbol,
      contract: `${symbol}-SPOT`,
      right: "SPOT",
      qty: ticket.qty,
      entry: price,
      multiplier: 1,
      stop,
      openedAt: new Date().toISOString(),
      side: "long",
      peak: price,
    });
    savePositions(positions);
    writeAudit(`Paper BUY ${ticket.qty} ${symbol} shares at the last print ${price.toFixed(2)}`);
    return { ok: true, detail: `Paper share fill ${ticket.qty} at the last print ${price.toFixed(2)}.`, positions };
  }
  const open = positions.find((row) => row.contract === `${symbol}-SPOT`);
  if (!open) return { ok: false, detail: "No paper share position to close.", positions };
  savePaperBalance(balance + price * open.qty);
  const next = positions.filter((row) => row.id !== open.id);
  savePositions(next);
  writeAudit(`Paper SELL ${open.qty} ${symbol} shares at the last print ${price.toFixed(2)}`);
  return { ok: true, detail: `Paper share close at the last print ${price.toFixed(2)}.`, positions: next };
}

export function matchWorkingOrders(contracts: Contract[]): Position[] {
  const kept: WorkingOrder[] = [];
  for (const order of loadWorking()) {
    const live = contracts.find((row) => row.symbol === order.contract.symbol) || order.contract;
    const bid = live.bid;
    const ask = live.ask;
    let fill = false;
    if (order.ticket.orderType === "Limit" && order.ticket.limit != null) {
      fill =
        order.ticket.side === "BUY_TO_OPEN"
          ? ask != null && ask <= order.ticket.limit
          : bid != null && bid >= order.ticket.limit;
    } else if (order.ticket.orderType === "Stop-Loss" && order.ticket.limit != null) {
      fill =
        order.ticket.side === "BUY_TO_OPEN"
          ? ask != null && ask >= order.ticket.limit
          : bid != null && bid <= order.ticket.limit;
    } else if (order.ticket.orderType === "Trailing Stop %" && order.trailPct != null && bid != null) {
      const peak = Math.max(order.peak ?? bid, bid);
      order.peak = peak;
      fill = bid <= peak * (1 - order.trailPct / 100);
    }
    if (!fill) {
      kept.push(order);
      continue;
    }
    routeOrder(live, { ...order.ticket, orderType: "Market", limit: null }, order.stop);
  }
  saveWorking(kept);
  return loadPositions();
}

export function managePaperExits(
  contracts: Contract[],
  takeProfitPct: number,
  stopLossPct: number,
  trailPct: number,
  underlying: number | null,
): Position[] {
  const balance = readPaperBalance();
  if (balance == null) return loadPositions();
  let cash = balance;
  const kept: Position[] = [];
  for (const position of loadPositions()) {
    if (position.right === "SPOT" || position.side === "short") {
      kept.push(position);
      continue;
    }
    const contract = contracts.find((row) => row.symbol === position.contract);
    const bid = contract?.bid;
    if (bid == null || !(bid > 0)) {
      kept.push(position);
      continue;
    }
    const peak = Math.max(position.peak ?? position.entry, bid);
    const take = takeProfitPct > 0 && bid >= position.entry * (1 + takeProfitPct / 100);
    const stop = stopLossPct > 0 && bid <= position.entry * (1 - stopLossPct / 100);
    const trail = trailPct > 0 && bid <= peak * (1 - trailPct / 100);
    const atrHit =
      underlying != null &&
      position.stop != null &&
      ((position.right === "CALL" && underlying <= position.stop) || (position.right === "PUT" && underlying >= position.stop));
    if (take || stop || trail || atrHit) {
      cash += bid * position.multiplier * position.qty;
      writeAudit(`Paper exit ${position.contract} at ${bid.toFixed(2)} (${take ? "take profit" : atrHit ? "2 ATR" : stop ? "stop" : "trail"})`);
      continue;
    }
    kept.push({ ...position, peak });
  }
  savePaperBalance(cash);
  savePositions(kept);
  return kept;
}

export function flattenPaper(mark: (contract: string, side: "long" | "short") => number | null): Position[] {
  const balance = readPaperBalance();
  if (balance == null) return loadPositions();
  let cash = balance;
  const kept: Position[] = [];
  for (const position of loadPositions()) {
    const price = mark(position.contract, position.side);
    if (price == null) {
      kept.push(position);
      continue;
    }
    const value = price * position.multiplier * position.qty;
    if (position.side === "short") {
      if (value > cash) {
        kept.push(position);
        continue;
      }
      cash -= value;
    } else {
      cash += value;
    }
    writeAudit(`Paper flatten ${position.contract} at ${price.toFixed(2)}`);
  }
  savePaperBalance(cash);
  savePositions(kept);
  return kept;
}
