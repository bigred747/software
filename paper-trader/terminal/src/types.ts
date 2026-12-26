export type Bar = {
  time: string;
  open: number;
  high: number;
  low: number;
  close: number;
  volume: number;
};

export type ChartPayload = {
  symbol: string;
  frame: string;
  bars: Bar[];
  price: number;
  asOf: string;
  source: string;
  note: string;
};

export type Right = "CALL" | "PUT";

export type Contract = {
  symbol: string;
  right: Right;
  strike: number | null;
  bid: number | null;
  ask: number | null;
  mid: number | null;
  iv: number | null;
  openInterest: number | null;
  volume: number | null;
  expiration: string;
  dte: number | null;
  style: string;
  multiplier: number;
  delta: number | null;
  gamma: number | null;
  theta: number | null;
  vega: number | null;
  greeksSource: string;
};

export type ChainPayload = {
  ok: boolean;
  symbol: string;
  spot: number | null;
  source: string;
  contracts: Contract[];
  detail?: string;
};

export type BrokerName = "paper" | "alpaca" | "ibkr" | "tradier" | "coinbase";

export type BrokerSnapshot = {
  provider: BrokerName;
  connected: boolean;
  equity: number | null;
  buyingPower: number | null;
  cash: number | null;
  daytradeCount: number | null;
  optionsLevel: string | number | null;
  error: string;
  liveLocked: true;
  fallback: boolean;
};

export type Position = {
  id: string;
  symbol: string;
  contract: string;
  right: Right | "SPOT";
  qty: number;
  entry: number;
  multiplier: number;
  stop: number | null;
  openedAt: string;
  side: "long" | "short";
  peak: number | null;
};

export type AuditRow = {
  at: string;
  text: string;
};

export type HealthId =
  | "broker"
  | "risk"
  | "aplus"
  | "breaker"
  | "timeframe"
  | "carter"
  | "chains"
  | "router";
