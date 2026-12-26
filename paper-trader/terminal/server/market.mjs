const UA = {
  "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
  Accept: "application/json",
};

const YAHOO = {
  BTC: "BTC-USD",
  ETH: "ETH-USD",
  SOL: "SOL-USD",
};

const FRAME = {
  "1m": { interval: "1m", range: "5d" },
  "5m": { interval: "5m", range: "1mo" },
  "15m": { interval: "15m", range: "1mo" },
  "30m": { interval: "30m", range: "60d" },
  "39m": { interval: "2m", range: "60d", bucket: 39 },
  "1h": { interval: "60m", range: "3mo" },
  "78m": { interval: "5m", range: "60d", bucket: 78 },
  "195m": { interval: "5m", range: "60d", bucket: 195 },
  "4h": { interval: "60m", range: "6mo", hours: 4 },
  "1D": { interval: "1d", range: "2y" },
  "1W": { interval: "1wk", range: "5y" },
  "1M": { interval: "1mo", range: "max" },
};

let crumbCache = { crumb: "", cookie: "", at: 0 };

function yahooSymbol(symbol) {
  const key = String(symbol || "").toUpperCase();
  return YAHOO[key] || key;
}

async function getJson(url) {
  const response = await fetch(url, { headers: UA });
  const text = await response.text();
  if (!response.ok) {
    const error = new Error(`Quote feed HTTP ${response.status}`);
    error.status = response.status;
    throw error;
  }
  return JSON.parse(text);
}

function nyParts(ms) {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/New_York",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
    weekday: "short",
  }).formatToParts(new Date(ms));
  const read = (type) => parts.find((part) => part.type === type)?.value || "";
  return {
    day: `${read("year")}-${read("month")}-${read("day")}`,
    hour: Number(read("hour")),
    minute: Number(read("minute")),
    weekday: read("weekday"),
  };
}

function aggregateSession(bars, bucket, crypto) {
  const groups = new Map();
  for (const bar of bars) {
    const ms = Date.parse(bar.time);
    if (!Number.isFinite(ms)) continue;
    let key;
    if (crypto) {
      const day = new Date(ms).toISOString().slice(0, 10);
      const minute = new Date(ms).getUTCHours() * 60 + new Date(ms).getUTCMinutes();
      key = `${day}:${Math.floor(minute / bucket)}`;
    } else {
      const local = nyParts(ms);
      if (local.weekday === "Sat" || local.weekday === "Sun") continue;
      const minute = local.hour * 60 + local.minute;
      const open = 9 * 60 + 30;
      const close = 16 * 60;
      if (minute < open || minute >= close) continue;
      key = `${local.day}:${Math.floor((minute - open) / bucket)}`;
    }
    const current = groups.get(key);
    if (!current) {
      groups.set(key, { ...bar });
    } else {
      current.high = Math.max(current.high, bar.high);
      current.low = Math.min(current.low, bar.low);
      current.close = bar.close;
      current.volume += bar.volume;
    }
  }
  return [...groups.values()];
}

function aggregateHours(bars, hours) {
  const groups = new Map();
  for (const bar of bars) {
    const ms = Date.parse(bar.time);
    if (!Number.isFinite(ms)) continue;
    const key = Math.floor(ms / (hours * 3600 * 1000));
    const current = groups.get(key);
    if (!current) groups.set(key, { ...bar });
    else {
      current.high = Math.max(current.high, bar.high);
      current.low = Math.min(current.low, bar.low);
      current.close = bar.close;
      current.volume += bar.volume;
    }
  }
  return [...groups.values()];
}

export async function loadChart(symbol, frame) {
  const spec = FRAME[frame];
  if (!spec) throw new Error("Unknown timeframe");
  const yahoo = yahooSymbol(symbol);
  const url =
    "https://query1.finance.yahoo.com/v8/finance/chart/" +
    encodeURIComponent(yahoo) +
    `?interval=${spec.interval}&range=${spec.range}&includePrePost=false`;
  const payload = await getJson(url);
  const result = payload?.chart?.result?.[0];
  const stamps = result?.timestamp || [];
  const quote = result?.indicators?.quote?.[0] || {};
  const bars = [];
  for (let i = 0; i < stamps.length; i += 1) {
    const open = quote.open?.[i];
    const high = quote.high?.[i];
    const low = quote.low?.[i];
    const close = quote.close?.[i];
    if (![open, high, low, close].every((value) => Number.isFinite(value) && value > 0)) continue;
    bars.push({
      time: new Date(stamps[i] * 1000).toISOString(),
      open,
      high,
      low,
      close,
      volume: Number.isFinite(quote.volume?.[i]) ? quote.volume[i] : 0,
    });
  }
  const crypto = ["BTC", "ETH", "SOL"].includes(String(symbol).toUpperCase());
  let out = bars;
  if (spec.bucket) out = aggregateSession(bars, spec.bucket, crypto);
  if (spec.hours) out = aggregateHours(bars, spec.hours);
  const price = Number(result?.meta?.regularMarketPrice);
  if (!out.length || !(price > 0)) throw new Error(`No market quote for ${symbol}`);
  return {
    symbol: String(symbol).toUpperCase(),
    frame,
    bars: out,
    price,
    asOf: new Date((result.meta.regularMarketTime || Date.now() / 1000) * 1000).toISOString(),
    source: "Yahoo Finance chart",
    note: crypto && spec.bucket ? "Crypto session bars use equal UTC buckets." : "Market quote.",
  };
}

function cookieHeader(response) {
  const rows = response.headers.getSetCookie?.() || [];
  return rows.map((row) => row.split(";")[0]).filter(Boolean);
}

async function yahooCrumb() {
  if (crumbCache.crumb && Date.now() - crumbCache.at < 30 * 60 * 1000) return crumbCache;
  const seed = await fetch("https://fc.yahoo.com", { headers: UA, redirect: "manual" });
  const quote = await fetch("https://finance.yahoo.com/quote/SPY", { headers: UA, redirect: "manual" });
  const cookie = [...cookieHeader(seed), ...cookieHeader(quote)].join("; ");
  const response = await fetch("https://query2.finance.yahoo.com/v1/test/getcrumb", {
    headers: { ...UA, Accept: "*/*", Cookie: cookie },
  });
  const crumb = (await response.text()).trim();
  if (!response.ok || !crumb || crumb.includes("<") || crumb.includes("{")) throw new Error("Option chain crumb unread");
  crumbCache = { crumb, cookie, at: Date.now() };
  return crumbCache;
}

function num(value) {
  const n = Number(value);
  return Number.isFinite(n) ? n : null;
}

function normCdf(x) {
  const t = 1 / (1 + 0.2316419 * Math.abs(x));
  const d = 0.3989423 * Math.exp((-x * x) / 2);
  const p = d * t * (0.3193815 + t * (-0.3565638 + t * (1.781478 + t * (-1.821256 + t * 1.330274))));
  return x > 0 ? 1 - p : p;
}

function greeks(spot, strike, years, iv, call) {
  if (!(spot > 0) || !(strike > 0) || !(years > 0) || !(iv > 0)) return null;
  const sqrtT = Math.sqrt(years);
  const d1 = (Math.log(spot / strike) + (0.01 + (iv * iv) / 2) * years) / (iv * sqrtT);
  const d2 = d1 - iv * sqrtT;
  const pdf = Math.exp((-d1 * d1) / 2) / Math.sqrt(2 * Math.PI);
  const delta = call ? normCdf(d1) : normCdf(d1) - 1;
  const gamma = pdf / (spot * iv * sqrtT);
  const vega = (spot * pdf * sqrtT) / 100;
  const thetaCall = (-(spot * pdf * iv) / (2 * sqrtT) - 0.01 * strike * Math.exp(-0.01 * years) * normCdf(d2)) / 365;
  const thetaPut = (-(spot * pdf * iv) / (2 * sqrtT) + 0.01 * strike * Math.exp(-0.01 * years) * normCdf(-d2)) / 365;
  return { delta, gamma, theta: call ? thetaCall : thetaPut, vega };
}

function styleOf(dte) {
  if (dte == null) return "unread";
  if (dte <= 0) return "0DTE";
  if (dte <= 8) return "Weekly";
  return "Monthly";
}

function nyCloseMs(isoDate) {
  for (const offset of ["-04:00", "-05:00"]) {
    const ms = Date.parse(`${isoDate}T16:00:00${offset}`);
    if (!Number.isFinite(ms)) continue;
    const local = nyParts(ms);
    if (local.day === isoDate && local.hour === 16 && local.minute === 0) return ms;
  }
  return null;
}

function yearsUntil(expUnix, expirationIso) {
  if (expUnix) {
    const years = (expUnix * 1000 - Date.now()) / (365.25 * 24 * 3600 * 1000);
    if (years > 0) return years;
  }
  const close = expirationIso ? nyCloseMs(expirationIso) : null;
  if (close == null) return null;
  const years = (close - Date.now()) / (365.25 * 24 * 3600 * 1000);
  return years > 0 ? years : null;
}

const DERIBIT_MONTH = { JAN: 0, FEB: 1, MAR: 2, APR: 3, MAY: 4, JUN: 5, JUL: 6, AUG: 7, SEP: 8, OCT: 9, NOV: 10, DEC: 11 };

function deribitExpiryMs(label) {
  const match = /^(\d{1,2})([A-Z]{3})(\d{2})$/.exec(String(label || ""));
  if (!match || DERIBIT_MONTH[match[2]] == null) return null;
  return Date.UTC(2000 + Number(match[3]), DERIBIT_MONTH[match[2]], Number(match[1]), 8, 0, 0);
}

async function yahooOptions(url, cookie) {
  const response = await fetch(url, { headers: { ...UA, Cookie: cookie } });
  const text = await response.text();
  if (!response.ok) throw new Error(`Option chain HTTP ${response.status}`);
  return JSON.parse(text);
}

async function yahooChain(symbol) {
  const auth = await yahooCrumb();
  const url =
    "https://query2.finance.yahoo.com/v7/finance/options/" +
    encodeURIComponent(symbol) +
    `?crumb=${encodeURIComponent(auth.crumb)}`;
  const payload = await yahooOptions(url, auth.cookie);
  const result = payload?.optionChain?.result?.[0];
  const spot = num(result?.quote?.regularMarketPrice);
  const expirations = result?.expirationDates || [];
  if (!result || !(spot > 0) || !expirations.length) throw new Error("Option chain unread");
  const contracts = [];
  const chosen = expirations.slice(0, 4);
  for (const expiry of chosen) {
    const page =
      expiry === expirations[0]
        ? result
        : (await yahooOptions(url + `&date=${expiry}`, auth.cookie))?.optionChain?.result?.[0];
    const block = page?.options?.[0];
    if (!block) continue;
    for (const side of ["calls", "puts"]) {
      for (const row of block[side] || []) {
        const strike = num(row.strike);
        const bid = num(row.bid);
        const ask = num(row.ask);
        const iv = num(row.impliedVolatility);
        const exp = num(row.expiration);
        const expiration = exp ? new Date(exp * 1000).toISOString().slice(0, 10) : "";
        const years = yearsUntil(exp, expiration);
        const sameDay = expiration === nyParts(Date.now()).day;
        const dte = years == null ? null : sameDay ? 0 : Math.max(0, Math.round(years * 365.25));
        const computed = greeks(spot, strike, years, iv, side === "calls");
        contracts.push({
          symbol: row.contractSymbol || "",
          right: side === "calls" ? "CALL" : "PUT",
          strike,
          bid,
          ask,
          mid: bid != null && ask != null ? (bid + ask) / 2 : null,
          iv: iv == null ? null : iv * 100,
          openInterest: num(row.openInterest),
          volume: num(row.volume),
          expiration,
          dte,
          style: styleOf(dte),
          multiplier: 100,
          delta: computed?.delta ?? null,
          gamma: computed?.gamma ?? null,
          theta: computed?.theta ?? null,
          vega: computed?.vega ?? null,
          greeksSource: computed ? "Black-Scholes from the listed implied volatility" : "unread",
        });
      }
    }
  }
  if (!contracts.length) throw new Error("Option chain unread");
  return {
    ok: true,
    symbol,
    spot,
    source: "Yahoo Finance option chain",
    contracts,
  };
}

async function deribitChain(currency) {
  const payload = await getJson(
    `https://www.deribit.com/api/v2/public/get_book_summary_by_currency?currency=${currency}&kind=option`,
  );
  const rows = payload?.result || [];
  if (!rows.length) throw new Error(`${currency} option chain unread`);
  const spot = num(rows.find((row) => num(row.underlying_price) > 0)?.underlying_price);
  const contracts = rows.map((row) => {
    const parts = String(row.instrument_name || "").split("-");
    const strike = num(parts[2]);
    const right = parts[3] === "P" ? "PUT" : "CALL";
    const bidCoin = num(row.bid_price);
    const askCoin = num(row.ask_price);
    const under = num(row.underlying_price) || spot;
    const bid = bidCoin != null && under ? bidCoin * under : null;
    const ask = askCoin != null && under ? askCoin * under : null;
    const expiryLabel = parts[1] || "";
    const expiryMs = deribitExpiryMs(expiryLabel);
    const years = expiryMs ? (expiryMs - Date.now()) / (365.25 * 24 * 3600 * 1000) : null;
    const expiration = expiryMs ? new Date(expiryMs).toISOString().slice(0, 10) : expiryLabel;
    const sameDay = expiration === nyParts(Date.now()).day;
    const dte = years == null ? null : sameDay ? 0 : Math.max(0, Math.round(years * 365.25));
    const markIv = num(row.mark_iv);
    const computed = greeks(under || spot, strike, years, markIv == null ? null : markIv / 100, right === "CALL");
    return {
      symbol: row.instrument_name,
      right,
      strike,
      bid,
      ask,
      mid: bid != null && ask != null ? (bid + ask) / 2 : null,
      iv: markIv,
      openInterest: num(row.open_interest),
      volume: num(row.volume),
      expiration,
      dte,
      style: styleOf(dte),
      multiplier: 1,
      delta: computed?.delta ?? null,
      gamma: computed?.gamma ?? null,
      theta: computed?.theta ?? null,
      vega: computed?.vega ?? null,
      greeksSource: computed ? "Black-Scholes from the Deribit mark IV" : "unread",
      premiumUnit: "USD converted from the Deribit coin price",
    };
  });
  return {
    ok: true,
    symbol: currency,
    spot,
    source: "Deribit public option book",
    contracts,
  };
}

export async function loadChain(symbol) {
  const key = String(symbol || "").toUpperCase();
  if (key === "BTC" || key === "ETH") return deribitChain(key);
  if (key === "SOL") {
    return {
      ok: false,
      symbol: key,
      spot: null,
      source: "Deribit public option book",
      contracts: [],
      detail: "SOL option chain unread. The public book returned no listed contracts.",
    };
  }
  try {
    return await yahooChain(key);
  } catch (error) {
    return {
      ok: false,
      symbol: key,
      spot: null,
      source: "Yahoo Finance option chain",
      contracts: [],
      detail: error instanceof Error ? error.message : "Option chain unread",
    };
  }
}

async function readBroker(provider) {
  const blank = (error) => ({
    provider,
    connected: false,
    equity: null,
    buyingPower: null,
    cash: null,
    daytradeCount: null,
    optionsLevel: null,
    error,
    liveLocked: true,
  });
  try {
    if (provider === "alpaca") {
      const key = process.env.ALPACA_API_KEY || "";
      const secret = process.env.ALPACA_API_SECRET || "";
      if (!key || !secret) return blank("Alpaca keys are not set. Paper sandbox stays in use.");
      const base = process.env.ALPACA_BASE_URL || "https://paper-api.alpaca.markets";
      const response = await fetch(base.replace(/\/$/, "") + "/v2/account", {
        headers: { "APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret },
      });
      if (!response.ok) return blank(`Alpaca account HTTP ${response.status}`);
      const row = await response.json();
      return {
        provider,
        connected: true,
        equity: num(row.equity),
        buyingPower: num(row.buying_power),
        cash: num(row.cash),
        daytradeCount: num(row.daytrade_count),
        optionsLevel: row.options_approved_level ?? row.options_trading_level ?? null,
        error: "",
        liveLocked: true,
      };
    }
    if (provider === "ibkr") {
      const gateway = (process.env.IBKR_GATEWAY_URL || "").replace(/\/$/, "");
      if (!gateway) return blank("IBKR gateway URL is not set. Paper sandbox stays in use.");
      const accounts = await getJson(gateway + "/v1/api/portfolio/accounts");
      const id = Array.isArray(accounts) ? accounts[0]?.accountId || accounts[0]?.id : "";
      if (!id) return blank("IBKR account unread");
      let summary;
      try {
        summary = await getJson(gateway + `/v1/api/iserver/account/${encodeURIComponent(id)}/summary`);
      } catch {
        summary = await getJson(gateway + `/v1/api/portfolio/${encodeURIComponent(id)}/summary`);
      }
      const equity = num(summary?.netliquidation?.amount ?? summary?.netliquidation);
      const buying = num(summary?.availablefunds?.amount ?? summary?.availablefunds);
      return {
        provider,
        connected: equity != null,
        equity,
        buyingPower: buying,
        cash: buying,
        daytradeCount: null,
        optionsLevel: null,
        error: equity == null ? "IBKR balance unread" : "",
        liveLocked: true,
      };
    }
    if (provider === "tradier") {
      const token = process.env.TRADIER_TOKEN || "";
      const account = process.env.TRADIER_ACCOUNT_ID || "";
      if (!token || !account) return blank("Tradier token or account is not set. Paper sandbox stays in use.");
      const response = await fetch(`https://api.tradier.com/v1/accounts/${encodeURIComponent(account)}/balances`, {
        headers: { Authorization: `Bearer ${token}`, Accept: "application/json" },
      });
      if (!response.ok) return blank(`Tradier balances HTTP ${response.status}`);
      const row = (await response.json())?.balances || {};
      return {
        provider,
        connected: true,
        equity: num(row.total_equity),
        buyingPower: num(row.option_buying_power ?? row.buying_power),
        cash: num(row.total_cash),
        daytradeCount: null,
        optionsLevel: null,
        error: "",
        liveLocked: true,
      };
    }
    if (provider === "coinbase") {
      const token = process.env.COINBASE_API_KEY || "";
      if (!token) return blank("Coinbase key is not set. Paper sandbox stays in use.");
      const response = await fetch("https://api.coinbase.com/api/v3/brokerage/accounts", {
        headers: { Authorization: `Bearer ${token}`, Accept: "application/json" },
      });
      if (!response.ok) return blank(`Coinbase accounts HTTP ${response.status}`);
      const rows = (await response.json())?.accounts || [];
      let cash = 0;
      let total = 0;
      let seen = false;
      let sawTotal = false;
      for (const row of rows) {
        const available = num(row?.available_balance?.value);
        const balance = num(row?.total_balance?.value ?? row?.hold?.value);
        const currency = String(row?.available_balance?.currency || row?.total_balance?.currency || "").toUpperCase();
        if (currency !== "USD") continue;
        if (available != null) {
          cash += available;
          seen = true;
        }
        if (balance != null) {
          total += balance;
          sawTotal = true;
        }
      }
      return {
        provider,
        connected: seen || sawTotal,
        equity: sawTotal ? total : seen ? cash : null,
        buyingPower: seen ? cash : sawTotal ? total : null,
        cash: seen ? cash : null,
        daytradeCount: null,
        optionsLevel: null,
        error: seen ? "" : "Coinbase USD balance unread",
        liveLocked: true,
      };
    }
    return blank("Unknown broker");
  } catch (error) {
    return blank(error instanceof Error ? error.message : "Broker balance unread");
  }
}

export async function handleApi(req, res) {
  const url = new URL(req.url || "/", "http://127.0.0.1");
  const send = (code, body) => {
    res.statusCode = code;
    res.setHeader("Content-Type", "application/json");
    res.end(JSON.stringify(body));
  };
  try {
    if (url.pathname === "/api/chart") {
      send(200, await loadChart(url.searchParams.get("symbol") || "SPY", url.searchParams.get("frame") || "30m"));
      return true;
    }
    if (url.pathname === "/api/options") {
      send(200, await loadChain(url.searchParams.get("symbol") || "SPY"));
      return true;
    }
    if (url.pathname === "/api/broker") {
      send(200, await readBroker(url.searchParams.get("provider") || "paper"));
      return true;
    }
    if (url.pathname === "/api/live-order") {
      send(423, { ok: false, liveLocked: true, detail: "Live stays locked. Orders stay on the paper sandbox." });
      return true;
    }
  } catch (error) {
    send(502, { ok: false, detail: error instanceof Error ? error.message : "Market data unread" });
    return true;
  }
  return false;
}
