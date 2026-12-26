import { useEffect, useMemo, useRef, useState } from "react";
import { Chart } from "./Chart";
import type { BrokerName, ChainPayload, ChartPayload, Contract, HealthId, Position } from "./types";
import { readCarter } from "./services/indicators";
import { fetchChain, fetchChart } from "./services/marketData";
import { ensurePaperBalance, markStartOfDay, readPaperBalance, readStartOfDay, savePaperBalance, syncBalance } from "./services/brokerAdapters";
import { aPlusReady, dailyBreaker, liquidityOk, sizeContracts } from "./services/riskEngine";
import { flattenPaper, loadAudit, loadPositions, loadWorking, managePaperExits, matchWorkingOrders, routeOrder, routeSpot, writeAudit } from "./services/executionRouter";
import { runVerification, type CheckResult } from "./services/verification";

const WATCH = {
  "Index ETFs": ["SPY", "QQQ", "IWM", "DIA"],
  "Mega-cap tech": ["NVDA", "AAPL", "MSFT", "TSLA", "AMZN", "META", "GOOGL", "AMD"],
  "Crypto and crypto ETFs": ["BTC", "ETH", "SOL", "IBIT", "ETHA", "BITO", "MSTR", "COIN"],
};

const CARTER_FRAMES = [
  ["5m", "Intraday scalping and 9/18 EMA cross"],
  ["30m", "Core intraday favorite. Stacked EMAs and Squeeze"],
  ["39m", "10 equal bars per 390 minute US session"],
  ["78m", "5 equal bars per 390 minute US session"],
  ["195m", "2 equal bars per 390 minute US session. Half-day favorite"],
  ["1D", "Primary swing and trend favorite"],
  ["1W", "Higher-timeframe macro trend"],
] as const;

const STANDARD_FRAMES = ["1m", "5m", "15m", "30m", "1h", "4h", "1D", "1W", "1M", "1Q"] as const;
const ALIGN_FRAMES = ["5m", "30m", "78m", "195m", "1D", "1W"] as const;

const HEALTH: Array<[HealthId, string]> = [
  ["broker", "Broker balance"],
  ["risk", "Max risk"],
  ["aplus", "A+ gate"],
  ["breaker", "Daily breaker"],
  ["timeframe", "Timeframes and zoom"],
  ["carter", "Carter engine"],
  ["chains", "Option chains"],
  ["router", "Order router"],
];

function money(value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return "unread";
  return value.toLocaleString(undefined, { maximumFractionDigits: 2 });
}

export default function App() {
  const [symbol, setSymbol] = useState("SPY");
  const [frame, setFrame] = useState("30m");
  const [chart, setChart] = useState<ChartPayload | null>(null);
  const [chartError, setChartError] = useState("Loading chart…");
  const [chain, setChain] = useState<ChainPayload | null>(null);
  const [right, setRight] = useState<"CALL" | "PUT">("CALL");
  const [style, setStyle] = useState("Weekly");
  const [visible, setVisible] = useState(80);
  const [offset, setOffset] = useState(0);
  const [paperInput, setPaperInput] = useState(() => String(ensurePaperBalance()));
  const [provider, setProvider] = useState<BrokerName>("paper");
  const [balanceNote, setBalanceNote] = useState("Paper sandbox starts at 25000 until you save a different balance.");
  const [equity, setEquity] = useState<number | null>(() => ensurePaperBalance());
  const [buyingPower, setBuyingPower] = useState<number | null>(() => ensurePaperBalance());
  const [book, setBook] = useState<"OPTIONS" | "SPOT">("OPTIONS");
  const [takeProfit, setTakeProfit] = useState(40);
  const [stopLoss, setStopLoss] = useState(25);
  const [trail, setTrail] = useState(15);
  const [riskPct, setRiskPct] = useState(2);
  const [heatPct, setHeatPct] = useState(6);
  const [dailyLossPct, setDailyLossPct] = useState(3);
  const [aPlusCeiling, setAPlusCeiling] = useState(4);
  const [aPlusOn, setAPlusOn] = useState(false);
  const [autoFlatten, setAutoFlatten] = useState(false);
  const [paused, setPaused] = useState(false);
  const [autoBot, setAutoBot] = useState(false);
  const [liveRequested, setLiveRequested] = useState(false);
  const [selected, setSelected] = useState<Contract | null>(null);
  const [qty, setQty] = useState(1);
  const [orderType, setOrderType] = useState<"Market" | "Limit" | "Stop-Loss" | "Trailing Stop %">("Market");
  const [limit, setLimit] = useState("");
  const [ticketNote, setTicketNote] = useState("Paper sandbox. Live stays locked.");
  const [positions, setPositions] = useState<Position[]>(() => loadPositions());
  const [audit, setAudit] = useState<string[]>(() => loadAudit());
  const [working, setWorking] = useState(() => loadWorking());
  const [align, setAlign] = useState<Record<string, { stack: string; squeeze: string }>>({});
  const [checks, setChecks] = useState<CheckResult[]>([]);
  const pinch = useRef<number | null>(null);
  const chartPane = useRef<HTMLDivElement | null>(null);
  const visibleRef = useRef(visible);

  useEffect(() => {
    visibleRef.current = visible;
  }, [visible]);

  useEffect(() => {
    const pane = chartPane.current;
    if (!pane) return;
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      const current = visibleRef.current;
      setVisible(Math.min(240, Math.max(20, current + (event.deltaY > 0 ? 8 : -8))));
    };
    pane.addEventListener("wheel", onWheel, { passive: false });
    return () => pane.removeEventListener("wheel", onWheel);
  }, []);

  const carter = useMemo(() => (chart?.bars.length ? readCarter(chart.bars) : null), [chart]);
  const zoomPct = Math.round((80 / visible) * 100);

  useEffect(() => {
    let cancelled = false;
    setChart(null);
    setChartError("Loading chart…");
    fetchChart(symbol, frame)
      .then((payload) => {
        if (cancelled) return;
        setChart(payload);
        setChartError("");
        setOffset(0);
      })
      .catch((error: unknown) => {
        if (!cancelled) setChartError(error instanceof Error ? error.message : "Chart unread");
      });
    fetchChain(symbol)
      .then((payload) => {
        if (!cancelled) setChain(payload);
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          setChain({
            ok: false,
            symbol,
            spot: null,
            source: "unread",
            contracts: [],
            detail: error instanceof Error ? error.message : "Option chain unread",
          });
        }
      });
    return () => {
      cancelled = true;
    };
  }, [symbol, frame]);

  useEffect(() => {
    const timer = window.setInterval(() => {
      fetchChart(symbol, frame)
        .then((payload) => {
          setChart(payload);
          setChartError("");
        })
        .catch(() => undefined);
      fetchChain(symbol)
        .then((payload) => setChain(payload))
        .catch(() => undefined);
    }, 30000);
    return () => window.clearInterval(timer);
  }, [symbol, frame]);

  useEffect(() => {
    let cancelled = false;
    Promise.all(
      ALIGN_FRAMES.map(async (item) => {
        try {
          const payload = await fetchChart(symbol, item);
          const read = readCarter(payload.bars);
          const direction = read.lastMomentum == null ? "UNREAD" : read.lastMomentum > 0 ? "UP" : read.lastMomentum < 0 ? "DOWN" : "FLAT";
          return [item, { stack: read.stack, squeeze: `${read.squeezeOn ? "SQUEEZE ON" : read.squeezeFired ? "SQUEEZE FIRED" : "OPEN"} ${direction}` }] as const;
        } catch {
          return [item, { stack: "UNREAD", squeeze: "UNREAD" }] as const;
        }
      }),
    ).then((rows) => {
      if (!cancelled) setAlign(Object.fromEntries(rows));
    });
    return () => {
      cancelled = true;
    };
  }, [symbol]);

  const settings = {
    balance: equity,
    buyingPower,
    riskPct,
    heatPct,
    dailyLossPct,
    aPlusCeiling,
    startOfDay: readStartOfDay(),
    equity,
  };
  const breaker = dailyBreaker(settings);
  const direction = carter?.stack === "RED" ? "RED" : "GREEN";
  const liquid = selected ? liquidityOk(selected) : false;
  const aPlus = aPlusReady({
    stack30: align["30m"]?.stack || "UNREAD",
    stack195: align["195m"]?.stack || "UNREAD",
    stackDaily: align["1D"]?.stack || "UNREAD",
    direction,
    squeezeFired: Boolean(carter?.squeezeFired),
    momentumRising: Boolean(carter?.momentumRising),
    breakerArmed: breaker.label === "GREEN / ARMED",
    liquid,
  });
  const sized = selected ? sizeContracts(selected, chain?.contracts || [], settings, aPlus && aPlusOn, positions) : null;

  useEffect(() => {
    if (breaker.tripped && autoFlatten) {
      const next = flattenPaper((contract, side) => {
        const row = chain?.contracts.find((item) => item.symbol === contract);
        return side === "short" ? row?.ask ?? null : row?.bid ?? null;
      });
      setPositions(next);
      setEquity(readPaperBalance());
      setTicketNote("Daily breaker flattened paper positions that had a real bid.");
    }
  }, [breaker.tripped, autoFlatten, chain]);

  useEffect(() => {
    if (!autoBot || paused || breaker.tripped || !chain?.ok || !carter) return;
    const want: "CALL" | "PUT" | null = carter.stack === "GREEN" && carter.squeezeFired && carter.momentumRising ? "CALL" : carter.stack === "RED" && carter.squeezeFired ? "PUT" : null;
    if (!want) return;
    const candidate = chain.contracts
      .filter((row) => row.right === want && row.delta != null && Math.abs(row.delta) >= 0.35 && Math.abs(row.delta) <= 0.5 && row.ask != null)
      .sort((a, b) => Math.abs(Math.abs(a.delta || 0) - 0.42) - Math.abs(Math.abs(b.delta || 0) - 0.42))[0];
    if (!candidate) return;
    if (positions.some((row) => row.contract === candidate.symbol)) return;
    const size = sizeContracts(candidate, chain.contracts, settings, aPlus && aPlusOn, positions);
    if (!size.ok) return;
    const stop = want === "CALL" ? carter.stopLong : carter.stopShort;
    const result = routeOrder(candidate, { side: "BUY_TO_OPEN", orderType: "Market", qty: size.contracts, limit: null, liveRequested: false }, stop);
    setTicketNote(`Auto-bot ${result.detail}`);
    setPositions(result.positions);
    setEquity(readPaperBalance());
    setAudit(loadAudit());
  }, [autoBot, paused, breaker.tripped, chain, carter, aPlus, aPlusOn, positions]);

  useEffect(() => {
    if (!chain?.ok) return;
    matchWorkingOrders(chain.contracts);
    setWorking(loadWorking());
    if (!autoBot || paused) {
      setPositions(loadPositions());
      setEquity(readPaperBalance());
      return;
    }
    const next = managePaperExits(chain.contracts, takeProfit, stopLoss, trail, chart?.price ?? null);
    setPositions(next);
    setEquity(readPaperBalance());
    setBuyingPower(readPaperBalance());
    setAudit(loadAudit());
  }, [autoBot, paused, chain, takeProfit, stopLoss, trail, chart]);

  useEffect(() => {
    const timer = window.setInterval(() => {
      const now = new Date();
      const ny = new Intl.DateTimeFormat("en-US", { timeZone: "America/New_York", hour: "2-digit", minute: "2-digit", hourCycle: "h23", weekday: "short" }).formatToParts(now);
      const hour = Number(ny.find((part) => part.type === "hour")?.value);
      const minute = Number(ny.find((part) => part.type === "minute")?.value);
      const weekday = ny.find((part) => part.type === "weekday")?.value;
      if (weekday === "Sat" || weekday === "Sun") return;
      if (hour < 15 || (hour === 15 && minute < 45)) return;
      const open = loadPositions().filter((row) => row.right !== "SPOT");
      if (!open.length || !chain) return;
      const zero = open.filter((position) => {
        const contract = chain.contracts.find((row) => row.symbol === position.contract);
        return contract?.dte === 0;
      });
      if (!zero.length) return;
      const kept = flattenPaper((contract, side) => {
        if (!zero.some((row) => row.contract === contract)) return null;
        const row = chain.contracts.find((item) => item.symbol === contract);
        return side === "short" ? row?.ask ?? null : row?.bid ?? null;
      });
      setPositions(kept);
      setEquity(readPaperBalance());
      setTicketNote("0DTE paper positions were closed at or after 3:45 PM ET when a bid was readable.");
    }, 30000);
    return () => window.clearInterval(timer);
  }, [chain]);

  const shown = (chain?.contracts || [])
    .filter((row) => row.right === right && (style === "All" || row.style === style || row.style === "unread"))
    .slice()
    .sort((a, b) => Math.abs((a.strike ?? 0) - (chain?.spot ?? 0)) - Math.abs((b.strike ?? 0) - (chain?.spot ?? 0)));

  async function syncNow() {
    const snap = await syncBalance(provider);
    setEquity(snap.equity);
    setBuyingPower(snap.buyingPower);
    setBalanceNote(snap.fallback ? snap.error : snap.connected ? `${snap.provider} balance synced. Live stays locked.` : snap.error);
  }

  function savePaper() {
    const value = Number(paperInput);
    if (!(value > 0)) {
      setBalanceNote("Enter a paper balance greater than zero.");
      return;
    }
    savePaperBalance(value);
    markStartOfDay(value);
    setEquity(value);
    setBuyingPower(value);
    setBalanceNote("Paper sandbox balance saved.");
  }

  function submit(side: "BUY_TO_OPEN" | "SELL_TO_CLOSE" | "SELL_TO_OPEN") {
    if (book === "SPOT") {
      if (side === "SELL_TO_OPEN") {
        setTicketNote("Share short sales stay blocked on this paper desk.");
        return;
      }
      if (paused && side === "BUY_TO_OPEN") {
        setTicketNote("Auto and new buys are paused.");
        return;
      }
      const result = routeSpot(symbol, chart?.price ?? null, { side, qty, liveRequested }, carter?.stopLong ?? null);
      setTicketNote(result.detail);
      setPositions(result.positions);
      setEquity(readPaperBalance());
      setBuyingPower(readPaperBalance());
      setAudit(loadAudit());
      return;
    }
    if (!selected) {
      setTicketNote("Select a contract with a real bid and ask.");
      return;
    }
    if (liveRequested) {
      const result = routeOrder(selected, { side, orderType, qty, limit: limit ? Number(limit) : null, liveRequested }, null);
      setTicketNote(result.detail);
      setAudit(loadAudit());
      return;
    }
    if (breaker.tripped && side === "BUY_TO_OPEN") {
      setTicketNote("Daily drawdown circuit breaker halted new buy-to-open orders.");
      return;
    }
    if (side === "BUY_TO_OPEN") {
      const size = sizeContracts(selected, chain?.contracts || [], settings, aPlus && aPlusOn, positions);
      if (!size.ok || qty > size.contracts) {
        setTicketNote(size.ok ? `Quantity ${qty} is above the max-risk size of ${size.contracts}.` : size.reason);
        return;
      }
    }
    if (paused && side === "BUY_TO_OPEN") {
      setTicketNote("Auto and new buys are paused.");
      return;
    }
    const stop = selected.right === "CALL" ? carter?.stopLong ?? null : carter?.stopShort ?? null;
    const result = routeOrder(
      selected,
      { side, orderType, qty, limit: limit ? Number(limit) : null, liveRequested },
      stop,
    );
    setTicketNote(result.detail);
    setPositions(result.positions);
    setWorking(loadWorking());
    setEquity(readPaperBalance());
    setBuyingPower(readPaperBalance());
    setAudit(loadAudit());
  }

  async function verify() {
    const results = await runVerification(readPaperBalance());
    setChecks(results);
  }

  useEffect(() => {
    void verify();
  }, []);

  function zoomBy(next: number) {
    setVisible(Math.min(240, Math.max(20, next)));
  }

  return (
    <div className="min-h-screen bg-[#090c10] text-[#eef3f7]">
      <header className="border-b border-[#243140] px-4 py-3">
        <div className="flex flex-wrap items-center gap-3">
          <div>
            <p className="text-[11px] tracking-[0.14em] text-[#8ea0b0]">PAPER TERMINAL</p>
            <h1 className="text-xl font-semibold">Options and multi-timeframe desk</h1>
          </div>
          <p className="text-sm text-[#93a0ae]">{symbol} {chart ? money(chart.price) : "unread"} · {chart?.source || chartError}</p>
          <button className="ml-auto rounded border border-[#6a3038] bg-[#241418] px-3 py-2 text-sm text-[#f0c2c8]" onClick={() => { setPaused(true); setAutoBot(false); writeAudit("Emergency pause"); }}>
            Emergency pause all auto-trading
          </button>
        </div>
        <div className="mt-3 flex flex-wrap gap-2">
          {HEALTH.map(([id, label]) => {
            const hit = checks.find((row) => row.id === id);
            const tone = !hit ? "border-[#2c3a4a] text-[#93a0ae]" : hit.ok ? "border-[#1a5c3d] text-[#3ddc97]" : "border-[#6a2430] text-[#ff6b7a]";
            return <span key={id} className={`rounded-full border px-2 py-1 text-xs ${tone}`}>{label}</span>;
          })}
          <button className="rounded bg-[#182230] px-3 py-1 text-xs" onClick={() => void verify()}>Run end-to-end verification test</button>
        </div>
        {checks.length > 0 && (
          <>
            <p className="mt-2 text-xs text-[#c5d0db] md:hidden">{checks.filter((row) => row.ok).length} of {checks.length} checks green</p>
            <ul className="mt-2 hidden gap-1 text-xs text-[#c5d0db] md:grid md:grid-cols-2">
              {checks.map((row) => <li key={row.id}>{row.ok ? "GREEN" : "RED"} · {row.detail}</li>)}
            </ul>
          </>
        )}
      </header>

      <main className="grid gap-3 p-3 lg:grid-cols-[200px_minmax(0,1fr)] xl:grid-cols-[220px_minmax(0,1fr)_340px]">
        <aside className="order-2 rounded-lg border border-[#2a3644] bg-[#10161d] p-3 lg:order-1">
          <h2 className="text-sm font-semibold">Watchlist</h2>
          {Object.entries(WATCH).map(([group, names]) => (
            <div key={group} className="mt-3">
              <p className="text-[11px] uppercase tracking-wide text-[#8ea0b0]">{group}</p>
              <div className="mt-1 flex flex-wrap gap-1">
                {names.map((name) => (
                  <button key={name} className={`rounded px-2 py-1 text-xs ${symbol === name ? "bg-[#1c3a2c] text-[#d7f5e4]" : "bg-[#161e28]"}`} onClick={() => setSymbol(name)}>
                    {name}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </aside>

        <section className="order-1 min-w-0 rounded-lg border border-[#2a3644] bg-[#10161d] lg:order-2">
          <div className="sticky top-0 z-10 border-b border-[#243140] bg-[#0d1218] p-3">
            <div className="flex flex-wrap items-center gap-2">
              <p className="text-[11px] uppercase tracking-wide text-[#8ea0b0]">John Carter timeframes</p>
              <span className="ml-auto flex flex-wrap gap-1">
                <button className="rounded bg-[#182230] px-2 py-1 text-xs" onClick={() => zoomBy(visible - 10)}>Zoom In (+)</button>
                <button className="rounded bg-[#182230] px-2 py-1 text-xs" onClick={() => zoomBy(visible + 10)}>Zoom Out (-)</button>
                <button className="rounded bg-[#182230] px-2 py-1 text-xs" onClick={() => { setVisible(80); setOffset(0); }}>Reset Zoom (100%)</button>
              </span>
            </div>
            <div className="mt-1 flex flex-wrap gap-1">
              {CARTER_FRAMES.map(([id, tip]) => (
                <button key={id} title={tip} className={`rounded-full px-2 py-1 text-xs ${frame === id ? "bg-[#e7eef4] text-[#0b1016]" : "bg-[#161e28]"}`} onClick={() => setFrame(id)}>
                  {id}{id === "30m" || id === "195m" || id === "1D" ? " ★" : ""}
                </button>
              ))}
            </div>
            <p className="mt-2 text-[11px] uppercase tracking-wide text-[#8ea0b0]">Original timeframes</p>
            <div className="mt-1 flex flex-wrap items-center gap-1">
              {STANDARD_FRAMES.map((id) => (
                <button key={id} className={`rounded-full px-2 py-1 text-xs ${frame === id ? "bg-[#e7eef4] text-[#0b1016]" : "bg-[#161e28]"}`} onClick={() => setFrame(id)}>
                  {id === "1h" ? "1H (60m)" : id === "1D" ? "1D (Daily)" : id === "1W" ? "1W (Weekly)" : id === "1M" ? "1M (Monthly)" : id === "1Q" ? "1Q (Quarterly)" : id}
                </button>
              ))}
            </div>
            <p className="mt-2 text-xs text-[#c5d0db]">Zoom: {zoomPct}% • {visible} Bars</p>
          </div>
          <div
            ref={chartPane}
            className="p-2"
            onTouchStart={(event) => {
              if (event.touches.length === 2) {
                const dx = event.touches[0].clientX - event.touches[1].clientX;
                const dy = event.touches[0].clientY - event.touches[1].clientY;
                pinch.current = Math.hypot(dx, dy);
              }
            }}
            onTouchMove={(event) => {
              if (event.touches.length === 2 && pinch.current) {
                const dx = event.touches[0].clientX - event.touches[1].clientX;
                const dy = event.touches[0].clientY - event.touches[1].clientY;
                const dist = Math.hypot(dx, dy);
                if (dist - pinch.current > 12) zoomBy(visible - 6);
                if (pinch.current - dist > 12) zoomBy(visible + 6);
                pinch.current = dist;
              }
            }}
          >
            <div className="mb-2 flex flex-wrap items-center gap-2">
              <button className="rounded bg-[#182230] px-3 py-1 text-xs" onClick={() => zoomBy(visible - 10)}>Zoom in</button>
              <button className="rounded bg-[#182230] px-3 py-1 text-xs" onClick={() => zoomBy(visible + 10)}>Zoom out</button>
              <span className="text-xs text-[#93a0ae]">{visible} bars</span>
            </div>
            {chart && carter ? <Chart bars={chart.bars} carter={carter} visible={visible} offset={offset} frame={frame} symbol={symbol} /> : <p className="p-6 text-sm text-[#93a0ae]">{chartError}</p>}
            <div className="mt-2 flex gap-2">
              <button className="rounded bg-[#182230] px-2 py-1 text-xs" onClick={() => setOffset((value) => value + 10)}>Pan older</button>
              <button className="rounded bg-[#182230] px-2 py-1 text-xs" onClick={() => setOffset((value) => Math.max(0, value - 10))}>Pan newer</button>
            </div>
          </div>
          <div className="grid gap-2 border-t border-[#243140] p-3 md:grid-cols-3">
            <p className="text-sm">EMA stack <strong>{carter?.stack || "UNREAD"}</strong></p>
            <p className="text-sm">{carter?.squeezeOn ? "SQUEEZE ON" : carter?.squeezeFired ? "SQUEEZE FIRED" : "Squeeze open"} · momentum {carter?.lastMomentum?.toFixed(3) ?? "unread"}{frame === "5m" ? ` · 9/18 ${carter?.cross918 || "UNREAD"}` : ""}</p>
            <p className="text-sm">2 ATR stop long {money(carter?.stopLong)} · short {money(carter?.stopShort)}{chart && carter?.stopLong != null ? ` · long distance ${money(chart.price - carter.stopLong)}` : ""}</p>
          </div>
          <div className="flex flex-wrap gap-2 px-3 pb-3">
            {ALIGN_FRAMES.map((item) => (
              <span key={item} className="rounded border border-[#2c3a4a] px-2 py-1 text-xs">
                {item} · {align[item]?.stack || "…"} · {align[item]?.squeeze || "…"}
              </span>
            ))}
          </div>
          <section className="mx-3 mb-3 rounded-lg border border-[#243140] bg-[#0d1218] p-3">
            <div className="flex items-center gap-2">
              <h2 className="text-sm font-semibold">Options chain</h2>
              <button className={`rounded px-2 py-1 text-xs ${right === "CALL" ? "bg-[#1c3a2c]" : "bg-[#161e28]"}`} onClick={() => setRight("CALL")}>CALL</button>
              <button className={`rounded px-2 py-1 text-xs ${right === "PUT" ? "bg-[#3a1520]" : "bg-[#161e28]"}`} onClick={() => setRight("PUT")}>PUT</button>
            </div>
            <div className="mt-2 flex flex-wrap gap-1">
              {["0DTE", "Weekly", "Monthly", "All"].map((item) => (
                <button key={item} className={`rounded px-2 py-1 text-xs ${style === item ? "bg-[#e7eef4] text-[#0b1016]" : "bg-[#161e28]"}`} onClick={() => setStyle(item)}>{item}</button>
              ))}
            </div>
            <p className="mt-2 text-xs text-[#93a0ae]">{chain?.ok ? `${chain.source} · spot ${money(chain.spot)}` : chain?.detail || "Chain loading"}</p>
            <div className="mt-2 max-h-72 overflow-auto text-[11px]">
              <table className="w-full text-left md:min-w-[760px]">
                <thead><tr><th>Strike</th><th>Bid</th><th>Ask</th><th className="hidden sm:table-cell">Mid</th><th>IV</th><th className="hidden md:table-cell">OI</th><th className="hidden md:table-cell">Vol</th><th>Δ</th><th className="hidden lg:table-cell">Γ</th><th className="hidden lg:table-cell">Θ</th><th className="hidden lg:table-cell">Vega</th><th>Fit</th></tr></thead>
                <tbody>
                  {shown.slice(0, 48).map((row) => {
                    const fit = equity != null && row.ask != null ? row.ask * row.multiplier <= equity * (riskPct / 100) : false;
                    const moneyness = chain?.spot && row.strike != null ? (row.right === "CALL" ? (row.strike < chain.spot ? "ITM" : row.strike > chain.spot ? "OTM" : "ATM") : row.strike > chain.spot ? "ITM" : row.strike < chain.spot ? "OTM" : "ATM") : "";
                    return (
                      <tr key={row.symbol} className={`cursor-pointer ${selected?.symbol === row.symbol ? "bg-[#182230]" : ""}`} onClick={() => setSelected(row)}>
                        <td>{row.strike ?? "unread"} {moneyness}</td>
                        <td>{money(row.bid)}</td>
                        <td>{money(row.ask)}</td>
                        <td className="hidden sm:table-cell">{money(row.mid)}</td>
                        <td>{row.iv == null ? "unread" : row.iv.toFixed(1)}</td>
                        <td className="hidden md:table-cell">{money(row.openInterest)}</td>
                        <td className="hidden md:table-cell">{money(row.volume)}</td>
                        <td>{row.delta == null ? "unread" : row.delta.toFixed(2)}</td>
                        <td className="hidden lg:table-cell">{row.gamma == null ? "unread" : row.gamma.toFixed(4)}</td>
                        <td className="hidden lg:table-cell">{row.theta == null ? "unread" : row.theta.toFixed(3)}</td>
                        <td className="hidden lg:table-cell">{row.vega == null ? "unread" : row.vega.toFixed(3)}</td>
                        <td>{fit ? "Fits" : "Over"}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            {selected && (
              <p className="mt-2 text-xs text-[#c5d0db]">
                {selected.symbol} · mid {money(selected.mid)} · OI {money(selected.openInterest)} · vol {money(selected.volume)} · Γ {selected.gamma?.toFixed(4) ?? "unread"} · Θ {selected.theta?.toFixed(3) ?? "unread"} · Vega {selected.vega?.toFixed(3) ?? "unread"}
              </p>
            )}
            {sized && <p className="mt-1 text-xs">{sized.reason} Size {sized.contracts}. Closest fit {sized.closestOtm ? `${sized.closestOtm.strike} ${sized.closestOtm.right}` : "none"}.</p>}
          </section>

        </section>

        <aside className="order-3 space-y-3 lg:col-span-2 xl:col-span-1">
          <section className="rounded-lg border border-[#2a3644] bg-[#10161d] p-3">
            <h2 className="text-sm font-semibold">Balance and risk</h2>
            <label className="mt-2 block text-xs text-[#93a0ae]">Paper starting balance</label>
            <div className="mt-1 flex gap-2">
              <input className="w-full rounded border border-[#2c3a4a] bg-[#0b1016] px-2 py-1" value={paperInput} onChange={(event) => setPaperInput(event.target.value)} />
              <button className="rounded bg-[#182230] px-2 text-xs" onClick={savePaper}>Save</button>
            </div>
            <label className="mt-2 block text-xs text-[#93a0ae]">Broker sync</label>
            <div className="mt-1 flex gap-2">
              <select className="w-full rounded border border-[#2c3a4a] bg-[#0b1016] px-2 py-1" value={provider} onChange={(event) => setProvider(event.target.value as BrokerName)}>
                <option value="paper">Paper Sandbox</option>
                <option value="alpaca">Alpaca</option>
                <option value="ibkr">Interactive Brokers</option>
                <option value="tradier">Tradier</option>
                <option value="coinbase">Coinbase</option>
              </select>
              <button className="rounded bg-[#182230] px-2 text-xs" onClick={() => void syncNow()}>Sync Balance Now</button>
            </div>
            <p className="mt-2 text-xs text-[#c5d0db]">Equity {money(equity)} · Buying power {money(buyingPower)}</p>
            <p className="text-xs text-[#93a0ae]">{balanceNote}</p>
            <div className="mt-2 grid grid-cols-2 gap-2 text-xs">
              <label>Risk %<input className="mt-1 w-full rounded border border-[#2c3a4a] bg-[#0b1016] px-2 py-1" type="number" value={riskPct} onChange={(event) => setRiskPct(Number(event.target.value))} /></label>
              <label>Heat %<input className="mt-1 w-full rounded border border-[#2c3a4a] bg-[#0b1016] px-2 py-1" type="number" value={heatPct} onChange={(event) => setHeatPct(Number(event.target.value))} /></label>
              <label>Daily loss %<input className="mt-1 w-full rounded border border-[#2c3a4a] bg-[#0b1016] px-2 py-1" type="number" value={dailyLossPct} onChange={(event) => setDailyLossPct(Number(event.target.value))} /></label>
              <label>A+ ceiling %<input className="mt-1 w-full rounded border border-[#2c3a4a] bg-[#0b1016] px-2 py-1" type="number" value={aPlusCeiling} onChange={(event) => setAPlusCeiling(Math.min(5, Number(event.target.value)))} /></label>
            </div>
            <p className="mt-2 text-xs">Breaker {breaker.label}{breaker.lossPct == null ? "" : ` · ${breaker.lossPct.toFixed(2)}%`}</p>
            <label className="mt-1 flex items-center gap-2 text-xs"><input type="checkbox" checked={autoFlatten} onChange={(event) => setAutoFlatten(event.target.checked)} /> Auto-flatten open paper positions</label>
            <p className="mt-2 text-xs">{aPlus ? "A+ conditions met" : "LOCKED — CONDITIONS NOT MET"}</p>
            <button className="mt-1 rounded bg-[#182230] px-2 py-1 text-xs disabled:opacity-40" disabled={!aPlus} onClick={() => { setAPlusOn((value) => !value); writeAudit(`A+ override ${!aPlusOn ? "on" : "off"}`); setAudit(loadAudit()); }}>
              {aPlusOn ? "A+ override on" : "Activate A+ Perfect Setup Override"}
            </button>
          </section>

          <section className="rounded-lg border border-[#2a3644] bg-[#10161d] p-3">
            <h2 className="text-sm font-semibold">Ticket</h2>
            <div className="mt-2 flex gap-2 text-xs">
              <button className={`rounded px-2 py-1 ${book === "OPTIONS" ? "bg-[#e7eef4] text-[#0b1016]" : "bg-[#161e28]"}`} onClick={() => setBook("OPTIONS")}>OPTIONS</button>
              <button className={`rounded px-2 py-1 ${book === "SPOT" ? "bg-[#e7eef4] text-[#0b1016]" : "bg-[#161e28]"}`} onClick={() => setBook("SPOT")}>SPOT / SHARES</button>
            </div>
            <div className="mt-2 flex gap-2 text-xs">
              <button className={`rounded px-2 py-1 ${!autoBot ? "bg-[#e7eef4] text-[#0b1016]" : "bg-[#161e28]"}`} onClick={() => setAutoBot(false)}>MANUAL</button>
              <button className={`rounded px-2 py-1 ${autoBot ? "bg-[#e7eef4] text-[#0b1016]" : "bg-[#161e28]"}`} onClick={() => { setPaused(false); setAutoBot(true); }}>AUTO-BOT</button>
            </div>
            <div className="mt-2 grid grid-cols-3 gap-2 text-xs">
              <label>Take profit %<input className="mt-1 w-full rounded border border-[#2c3a4a] bg-[#0b1016] px-2 py-1" type="number" value={takeProfit} onChange={(event) => setTakeProfit(Number(event.target.value))} /></label>
              <label>Stop loss %<input className="mt-1 w-full rounded border border-[#2c3a4a] bg-[#0b1016] px-2 py-1" type="number" value={stopLoss} onChange={(event) => setStopLoss(Number(event.target.value))} /></label>
              <label>Trail %<input className="mt-1 w-full rounded border border-[#2c3a4a] bg-[#0b1016] px-2 py-1" type="number" value={trail} onChange={(event) => setTrail(Number(event.target.value))} /></label>
            </div>
            <div className="mt-2 grid grid-cols-2 gap-2 text-xs">
              <label>Qty<input className="mt-1 w-full rounded border border-[#2c3a4a] bg-[#0b1016] px-2 py-1" type="number" value={qty} onChange={(event) => setQty(Number(event.target.value))} /></label>
              <label>Type
                <select className="mt-1 w-full rounded border border-[#2c3a4a] bg-[#0b1016] px-2 py-1" value={orderType} onChange={(event) => setOrderType(event.target.value as typeof orderType)}>
                  <option>Market</option>
                  <option>Limit</option>
                  <option>Stop-Loss</option>
                  <option>Trailing Stop %</option>
                </select>
              </label>
            </div>
            <input className="mt-2 w-full rounded border border-[#2c3a4a] bg-[#0b1016] px-2 py-1 text-xs" placeholder="Limit or stop" value={limit} onChange={(event) => setLimit(event.target.value)} />
            <div className="mt-2 flex flex-wrap gap-1">
              <button className="rounded bg-[#1c3a2c] px-2 py-1 text-xs" onClick={() => submit("BUY_TO_OPEN")}>BUY TO OPEN</button>
              <button className="rounded bg-[#182230] px-2 py-1 text-xs" onClick={() => submit("SELL_TO_CLOSE")}>SELL TO CLOSE</button>
              <button className="rounded bg-[#3a1520] px-2 py-1 text-xs" onClick={() => submit("SELL_TO_OPEN")}>SELL TO OPEN</button>
            </div>
            <div className="mt-2 flex gap-2 text-xs">
              <button className="rounded bg-[#1c3a2c] px-2 py-1" onClick={() => setLiveRequested(false)}>PAPER SANDBOX</button>
              <button className="rounded bg-[#241418] px-2 py-1" onClick={() => { setLiveRequested(true); setTicketNote("Live stays locked. Orders stay on the paper sandbox."); }}>LIVE BROKER locked</button>
            </div>
            <p className="mt-2 text-xs text-[#c5d0db]">{ticketNote}</p>
            <p className="mt-2 text-xs text-[#93a0ae]">Working orders {working.length}</p>
            <ul className="mt-1 max-h-16 overflow-auto text-[11px] text-[#c5d0db]">
              {working.map((row) => <li key={row.id}>{row.ticket.orderType} {row.ticket.side} {row.contract.symbol}</li>)}
            </ul>
            <p className="mt-2 text-xs text-[#93a0ae]">Positions {positions.length}</p>
            <ul className="mt-1 max-h-20 overflow-auto text-[11px] text-[#c5d0db]">
              {positions.map((row) => <li key={row.id}>{row.qty} {row.contract} at {money(row.entry)}</li>)}
            </ul>
            <ul className="mt-1 max-h-24 overflow-auto text-[11px] text-[#93a0ae]">
              {audit.slice(0, 6).map((row) => <li key={row}>{row}</li>)}
            </ul>
          </section>
        </aside>
      </main>
    </div>
  );
}
