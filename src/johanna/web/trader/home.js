// Trader Home (trader-first redesign, 2026-12-09). Answers six questions at a glance: how is my
// account, does Johanna hold positions, what is Johanna doing, are there opportunities, is
// anything preventing trading, do I need to act. Built only from backend data; anything not
// available says so in plain words with the reason. Nothing here is a trade instruction:
// opportunities are never shown as approved or executable, and execution stays disabled.
//
// One request set per page open (no poller): the operating mode, the latest evaluation and plans,
// the account summary, the trade journal, and (minimalist redesign, 2026-12-10) the risk
// overview and today's guardrails. Live prices come from the existing quote poller. The first
// thing on the page is the risk verdict: it is never "clear" while anything is unverified, and
// blocking restrictions are written out, never hidden in a tooltip.
import { state } from "../shared/state.js";
import { decimal, esc, prefs, setInner } from "../shared/format.js";
import { marketStatus } from "../shared/status.js";
import { tradeGet } from "../shared/api.js";
import { wsGet } from "../shared/workspace.js";
import { control, loadControl } from "../shared/autonomy.js";
import { session } from "../shared/session.js";
import { watchlistMarkup } from "../shared/quotes.js";
import { calendarMarkup } from "../shared/panels.js";
import { svgIcon } from "../shared/ui.js";
import { directionText, modeText, outcomeText, reasonsText, riskText, strategyText } from "../shared/plain.js";
import { discipline, disciplinePanel, loadDiscipline, positionsTable, verdictHero } from "../shared/discipline.js";

export const home = { scan: undefined, plans: undefined, account: undefined, trades: undefined, at: 0, seq: 0 };

export async function loadHome() {
  const seq = ++home.seq;
  const [scan, plans, account, trades] = await Promise.all([
    wsGet("/control/scan"),
    wsGet("/control/plans"),
    tradeGet("/api/account/summary"),
    tradeGet("/api/trades?limit=100"),
    control.state ? Promise.resolve() : loadControl(),
    loadDiscipline(),
  ]);
  if (seq !== home.seq) return;
  home.scan = scan.ok ? scan.payload?.scan ?? null : { error: scan.payload?.message || "unavailable" };
  home.plans = plans.ok ? plans.payload?.plans ?? [] : null;
  home.account = account.error ? { error: account.error } : account.payload;
  home.trades = Array.isArray(trades.payload?.trades) ? trades.payload.trades : null;
  home.at = Date.now();
  if (Array.isArray(trades.payload?.trades)) state.trades.list = trades.payload;
  renderHome();
}

export function renderHome() {
  if (state.page !== "overview") return;
  live.attention = "";
  setInner(document.querySelector("#home-body"), homeBody());
  refreshHomeLive();
}

// ------------------------------------------------------------------ pieces
const loaded = () => home.at > 0;
const tile = (label, value, note, id, tone = "") => `<div class="home-tile ${esc(tone)}" id="${esc(id)}"><span class="home-tile-label">${esc(label)}</span><strong class="home-tile-value">${value}</strong><span class="home-tile-note">${note}</span></div>`;
const card = (title, id, body, action = "") => `<section class="panel home-card" id="${esc(id)}" aria-labelledby="${esc(id)}-title"><div class="panel-head"><h2 class="panel-title" id="${esc(id)}-title">${esc(title)}</h2>${action}</div><div class="home-card-body">${body}</div></section>`;
const link = (page, label) => `<button class="text-link" type="button" data-page="${esc(page)}">${esc(label)}</button>`;
const money = (report, currency) => {
  if (typeof report?.value !== "number" || report.status !== "verified") return null;
  return `${decimal(report.value)}${currency ? ` <small>${esc(currency)}</small>` : ""}`;
};

function greeting() {
  const hour = new Date().getHours();
  const part = hour < 12 ? "Good morning" : hour < 18 ? "Good afternoon" : "Good evening";
  const name = (session.user?.display_name || session.user?.username || "").split(/[\s.@_]+/)[0];
  return `${part}${name ? `, ${esc(name)}` : ""}`;
}

// What Johanna is doing, in one sentence, from the backend state only.
export function johannaSentence() {
  const s = control.state;
  if (!s) return "Checking Johanna's status…";
  if (s.emergency_stop?.engaged) return "Johanna is stopped: the emergency stop is engaged.";
  const doing = {
    MANUAL: "Johanna is in Manual mode: it analyses the markets when asked and you decide every trade.",
    ASSISTED: "Johanna is in Assisted mode: it watches the markets and prepares trade plans for approval.",
    AUTONOMOUS: "Johanna is in Autonomous mode: it watches the markets and prepares trade plans within your risk protection.",
  }[s.mode] ?? "Johanna's operating mode is not available.";
  return `${doing} Placing trades automatically is not available in this version.`;
}

function statusBlock() {
  const s = control.state;
  const stopped = s?.emergency_stop?.engaged === true;
  const market = marketStatus();
  const marketOk = market === "LIVE";
  const marketText = marketOk ? "Live" : market === "CACHED" || market === "STALE" ? "Delayed" : market === "…" ? "Connecting" : "Unavailable";
  return `<div class="home-status" id="home-status">
    <div class="home-status-item"><span class="home-dot ${stopped ? "bad" : s ? "ok" : ""}" aria-hidden="true"></span><span>Johanna</span><strong>${stopped ? "Stopped" : s ? "Active" : "Checking"}</strong></div>
    <div class="home-status-item"><span>Mode</span><strong data-home-mode>${esc(s ? modeText(s.mode) : "—")}</strong></div>
    <div class="home-status-item"><span class="home-dot ${marketOk ? "ok" : market === "…" ? "" : "warn"}" aria-hidden="true"></span><span>Market data</span><strong>${esc(marketText)}</strong></div>
    <div class="home-status-item"><span>Trade execution</span><strong>Not available</strong></div>
  </div>`;
}

// Everything that needs the trader, in priority order; empty means nothing needs attention.
export function attentionItems() {
  const items = [];
  const s = control.state;
  if (s?.emergency_stop?.engaged) items.push(["bad", "Emergency stop engaged", `Johanna will not prepare anything until an administrator releases it.${s.emergency_stop.reason ? ` Reason given: ${s.emergency_stop.reason}.` : ""}`, "agent", "See Johanna"]);
  const market = marketStatus();
  if (market !== "LIVE" && market !== "…") items.push(["warn", "Market data temporarily unavailable", "Prices are not live, so Johanna cannot analyse the markets right now. Check that MetaTrader 5 is open and connected.", "markets", "Open Markets"]);
  const pending = (home.plans ?? []).filter((p) => p.status === "PENDING_APPROVAL").length;
  if (pending) items.push(["info", `${pending} trade plan${pending === 1 ? "" : "s"} waiting for approval`, "Johanna prepared a plan that passed its checks. An administrator approves or rejects it.", "trading", "Review plans"]);
  if (loaded() && home.account?.error) items.push(["warn", "Account details unavailable", "Johanna could not read your account from MetaTrader 5 just now.", "account", "Open Account"]);
  return items;
}

function attentionBlock() {
  const items = attentionItems();
  // "Nothing needs your attention" only when the risk verdict is clear too; otherwise the
  // verdict above already lists what needs review (never a reassuring line under a warning).
  if (!items.length && discipline.overview?.verdict !== "clear") return `<div id="home-attention" hidden></div>`;
  if (!items.length) return `<div class="home-attention clear" id="home-attention" role="status">${svgIcon("guardrails")}<span>Nothing needs your attention right now.</span></div>`;
  return `<section class="home-attention" id="home-attention" aria-labelledby="home-attention-title"><h2 id="home-attention-title">Needs your attention</h2><ul>${items.map(([tone, title, text, page, action]) => `<li class="${esc(tone)}" data-attention><strong>${esc(title)}</strong><span>${esc(text)}</span>${link(page, action)}</li>`).join("")}</ul></section>`;
}

function accountBlock() {
  const summary = home.account;
  if (!loaded()) return card("Your account", "home-account", `<p class="muted">Reading your account…</p>`);
  const fields = summary?.account ?? {};
  const currency = fields.currency?.status === "verified" ? fields.currency.value : null;
  const unavailable = summary?.error ? "Not available: MetaTrader 5 did not answer" : "Not available";
  const show = (report) => money(report, currency) ?? `<span class="muted" title="${esc(unavailable)}">—</span>`;
  const open = (home.trades ?? []).filter((t) => t.status === "OPEN" || t.status === "PARTIALLY_CLOSED");
  const today = todayResult();
  return card("Your account", "home-account", `<div class="home-tiles">
      ${tile("Balance", show(fields.balance), currency ? `Account currency ${esc(currency)}` : esc(unavailable), "home-balance")}
      ${tile("Equity", show(fields.equity), "Balance plus open results", "home-equity")}
      ${tile("Free margin", show(fields.margin_free), "Available for new positions", "home-margin")}
      ${tile("Today's result", today.value, today.note, "home-today")}
      ${tile("Open positions", home.trades ? String(open.length) : "—", home.trades ? "From your trade journal" : "Journal not available", "home-open-count")}
    </div>`, link("account", "Account details"));
}

// Realised result of trades fully closed today (journal), never estimated.
function todayResult() {
  if (!home.trades) return { value: "—", note: "Journal not available" };
  const tz = prefs().user_timezone || "UTC";
  const day = (iso) => { try { return new Intl.DateTimeFormat("en-CA", { timeZone: tz }).format(new Date(iso)); } catch { return null; } };
  const today = day(new Date().toISOString());
  let sum = 0;
  let count = 0;
  let currency = null;
  for (const t of home.trades) {
    const acc = t.accounting ?? {};
    const last = (acc.exits ?? []).map((e) => e.time_utc).sort().at(-1);
    if (t.status !== "CLOSED" || acc.net_realised == null || !last || day(last) !== today) continue;
    if (currency && acc.currency && acc.currency !== currency) continue;
    sum += Number(acc.net_realised);
    currency = acc.currency ?? currency;
    count += 1;
  }
  if (!count) return { value: "—", note: "No trade closed today" };
  return { value: `${sum >= 0 ? "+" : ""}${sum.toFixed(2)}${currency ? ` <small>${esc(currency)}</small>` : ""}`, note: `${count} trade${count === 1 ? "" : "s"} closed today` };
}

function opportunitiesBlock() {
  const action = link("trading", "All opportunities");
  if (!loaded()) return card("Trading opportunities", "home-opportunities", `<p class="muted">Looking for the latest market analysis…</p>`, action);
  const scan = home.scan;
  if (scan?.error) return card("Trading opportunities", "home-opportunities", `<p class="muted">Opportunities are not available right now.</p>`, action);
  if (!scan) return card("Trading opportunities", "home-opportunities", `<div class="home-empty"><strong>No market analysis yet</strong><p>Johanna lists opportunities here after it analyses the markets. ${session.user?.role === "ADMINISTRATOR" ? "Run an analysis from the Opportunities page." : "Your administrator starts each analysis in this version."}</p></div>`, action);
  const rows = (scan.ranked ?? []).slice(0, 3);
  const when = new Date(scan.scanned_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
  if (!rows.length) {
    const why = reasonsText(scan.final_decision?.reasons, 2);
    return card("Trading opportunities", "home-opportunities", `<div class="home-empty"><strong>No opportunities right now</strong><p>${esc(why[0] ?? "No trading setup meets Johanna's rules right now.")} Checked ${esc(when)}.</p><p class="muted small">"No trade" is a normal outcome: Johanna only highlights setups that meet every rule.</p></div>`, action);
  }
  const plans = home.plans ?? [];
  return card("Trading opportunities", "home-opportunities", `<ul class="home-opps">${rows.map((row) => {
    const plan = plans.find((p) => p.symbol === row.symbol && p.direction === row.direction && p.status === "PENDING_APPROVAL")?.plan;
    const levels = plan ? `<span>Entry <strong>${esc(Number(plan.entry_price).toFixed(5))}</strong></span><span>Stop <strong>${esc(Number(plan.stop_loss).toFixed(5))}</strong></span><span>Target <strong>${esc(Number(plan.take_profit).toFixed(5))}</strong></span>` : "";
    return `<li class="home-opp" data-home-opportunity="${esc(row.opportunity_id)}">
      <div class="home-opp-head"><strong>${esc(row.symbol)}</strong><span class="dir ${row.direction === "SELL" ? "sell" : "buy"}">${esc(directionText(row.direction))}</span><span class="home-opp-state">${esc(outcomeText(row.state || row.classification))}</span></div>
      <div class="home-opp-facts">${row.strategy_id ? `<span>${esc(strategyText(row.strategy_id))}</span>` : ""}<span>Reward-to-risk <strong>${row.net_reward_risk == null ? "—" : `${esc(Number(row.net_reward_risk).toFixed(1))} : 1`}</strong></span><span>${esc(riskText(row.re_status))}</span>${levels}</div>
    </li>`;
  }).join("")}</ul><p class="muted small">An opportunity is not a trade instruction. Checked ${esc(when)}.</p>`, action);
}

function positionsBlock() {
  const action = link("positions", "All positions");
  if (!loaded()) return card("Open positions", "home-positions", `<p class="muted">Reading your positions…</p>`, action);
  // Broker positions first (read from MT5 through the risk overview); the journal is the
  // fallback only when MT5 is not available.
  const broker = discipline.overview?.positions;
  if (broker?.status === "available") return card("Open positions", "home-positions", positionsTable(broker, { id: "home-positions-table" }), action);
  if (!home.trades) return card("Open positions", "home-positions", `<p class="muted">Your trade journal is not available right now.</p>`, action);
  const open = home.trades.filter((t) => t.status === "OPEN" || t.status === "PARTIALLY_CLOSED");
  if (!open.length) return card("Open positions", "home-positions", `<div class="home-empty"><strong>No open positions</strong><p>Open positions appear here with their stop-loss and take-profit. Closed trades come into your journal from MetaTrader 5.</p></div>`, session.user?.role === "ADMINISTRATOR" ? link("history", "Record a trade") : link("broker-journal", "Open your journal"));
  return card("Open positions", "home-positions", `<div class="table-scroll"><table class="data-table compact-table"><thead><tr><th scope="col">Market</th><th scope="col">Direction</th><th scope="col" class="num">Volume</th><th scope="col" class="num">Stop-loss</th><th scope="col" class="num">Take-profit</th><th scope="col" class="num">Open result</th></tr></thead><tbody>${open.map((t) => {
    const acc = t.accounting ?? {};
    const unreal = acc.unrealised?.value;
    return `<tr><td>${esc(t.symbol)}</td><td>${esc(directionText(t.direction))}</td><td class="num">${esc(acc.open_volume ?? "—")}</td><td class="num">${esc(t.protection?.stop_loss ?? "—")}</td><td class="num">${esc(t.protection?.take_profit ?? "—")}</td><td class="num">${unreal == null ? '<span class="muted">—</span>' : `${esc(Number(unreal).toFixed(2))} ${esc(acc.currency ?? "")}`}</td></tr>`;
  }).join("")}</tbody></table></div><p class="muted small">From your trade journal; Johanna does not yet sync positions from your broker.</p>`, action);
}

function marketsBlock() {
  return card("Markets", "home-markets", `${watchlistMarkup()}`, link("charts", "Open chart"));
}

function eventsBlock() {
  return card("Coming up", "home-events", calendarMarkup(4), link("calendar", "Economic calendar"));
}

function riskBlock() {
  return `<div class="home-risk" id="home-risk">${verdictHero(loaded() ? discipline.overview : undefined, { id: "home-verdict" })}${disciplinePanel(loaded() ? discipline.guardrails : undefined, { id: "home-discipline", link: link("guardrails", "Risk Protection") })}</div>`;
}

function homeBody() {
  return `${riskBlock()}
    ${attentionBlock()}
    ${accountBlock()}
    <div class="home-grid">
      <div class="home-col">${opportunitiesBlock()}${positionsBlock()}</div>
      <div class="home-col">${marketsBlock()}${eventsBlock()}</div>
    </div>
    <p class="home-footnote muted small">Johanna analyses the markets and applies your risk protection. In this version you place every trade yourself in MetaTrader 5.</p>`;
}

export function homePage() {
  live.status = "";
  live.attention = "";
  return `<div class="home" data-home>
    <div class="page-heading home-hero"><div><div class="eyebrow">Home</div><h1>Home</h1><p class="home-greeting">${greeting()}.</p><p class="home-sentence" id="home-sentence">${esc(johannaSentence())}</p></div>${statusBlock()}</div>
    <div id="home-body">${homeBody()}</div>
  </div>`;
}

// Called with every top-bar refresh (quotes, mode changes): the status strip, Johanna's sentence
// and the attention list follow live state without a reload. setInner rewrites only on change.
const live = { status: "", attention: "" };
export function refreshHomeLive() {
  if (state.page !== "overview" || !document.querySelector("[data-home]")) return;
  const replace = (selector, markup, key) => {
    const node = document.querySelector(selector);
    if (node && live[key] !== markup) {
      node.outerHTML = markup;
      live[key] = markup;
    }
  };
  replace("#home-status", statusBlock(), "status");
  replace("#home-attention", attentionBlock(), "attention");
  setInner(document.querySelector("#home-sentence"), esc(johannaSentence()));
}
