// TradingView chart component (display only). One reusable component that mounts TradingView's
// free Advanced Chart widget through Johanna's sandboxed chart frame (GET /chart-frame; see
// backend/chart_frame.py for the isolation rules): the frame is served under the other loopback
// host name (127.0.0.1 <-> localhost, same port), a different origin from Johanna's.
//
// Data separation (owner requirement, 2026-12-10): the chart is for looking at the market only.
// Nothing here reads a price from the chart, and nothing reads this component's state for any
// calculation: the strategy engine uses Johanna's own market-data pipeline and the Risk Engine
// and broker gateway use MT5 only. The frame is cross-origin, so TradingView code cannot reach
// Johanna's page, storage or session; its own CSP forbids it any network request.
//
// Life cycle: mountTvChart(host) attaches the single chart frame to `host` (a second call moves
// nothing and creates nothing new); setTvChart({symbol, timeframe}) changes only the frame's
// address (the rest of the page is untouched); the frame reports loading / ready / failed.
import { esc } from "./format.js";

export const TV_SYMBOLS = [
  { id: "EURUSD", broker: "EURUSDc", label: "EUR/USD", reference: "FX_IDC:EURUSD" },
  { id: "GBPUSD", broker: "GBPUSDc", label: "GBP/USD", reference: "FX_IDC:GBPUSD" },
  { id: "USDJPY", broker: "USDJPYc", label: "USD/JPY", reference: "FX_IDC:USDJPY" },
];
export const TV_TIMEFRAMES = ["M1", "M5", "M15", "M30", "H1", "H4", "D1", "W1"];
const PARENT_TIMEOUT_MS = 25000;
const STORE_KEY = "johanna.chart.v1"; // Johanna-managed: last instrument and timeframe only
// The sandbox: scripts (the widget) and its own (other-host) origin so the widget's storage
// works. R-6 review (2026-12-10): no popups -- a popup would open at the frame's origin outside
// the sandbox, where the widget's script could script it -- so the TradingView attribution
// link sits in this page's caption instead. Never allow-popups, allow-forms,
// allow-top-navigation, allow-modals or allow-downloads.
export const TV_SANDBOX = "allow-scripts allow-same-origin";
const ATTRIBUTION = `<a class="tv-attribution" href="https://www.tradingview.com/" target="_blank" rel="noopener noreferrer nofollow">Track all markets on TradingView</a>`;
// The chart origin: the other loopback name on the same port; null = chart not available.
export function chartOrigin(loc = window.location) {
  const other = { "127.0.0.1": "localhost", localhost: "127.0.0.1" }[loc.hostname];
  return other && loc.protocol === "http:" ? `http://${other}:${loc.port || "80"}` : null;
}
const REASONS = {
  offline: "This computer appears to be offline.",
  script: "TradingView's chart script could not be loaded.",
  widget: "The TradingView widget did not load.",
  timeout: "TradingView did not answer in time.",
  blocked: "The browser blocked the TradingView chart.",
  configuration: "The chart configuration is invalid.",
  http: "Johanna refused this chart request.",
  host: "The chart works only when Johanna is opened at http://127.0.0.1 or http://localhost.",
};

export const tv = { symbol: "EURUSD", timeframe: "H1", state: "idle", reason: null, frame: null, host: null, mounts: 0, timer: null };
try {
  const saved = JSON.parse(localStorage.getItem(STORE_KEY) || "{}");
  if (TV_SYMBOLS.some((s) => s.id === saved.symbol)) tv.symbol = saved.symbol;
  if (TV_TIMEFRAMES.includes(saved.timeframe)) tv.timeframe = saved.timeframe;
} catch { /* storage unavailable: defaults */ }

export const symbolInfo = (id = tv.symbol) => TV_SYMBOLS.find((s) => s.id === id) ?? TV_SYMBOLS[0];
export const brokerToChart = (broker) => TV_SYMBOLS.find((s) => s.broker === broker || s.id === broker)?.id ?? null;
export const frameUrl = (symbol = tv.symbol, timeframe = tv.timeframe) => {
  const origin = chartOrigin();
  return origin ? `${origin}/chart-frame?symbol=${encodeURIComponent(symbol)}&timeframe=${encodeURIComponent(timeframe)}&parent=${encodeURIComponent(window.location.origin)}` : null;
};

// Markup for the chart area: the frame is attached by mountTvChart (never by innerHTML, so a
// re-render elsewhere on the page cannot duplicate it).
export function tvChartMarkup({ id = "tv-chart" } = {}) {
  const info = symbolInfo();
  return `<figure class="tv-chart" id="${esc(id)}" data-tv-state="${esc(tv.state)}">
    <div class="tv-chart-stage" data-tv-stage></div>
    <div class="tv-chart-overlay" data-tv-overlay role="status" aria-live="polite">${overlay()}</div>
    <figcaption class="tv-chart-caption"><span class="tv-chart-source" data-tv-source>Chart: TradingView reference ${esc(info.reference)}. Not Exness ${esc(info.broker)} prices; orders use MT5 quotes only.</span> ${ATTRIBUTION}</figcaption>
  </figure>`;
}

function overlay() {
  if (tv.state === "ready") return "";
  if (tv.state === "failed") {
    return `<div class="tv-chart-message"><strong>Chart unavailable</strong><p>${esc(REASONS[tv.reason] ?? "The chart could not be loaded.")} Johanna's analysis, risk checks, positions and journal keep working.</p><button class="ghost-button small" type="button" data-tv-retry>Try again</button></div>`;
  }
  return `<div class="tv-chart-message loading"><span class="tv-spinner" aria-hidden="true"></span><p>Loading the TradingView chart…</p></div>`;
}

function paint() {
  const figure = tv.host?.closest(".tv-chart");
  if (!figure) return;
  figure.dataset.tvState = tv.state;
  const node = figure.querySelector("[data-tv-overlay]");
  if (node) node.innerHTML = overlay();
  const info = symbolInfo();
  const source = figure.querySelector("[data-tv-source]");
  if (source) source.textContent = `Chart: TradingView reference ${info.reference}. Not Exness ${info.broker} prices; orders use MT5 quotes only.`;
}

function setState(state, reason = null) {
  tv.state = state;
  tv.reason = reason;
  paint();
  document.dispatchEvent(new CustomEvent("johanna:chart-state", { detail: { state, reason } }));
}

function load() {
  if (!tv.frame) return;
  if (navigator.onLine === false) { setState("failed", "offline"); return; }
  const url = frameUrl();
  if (!url) { setState("failed", "host"); return; }
  setState("loading");
  tv.frame.src = url;
  // The frame reports on its own; if it never does (refused request, broken page), give up.
  clearTimeout(tv.timer);
  tv.timer = setTimeout(() => { if (tv.state === "loading") setState("failed", "timeout"); }, PARENT_TIMEOUT_MS);
}

function createFrame() {
  const frame = document.createElement("iframe");
  frame.className = "tv-chart-frame";
  frame.title = `${symbolInfo().label} chart (TradingView)`;
  frame.setAttribute("sandbox", TV_SANDBOX);
  frame.setAttribute("referrerpolicy", "no-referrer");
  frame.setAttribute("loading", "eager");
  frame.setAttribute("allow", ""); // no camera, microphone, geolocation, …
  return frame;
}

// Messages from the chart frame: only from our frame's window, only the three state words.
window.addEventListener("message", (event) => {
  if (!tv.frame || event.source !== tv.frame.contentWindow || event.origin !== chartOrigin()) return;
  const data = event.data;
  if (!data || data.source !== "johanna-chart") return;
  if (data.state === "ready") setState("ready");
  else if (data.state === "failed") setState("failed", REASONS[data.reason] ? data.reason : "widget");
  else if (data.state === "loading" && tv.state !== "ready") setState("loading");
});
window.addEventListener("offline", () => { if (tv.frame) setState("failed", "offline"); });
window.addEventListener("online", () => { if (tv.frame && tv.state === "failed" && tv.reason === "offline") load(); });
document.addEventListener("click", (event) => {
  if (event.target.closest("[data-tv-retry]")) load();
});

// Attach the chart to the page's stage. Re-attaching after navigation re-uses the same frame
// element; a stage that already holds it is left alone (no duplicate, no reload).
export function mountTvChart(root = document) {
  const stage = root.querySelector("[data-tv-stage]");
  if (!stage) return null;
  if (tv.frame && tv.frame.parentElement === stage) return tv.frame;
  if (!tv.frame) tv.frame = createFrame();
  tv.host = stage;
  stage.appendChild(tv.frame); // (re)attaching an iframe makes the browser load it again
  tv.mounts += 1;
  load();
  return tv.frame;
}

// Leaving the page: detach the frame (the browser unloads it) but keep the element and the
// chosen instrument/timeframe for the next visit.
export function unmountTvChart() {
  if (tv.frame?.parentElement) tv.frame.remove();
  clearTimeout(tv.timer);
  tv.host = null;
  tv.state = "idle";
}

export function setTvChart({ symbol, timeframe } = {}) {
  const nextSymbol = TV_SYMBOLS.some((s) => s.id === symbol) ? symbol : tv.symbol;
  const nextTf = TV_TIMEFRAMES.includes(timeframe) ? timeframe : tv.timeframe;
  if (nextSymbol === tv.symbol && nextTf === tv.timeframe) return false;
  tv.symbol = nextSymbol;
  tv.timeframe = nextTf;
  try { localStorage.setItem(STORE_KEY, JSON.stringify({ symbol: tv.symbol, timeframe: tv.timeframe })); } catch { /* not saved */ }
  if (tv.frame) {
    tv.frame.title = `${symbolInfo().label} chart (TradingView)`;
    if (tv.frame.isConnected) load();
  }
  paint();
  return true;
}

export const tvChartState = () => ({ symbol: tv.symbol, timeframe: tv.timeframe, state: tv.state, reason: tv.reason, mounts: tv.mounts, frames: document.querySelectorAll("iframe.tv-chart-frame").length });
