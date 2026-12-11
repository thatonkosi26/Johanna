// Trader -> Performance: results computed only from the manual trade journal (trades recorded
// after execution in MT5). Nothing is estimated: a trade without a calculated net result is
// counted as "not calculable", and with too few closed trades the page says so instead of
// showing ratios that would mean nothing.
import { state } from "../shared/state.js";
import { emptyState, esc, pageHeading, setInner, stampSeconds } from "../shared/format.js";

const MIN_TRADES = 5;

export function performanceStats(trades) {
  const closed = trades.filter((t) => t.status === "CLOSED");
  const calculable = closed.filter((t) => t.accounting?.net_realised != null);
  const currencies = new Set(calculable.map((t) => t.accounting.currency ?? ""));
  const values = calculable.map((t) => Number(t.accounting.net_realised));
  const wins = values.filter((v) => v > 0);
  const losses = values.filter((v) => v < 0);
  const sum = (list) => list.reduce((total, v) => total + v, 0);
  let peak = 0;
  let equity = 0;
  let drawdown = 0;
  const ordered = [...calculable].sort((a, b) => String(lastExit(a)).localeCompare(String(lastExit(b))));
  const curve = [];
  for (const t of ordered) {
    equity += Number(t.accounting.net_realised);
    peak = Math.max(peak, equity);
    drawdown = Math.max(drawdown, peak - equity);
    curve.push(equity);
  }
  return {
    total: trades.length,
    open: trades.filter((t) => t.status === "OPEN" || t.status === "PARTIALLY_CLOSED").length,
    closed: closed.length,
    calculable: calculable.length,
    notCalculable: closed.length - calculable.length,
    mixedCurrency: currencies.size > 1,
    currency: currencies.size === 1 ? [...currencies][0] : null,
    net: sum(values),
    winRate: values.length ? wins.length / values.length : null,
    avgWin: wins.length ? sum(wins) / wins.length : null,
    avgLoss: losses.length ? sum(losses) / losses.length : null,
    profitFactor: losses.length ? sum(wins) / Math.abs(sum(losses)) : null,
    maxDrawdown: drawdown,
    curve,
  };
}

// R multiples from prices only, the same formula as the backend Edge report
// (johanna.risk.currency.r_multiple): (exit - entry) / (entry - initial stop) for a buy, mirrored
// for a sell, using the volume-weighted entry and exit prices. Independent of position size and
// account currency, so R results stay comparable across accounts. A trade without an initial
// stop on the losing side of the entry has no R.
export function tradeR(trade) {
  if (trade.status !== "CLOSED") return null;
  const acc = trade.accounting ?? {};
  const entry = Number(acc.average_entry_price);
  const stop = Number(trade.protection?.initial_stop_loss);
  const exits = acc.exits ?? [];
  const volume = exits.reduce((total, e) => total + Number(e.volume || 0), 0);
  if (!Number.isFinite(entry) || !Number.isFinite(stop) || acc.average_entry_price == null || trade.protection?.initial_stop_loss == null || !(volume > 0)) return null;
  const exit = exits.reduce((total, e) => total + Number(e.exit_price) * Number(e.volume), 0) / volume;
  const long = ["buy", "long"].includes(String(trade.direction).toLowerCase());
  const risk = long ? entry - stop : stop - entry;
  if (!(risk > 0) || !Number.isFinite(exit)) return null;
  return (long ? exit - entry : entry - exit) / risk;
}

export function rStats(trades) {
  const values = trades.map(tradeR).filter((r) => r != null);
  const closed = trades.filter((t) => t.status === "CLOSED").length;
  const sum = values.reduce((total, r) => total + r, 0);
  return {
    count: values.length,
    withoutStop: closed - values.length,
    total: values.length ? sum : null,
    expectancy: values.length ? sum / values.length : null,
    best: values.length ? Math.max(...values) : null,
    worst: values.length ? Math.min(...values) : null,
  };
}

// Net realised relative to the current verified balance (same currency only). Shown with the
// balance and its retrieval time; it is not a time-weighted return and ignores deposits.
function balancePercent(net, currency) {
  const summary = state.account.summary;
  const balance = summary?.account?.balance;
  const accountCurrency = summary?.account?.currency;
  if (!summary || typeof balance?.value !== "number" || balance.status !== "verified" || !(balance.value > 0)) return null;
  if (!currency || accountCurrency?.value !== currency) return null;
  return { percent: (net / balance.value) * 100, balance: balance.value, at: summary.retrieved_at_utc };
}

function lastExit(trade) {
  return (trade.accounting?.exits ?? []).map((e) => e.time_utc).sort().at(-1);
}

const money = (value, currency) => (value == null ? "—" : `${value.toFixed(2)}${currency ? ` ${currency}` : ""}`);

function sparkline(curve) {
  if (curve.length < 2) return "";
  const min = Math.min(0, ...curve);
  const max = Math.max(0, ...curve);
  const span = max - min || 1;
  const points = curve.map((v, i) => `${((i / (curve.length - 1)) * 100).toFixed(2)},${(36 - ((v - min) / span) * 32 - 2).toFixed(2)}`).join(" ");
  const zero = (36 - ((0 - min) / span) * 32 - 2).toFixed(2);
  return `<svg class="equity-curve" viewBox="0 0 100 36" preserveAspectRatio="none" role="img" aria-label="Cumulative net result by closed trade"><line x1="0" x2="100" y1="${zero}" y2="${zero}" class="zero"/><polyline points="${points}"/></svg>`;
}

function content() {
  const list = state.trades.list;
  if (!Array.isArray(list?.trades)) {
    return state.trades.error
      ? `<section class="panel">${emptyState("Journal unavailable", state.trades.error.message || "The trade journal could not be read.", "error-state")}</section>`
      : `<section class="panel">${emptyState("Loading", "Reading the trade journal.")}</section>`;
  }
  const s = performanceStats(list.trades);
  const kpi = (label, value, note = "") => `<div class="kpi"><small>${esc(label)}</small><strong>${value}</strong>${note ? `<span>${esc(note)}</span>` : ""}</div>`;
  const header = `<div class="kpi-grid">${kpi("Recorded trades", s.total)}${kpi("Open", s.open)}${kpi("Closed", s.closed)}${kpi("Not calculable", s.notCalculable, "closed without a net result")}</div>`;
  const r = rStats(list.trades);
  const rPanel = r.count >= MIN_TRADES
    ? `<section class="panel" id="performance-r"><div class="panel-head"><span class="panel-title">Results in R (multiples of initial risk)</span><span class="panel-meta">${r.count} TRADES WITH AN INITIAL STOP</span></div>
        <div class="kpi-grid">${kpi("Total", `${r.total.toFixed(2)} R`)}${kpi("Expectancy", `${r.expectancy.toFixed(2)} R`, "average per trade")}${kpi("Best", `${r.best.toFixed(2)} R`)}${kpi("Worst", `${r.worst.toFixed(2)} R`)}</div>
        <p class="panel-note">From recorded prices only: (exit − entry) ÷ (entry − initial stop), the same calculation as the Edge page. Independent of position size and account currency.${r.withoutStop ? ` ${r.withoutStop} closed trade${r.withoutStop === 1 ? "" : "s"} without a usable initial stop ${r.withoutStop === 1 ? "is" : "are"} not included.` : ""}</p></section>`
    : `<section class="panel" id="performance-r">${emptyState("R results not available yet", `R figures need at least ${MIN_TRADES} closed trades with an initial stop-loss recorded (now ${r.count}).`)}</section>`;
  if (s.mixedCurrency) {
    return `${header}<section class="panel">${emptyState("Mixed account currencies", "Closed trades are recorded in more than one currency; money results are not combined. R results below are currency-independent.")}</section>${rPanel}`;
  }
  if (s.calculable < MIN_TRADES) {
    return `${header}${rPanel}<section class="panel" id="performance-insufficient">${emptyState("Not enough data", `Performance figures appear once at least ${MIN_TRADES} closed trades have a calculated net result (now ${s.calculable}). Johanna does not extrapolate from fewer.`)}</section>`;
  }
  const pf = s.profitFactor == null ? "No losing trade yet" : s.profitFactor.toFixed(2);
  const pct = balancePercent(s.net, s.currency);
  const pctKpi = pct
    ? kpi("Net vs balance", `${pct.percent >= 0 ? "+" : ""}${pct.percent.toFixed(2)}%`, `of the current balance ${pct.balance.toFixed(2)} ${s.currency} (read ${stampSeconds(pct.at)}); not a time-weighted return`)
    : kpi("Net vs balance", "—", "needs a verified balance in the same currency (open Account & Instruments)");
  return `${header}
    <div class="kpi-grid">${kpi("Net realised", esc(money(s.net, s.currency)))}${kpi("Win rate", `${(s.winRate * 100).toFixed(1)}%`, `${s.calculable} calculable trades`)}${kpi("Profit factor", esc(pf))}${kpi("Max drawdown", esc(money(s.maxDrawdown, s.currency)), "closed-trade basis")}${pctKpi}</div>
    ${rPanel}
    <section class="panel"><div class="panel-head"><span class="panel-title">Cumulative net result</span><span class="panel-meta">CLOSED TRADES · ORDER OF LAST EXIT</span></div>${sparkline(s.curve)}
      <div class="info-list"><div class="info-row"><span>Average win</span><strong>${esc(money(s.avgWin, s.currency))}</strong></div><div class="info-row"><span>Average loss</span><strong>${esc(money(s.avgLoss, s.currency))}</strong></div></div></section>`;
}

export function performancePage() {
  return `${pageHeading("Journal Statistics (manual)", "From your manual trade journal, not broker-verified: never estimated. Broker-verified figures are on Results.")}
    <div id="performance-content">${content()}</div>
    <p class="panel-note">Journal entries are recorded manually and are not broker-verified. Past results do not predict future results.</p>`;
}

document.addEventListener("johanna:trades-loaded", () => {
  if (state.page === "performance") setInner(document.querySelector("#performance-content"), content());
});
