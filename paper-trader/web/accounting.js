/* Paper accounting shared by every page. Mirrors paper_trader/accounting.py and instruments.py.
   Cash products are fully funded 1x. Futures are whole contracts with a multiplier and margin.
   Fills made before contract accounting stay on the old fractional 1x books ("legacy"). */
(function (root) {
  "use strict";

  // [tick, multiplier, margin fraction, fee per contract]. Same rows as instruments.py (checked by a test).
  const FUTURES = /*FUTURES*/{"ES":[0.25,50.0,0.06,2.5],"NQ":[0.25,20.0,0.06,2.5],"YM":[1.0,5.0,0.06,2.5],"RTY":[0.1,50.0,0.07,2.5],"MES":[0.25,5.0,0.06,0.75],"MNQ":[0.25,2.0,0.06,0.75],"MYM":[1.0,0.5,0.06,0.75],"M2K":[0.1,5.0,0.07,0.75],"CL":[0.01,1000.0,0.09,2.5],"MCL":[0.01,100.0,0.09,0.75],"NG":[0.001,10000.0,0.12,2.5],"GC":[0.1,100.0,0.06,2.5],"MGC":[0.1,10.0,0.06,0.75],"SI":[0.005,5000.0,0.1,2.5],"HG":[0.0005,25000.0,0.07,2.5],"ZB":[0.03125,1000.0,0.03,2.5],"ZN":[0.015625,1000.0,0.02,2.5],"ZF":[0.0078125,1000.0,0.015,2.5],"ZT":[0.00390625,2000.0,0.01,2.5],"6E":[5e-05,125000.0,0.03,2.5],"6J":[5e-07,12500000.0,0.03,2.5],"6B":[0.0001,62500.0,0.03,2.5],"6A":[0.0001,100000.0,0.03,2.5],"6C":[5e-05,100000.0,0.03,2.5],"ZC":[0.25,50.0,0.05,2.5],"ZS":[0.25,50.0,0.05,2.5],"ZW":[0.25,50.0,0.06,2.5],"LE":[0.025,400.0,0.05,2.5],"HE":[0.025,400.0,0.05,2.5]}/*END*/;
  const FUTURE_DEFAULT = [0.01, 1.0, 0.07, 2.5];
  const THIN_QUOTE_AGE_S = 1800;
  const DELAYED_QUOTE_AGE_S = 1200;
  const CRYPTO_QUOTE_AGE_S = 300;

  function root_(symbol) {
    const name = String(symbol || "").trim().toUpperCase();
    return name.endsWith("=F") ? name.slice(0, -2) : name;
  }

  function specFor(symbol, category) {
    const name = root_(symbol);
    const kind = String(category || "").toLowerCase();
    const isFuture = kind === "future" || (kind !== "stock" && kind !== "etf" && kind !== "crypto" && Object.prototype.hasOwnProperty.call(FUTURES, name));
    if (isFuture) {
      const row = FUTURES[name] || FUTURE_DEFAULT;
      return { symbol: name, contract: true, accounting: "contract", tick: row[0], multiplier: row[1], marginPct: row[2], feePerContract: row[3], qtyStep: 1, maxQuoteAgeS: DELAYED_QUOTE_AGE_S };
    }
    const crypto = kind === "crypto" || name.endsWith("-USD");
    return { symbol: name, contract: false, accounting: "cash", tick: 0.01, multiplier: 1, marginPct: 1, feePerContract: 0, qtyStep: crypto ? 1e-6 : 1e-4, maxQuoteAgeS: crypto ? CRYPTO_QUOTE_AGE_S : THIN_QUOTE_AGE_S };
  }

  /** The books a position is accounted under: pre-contract positions stay fractional 1x. */
  function bookSpec(symbol, category, accounting) {
    const spec = specFor(symbol, category);
    if (spec.contract && accounting !== "contract") {
      return { ...spec, contract: false, accounting: "cash", multiplier: 1, marginPct: 1, feePerContract: 0, qtyStep: 1e-4 };
    }
    return spec;
  }

  /** Spec as the desk sent it in payload.instrument (authoritative), else derived from the symbol. */
  function fromPayload(paper) {
    const inst = paper && paper.instrument;
    if (inst && Number(inst.multiplier) > 0) {
      const contract = Boolean(inst.contract) && inst.accounting === "contract";
      return {
        symbol: inst.symbol,
        contract,
        accounting: contract ? "contract" : "cash",
        tick: Number(inst.tick_size) || 0.01,
        multiplier: contract ? Number(inst.multiplier) : 1,
        marginPct: contract ? Number(inst.margin_pct) || 1 : 1,
        feePerContract: contract ? Number(inst.fee_per_contract) || 0 : 0,
        qtyStep: Number(inst.qty_step) || 1e-4,
        maxQuoteAgeS: Number(inst.max_quote_age_s) || THIN_QUOTE_AGE_S,
      };
    }
    return bookSpec(paper && paper.symbol, "", paper && paper.accounting);
  }

  function unrealized(shares, entry, last, spec) {
    if (!(shares > 0) || !(entry > 0) || !(last > 0)) return 0;
    return shares * spec.multiplier * (last - entry);
  }

  function markEquity(cash, shares, entry, last, spec) {
    if (!(shares > 0) || !(last > 0)) return cash;
    if (spec.contract) return cash + unrealized(shares, entry, last, spec);
    return cash + shares * last;
  }

  function feeFor(qty, price, spec, feeBps) {
    if (spec.feePerContract > 0) return qty * spec.feePerContract;
    return qty * price * spec.multiplier * (Number(feeBps) || 0) / 10000;
  }

  function marginRequired(price, qty, spec) {
    return price * qty * spec.multiplier * (spec.contract ? spec.marginPct : 1);
  }

  /** Largest buy the account can open: whole contracts on margin, or a fractional fully funded amount. */
  function affordableQty(cash, price, spec, feeBps) {
    if (!(cash > 0) || !(price > 0)) return 0;
    if (spec.contract) {
      const each = price * spec.multiplier * spec.marginPct + spec.feePerContract;
      return each > 0 ? Math.floor(cash / each + 1e-9) : 0;
    }
    return cash / (price * (1 + (Number(feeBps) || 0) / 10000));
  }

  function roundTick(price, spec, mode) {
    const tick = spec.tick;
    if (!(tick > 0)) return price;
    const steps = price / tick;
    const rounded = mode === "up" ? Math.ceil(steps - 1e-9) : mode === "down" ? Math.floor(steps + 1e-9) : Math.round(steps);
    return Number((rounded * tick).toPrecision(12));
  }

  /** Peak-to-trough fraction (0..1) of a list of equity values. Same rule as accounting.drawdown. */
  function drawdown(curve) {
    let peak = 0;
    let worst = 0;
    (curve || []).forEach((value) => {
      const v = Number(value);
      if (!Number.isFinite(v)) return;
      if (v > peak) peak = v;
      if (peak > 0) worst = Math.max(worst, (peak - v) / peak);
    });
    return worst;
  }

  function drawdownFromPeak(peak, equity) {
    return peak > 0 && equity < peak ? (peak - equity) / peak : 0;
  }

  /** Quote freshness against the product's own limit and only while its session is open. */
  function quoteVerdict(status, asOfSec, nowMs) {
    if (!status) return { state: "unknown", text: "Quote age unknown" };
    if (status.open === false) {
      const next = status.next_open ? " · opens " + String(status.next_open).replace("T", " ").replace(":00Z", "Z") : "";
      return { state: "closed", text: (status.session || "Market") + " closed" + next };
    }
    const asOf = Number(asOfSec) > 0 ? Number(asOfSec) : Number(status.as_of) || 0;
    if (!(asOf > 0)) return { state: "unknown", text: "Quote age unknown" };
    const ageS = Math.max(0, (nowMs === undefined ? Date.now() : nowMs) / 1000 - asOf);
    const limit = Number(status.limit_s) > 0 ? Number(status.limit_s) : THIN_QUOTE_AGE_S;
    const minutes = Math.floor(ageS / 60);
    const text = "Quote " + (ageS < 90 ? Math.round(ageS) + "s" : minutes + "m") + " old · limit " + Math.round(limit / 60) + "m";
    if (ageS > limit) return { state: "stale", text };
    if (ageS > limit * 0.6) return { state: "aging", text };
    return { state: "fresh", text };
  }

  function instrumentText(spec, legacy) {
    if (!spec) return "";
    if (spec.contract) return spec.symbol + " · ×" + spec.multiplier + " · tick " + spec.tick + " · whole contracts";
    return legacy ? spec.symbol + " · legacy fractional" : spec.symbol + " · 1x cash";
  }

  /** Everything the book status strip shows, as plain data. */
  function chips(paper, nowMs) {
    if (!paper) return [];
    const spec = fromPayload(paper);
    const out = [];
    const status = paper.quote_status;
    if (status) {
      const verdict = quoteVerdict(status, status.as_of, nowMs);
      const tone = verdict.state === "stale" ? "bad" : verdict.state === "aging" ? "warn" : verdict.state === "fresh" ? "ok" : "mute";
      out.push({ id: "session", text: (status.session || "") + (status.open ? " open" : " closed"), tone: status.open ? "ok" : "mute", title: status.reason || "" });
      out.push({ id: "quote", text: verdict.text, tone, title: "Judged against this product's own limit, only while its session is open." });
    }
    if (paper.instrument) {
      out.push({ id: "instrument", text: instrumentText(spec, Boolean(paper.legacy_fractional) && !spec.contract), tone: "mute", title: "Tick, multiplier and lot rules for new orders." });
    }
    if (paper.legacy_fractional) {
      out.push({ id: "legacy", text: "Legacy entries kept as recorded", tone: "mute", title: "Earlier fractional futures fills are preserved exactly. New orders use whole contracts." });
    }
    const equity = Number(paper.equity);
    if (Number.isFinite(paper.max_drawdown_pct)) {
      out.push({ id: "drawdown", text: "Drawdown " + Number(paper.max_drawdown_pct).toFixed(1) + "%", tone: paper.max_drawdown_pct >= 8 ? "warn" : "mute", title: "Peak to trough of the equity curve. Equity " + (Number.isFinite(equity) ? equity.toFixed(2) : "") });
    }
    if (paper.integrity && paper.integrity.status === "drift") {
      out.push({ id: "integrity", text: "Book drift", tone: "bad", title: "Journal and order book disagree by " + Number(paper.integrity.share_gap || 0) + " shares / $" + Number(paper.integrity.cash_gap || 0).toFixed(2) });
    }
    const recon = paper.broker_reconcile;
    if (recon) {
      const text = recon.status === "ok" ? "Broker check ok" : recon.status === "breaks" ? "Broker breaks " + (recon.breaks || []).length : "Broker check · dry run";
      out.push({ id: "reconcile", text, tone: recon.status === "breaks" ? "bad" : "mute", title: "Read-only comparison. Live trading stays locked." });
    }
    return out;
  }

  root.PaperAccounting = {
    FUTURES, specFor, bookSpec, fromPayload, unrealized, markEquity, feeFor, marginRequired, affordableQty,
    roundTick, drawdown, drawdownFromPeak, quoteVerdict, instrumentText, chips,
  };
})(typeof globalThis !== "undefined" ? globalThis : this);
