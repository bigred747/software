const params = new URLSearchParams(location.search);
const symbol = (params.get("symbol") || "BTC-USD").toUpperCase();
const crypto = /-(USD|USDT|USDC)$/.test(symbol);
const frameIds = ["1m", "5m", "15m", "30m", "39m", "78m", "195m", "1h", "4h", "1D", "1W", "1M", "1Q"];
let frameId = PaperFrames.frameById(params.get("frame") || "1D").id;
let cached = null;
let zoomStop = PaperFrames.DEFAULT_ZOOM;
let loadSeq = 0;
let inflight = null;
const store = new Map();

function title(text) {
  document.title = text;
  const node = document.getElementById("frame-title");
  if (node) node.textContent = text;
}

function say(text) {
  const note = document.getElementById("frame-note");
  if (note) note.textContent = text;
}

function describe(bars) {
  const parts = [];
  try {
    const tone = PaperFrames.mood(bars);
    if (tone && tone.score != null) parts.push(tone.label + " " + tone.score + ".");
    const fitted = PaperFrames.lesson(bars);
    if (fitted && fitted.rule) parts.push("Lesson: " + fitted.rule + ".");
    parts.push(PaperFrames.edgeLine(bars, crypto) + ".");
  } catch (error) {
    /* The chart still draws without the summary. */
  }
  return parts.join(" ");
}

function paint() {
  const canvas = document.getElementById("frame-chart");
  const view = PaperFrames.zoomBars(cached ? cached.bars : [], zoomStop);
  const label = document.getElementById("zoom-label");
  const inn = document.getElementById("zoom-in");
  const out = document.getElementById("zoom-out");
  if (label) label.textContent = cached ? view.size + " bars" : "";
  if (inn) inn.disabled = !cached || view.atMin;
  if (out) out.disabled = !cached || view.atMax;
  if (!cached) {
    const ctx = canvas.getContext("2d");
    if (ctx) ctx.clearRect(0, 0, canvas.width, canvas.height);
    return;
  }
  say(cached.note + " " + cached.summary + " Click any candle for its price box.");
  PaperFrames.draw(canvas, cached.bars, zoomStop, { crypto, symbol, frame: frameId, label: symbol + " · " + PaperFrames.frameById(frameId).label });
  PaperFrames.attachPick(canvas, paint, {});
}

function markSwitch() {
  document.querySelectorAll("#frame-switch button").forEach((button) => {
    const on = button.dataset.frame === frameId;
    button.classList.toggle("on", on);
    button.setAttribute("aria-pressed", on ? "true" : "false");
  });
}

async function main(force) {
  const frame = PaperFrames.frameById(frameId);
  const mine = ++loadSeq;
  if (inflight) inflight.abort();
  inflight = null;
  title(symbol + " · " + frame.label);
  markSwitch();
  const hit = store.get(frame.id);
  if (hit && !force) {
    cached = hit;
    paint();
    if (Date.now() - hit.at < 30000) return;
  } else if (!hit) {
    cached = null;
    paint();
    say("Loading " + frame.label + "…");
  }
  const control = new AbortController();
  inflight = control;
  const timer = setTimeout(() => control.abort(), 30000);
  try {
    const response = await fetch("/api/bars?symbol=" + encodeURIComponent(symbol) + "&frame=" + encodeURIComponent(frame.id), { cache: "no-store", signal: control.signal });
    const payload = await response.json().catch(() => ({}));
    if (mine !== loadSeq) return;
    if (!response.ok) throw new Error(payload.error || "The quote did not load");
    const bars = payload.bars || [];
    if (!bars.length) throw new Error("No market quote for " + symbol + " " + frame.id);
    const last = bars[bars.length - 1];
    const previous = bars.length > 1 ? bars[bars.length - 2] : last;
    const change = previous.close ? ((last.close - previous.close) / previous.close) * 100 : 0;
    const signed = (change >= 0 ? "+" : "") + change.toFixed(2) + "%";
    const when = payload.as_of ? new Date(payload.as_of * 1000).toLocaleString() : last.date;
    const extra = payload.stale || payload.source === "hourly" ? " " + payload.note : "";
    cached = {
      at: payload.stale ? 0 : Date.now(),
      bars,
      summary: describe(bars),
      note: frame.label + " · " + signed + ". Market quote · " + when + "." + extra,
    };
    store.set(frame.id, cached);
    paint();
    requestAnimationFrame(paint);
  } catch (error) {
    if (mine !== loadSeq) return;
    const why = error.name === "AbortError" ? "The quote took too long." : error.message;
    say(why + " Press Reload to try again.");
  } finally {
    clearTimeout(timer);
    if (inflight === control) inflight = null;
  }
}

const switcher = document.getElementById("frame-switch");
if (switcher) {
  frameIds.forEach((id) => {
    const button = document.createElement("button");
    button.type = "button";
    button.dataset.frame = id;
    button.textContent = id;
    button.title = PaperFrames.frameById(id).label;
    button.addEventListener("click", () => {
      frameId = id;
      params.set("frame", id);
      history.replaceState(null, "", "?" + params.toString());
      main(false);
    });
    switcher.appendChild(button);
  });
}
const reload = document.getElementById("frame-reload");
if (reload) reload.addEventListener("click", () => main(true));

main(false);

document.getElementById("zoom-in").addEventListener("click", () => {
  zoomStop = PaperFrames.zoomStep(zoomStop, -1, cached ? cached.bars.length : 0);
  paint();
});
document.getElementById("zoom-out").addEventListener("click", () => {
  zoomStop = PaperFrames.zoomStep(zoomStop, 1, cached ? cached.bars.length : 0);
  paint();
});
document.getElementById("frame-chart").addEventListener("wheel", (event) => {
  event.preventDefault();
  zoomStop = PaperFrames.zoomStep(zoomStop, event.deltaY > 0 ? 1 : -1, cached ? cached.bars.length : 0);
  paint();
}, { passive: false });

const frameBack = document.getElementById("frame-back");
if (frameBack) {
  frameBack.addEventListener("click", () => {
    if (window.opener && !window.opener.closed) {
      window.close();
      return;
    }
    location.href = "/";
  });
}

let resizeQueued = false;
window.addEventListener("resize", () => {
  if (resizeQueued) return;
  resizeQueued = true;
  requestAnimationFrame(() => { resizeQueued = false; if (cached) paint(); });
});
