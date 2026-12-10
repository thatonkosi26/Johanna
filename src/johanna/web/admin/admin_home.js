// Admin -> Admin Dashboard (trader-first redesign, 2026-12-09): an operational dashboard, not the
// trader home with extra cards. Eight answer tiles -- platform health, trading engine, market
// data, instrument coverage, failures, risk controls, readiness blockers, users -- each with a
// status, one plain sentence and the page that holds the detail. Everything comes from existing
// administrator endpoints (operations readiness, operating mode, last evaluation, configuration,
// users, audit). Read-only: changes are made on their own screens with explicit confirmation.
import { state } from "../shared/state.js";
import { esc, pageHeading, setInner } from "../shared/format.js";
import { marketStatus } from "../shared/status.js";
import { wsGet } from "../shared/workspace.js";
import { control, loadControl } from "../shared/autonomy.js";
import { opsViews } from "./control.js";
import { usersState } from "./users.js";
import { chainBadge, recentAudit } from "./audit.js";

const engine = { scan: undefined, ai: undefined, seq: 0 };

export async function loadAdminHome() {
  const seq = ++engine.seq;
  // No /account call here: it reads the broker account, and broker reads happen only on the
  // account screens (test_account_polling_runs_only_on_its_page).
  const [scan, ai] = await Promise.all([wsGet("/control/scan"), wsGet("/ai/status"), control.state ? Promise.resolve() : loadControl()]);
  if (seq !== engine.seq) return;
  engine.scan = scan.ok ? scan.payload?.scan ?? null : { error: scan.payload?.message || "unavailable" };
  engine.ai = ai.ok ? ai.payload : { error: ai.payload?.message || "unavailable" };
  renderAdminHome();
}

export function renderAdminHome() {
  if (state.page !== "admin") return;
  setInner(document.querySelector("#admin-answers"), answers());
}

// Called with every top-bar refresh (quotes arrive), so the market-data tile follows the live
// status; setInner rewrites only when the markup changed.
export const refreshAdminLive = renderAdminHome;

// [tone, status word, sentence, page, link label]; tone: ok | warn | bad | idle
// Redesign 2026-12-10: each fact appears once. "Needs attention" carries the full sentence for
// anything that needs an administrator; "At a glance" is one compact row per area.
const checking = (page, label) => ["idle", "Checking", "Waiting for the latest status.", page, label];

function health() {
  const r = state.ops.readiness;
  if (!r) return state.ops.error ? ["bad", "Unavailable", state.ops.error.message || "The status check failed.", "control", "System & Safeguards"] : checking("control", "System & Safeguards");
  const problems = (r.checks ?? []).filter((c) => c.status !== "ok").map((c) => String(c.check).replaceAll("_", " "));
  const sched = r.scheduler ?? {};
  if (sched.consecutive_errors) problems.push(`scanning failed ${sched.consecutive_errors} time(s) in a row`);
  return problems.length
    ? ["bad", `${problems.length} problem${problems.length === 1 ? "" : "s"}`, `Needs fixing: ${problems.join(", ")}.`, "control", "System & Safeguards"]
    : ["ok", "Healthy", `All ${(r.checks ?? []).length} system checks pass.`, "control", "System & Safeguards"];
}

function tradingEngine() {
  const s = control.state;
  if (!s) return checking("control", "Operating mode");
  if (s.emergency_stop?.engaged) return ["bad", "Stopped", `The emergency stop is on${s.emergency_stop.by ? ` (set by ${s.emergency_stop.by})` : ""}. Release it in System & Safeguards.`, "control", "Operating mode"];
  const scan = engine.scan;
  const mode = String(s.mode ?? "—");
  const modeText = mode === "MANUAL" ? "Manual: traders place every trade themselves" : `${mode[0]}${mode.slice(1).toLowerCase()} mode`;
  const last = scan && !scan.error ? ` Last analysis ${new Date(scan.scanned_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" })}.` : " No analysis has run yet.";
  return [scan && !scan.error ? "ok" : "idle", `${mode[0]}${mode.slice(1).toLowerCase()}`, `${modeText}.${last}`, "control", "Operating mode"];
}

function marketData() {
  const mt5 = state.ops.readiness?.mt5;
  const live = marketStatus();
  if (live === "LIVE") return ["ok", "Live", "Prices from MetaTrader 5 are live.", "market-ops", "Market operations"];
  // No quote answer yet: still checking, never reported as an interruption.
  if (live === "LOADING" || !mt5) return ["idle", "Checking", "Waiting for the first prices from MetaTrader 5.", "market-ops", "Market operations"];
  if (mt5.state === "connected") return ["warn", "Not live", "MetaTrader 5 is connected but prices are not live (the market may be closed). Analysis needs live prices.", "market-ops", "Market operations"];
  return ["bad", "Interrupted", `MetaTrader 5 is ${mt5.state}${mt5.unavailable_reason ? ` (${mt5.unavailable_reason})` : ""}. Analysis cannot run without live prices.`, "market-ops", "Market operations"];
}

function coverage() {
  const scan = engine.scan;
  if (scan === undefined) return checking("market-ops", "Market operations");
  if (!scan || scan.error) return ["idle", "Not yet", "No instrument has been analysed yet. Run an analysis from Opportunities.", "trading", "Opportunities"];
  const members = scan.members ?? [];
  const excluded = scan.excluded_instruments ?? [];
  const text = `${members.length} analysed (${members.join(", ") || "none"}).${excluded.length ? ` Skipped: ${excluded.map((e) => `${e.symbol} (${e.reason})`).join(", ")}.` : ""}`;
  return [excluded.length ? "warn" : "ok", `${members.length} analysed`, text, "market-ops", "Market operations"];
}

function riskControls() {
  const active = state.config.payload?.active;
  const blocking = state.ops.readiness?.unattended_blocking_reasons ?? [];
  const costs = blocking.some((b) => b.code === "costs_unverified");
  if (!active) return state.config.error ? ["bad", "Unavailable", "The risk settings could not be read.", "config-risk", "Risk management"] : checking("config-risk", "Risk management");
  return [costs ? "warn" : "ok", "On", `${active.risk_per_trade_pct}% per trade, ${active.daily_risk_limit_pct}% per day.${costs ? " Trading costs are not approved yet, so suggestions come without a trade size." : ""}`, "config-risk", "Risk management"];
}

function automatic() {
  const r = state.ops.readiness;
  if (!r) return checking("control", "What's missing");
  const list = r.unattended_blocking_reasons ?? [];
  return list.length
    ? ["idle", "Not available", `Automatic trading needs ${list.length} more thing${list.length === 1 ? "" : "s"} in place first.`, "control", "What's missing"]
    : ["ok", "Ready", "Nothing is missing for automatic trading.", "control", "What's missing"];
}

function users() {
  const list = usersState.list;
  if (!list) return usersState.error ? ["bad", "Unavailable", usersState.error, "users", "User management"] : checking("users", "User management");
  const suspended = list.filter((u) => u.status !== "ACTIVE").length;
  const resets = list.filter((u) => u.must_change_password).length;
  return [suspended + resets ? "warn" : "ok", `${list.length} account${list.length === 1 ? "" : "s"}`, `${list.length - suspended} active${suspended ? `, ${suspended} suspended` : ""}${resets ? `, ${resets} must change their password` : ""}.`, "users", "User management"];
}

function brokerSync() {
  const r = state.ops.readiness;
  if (!r) return checking("order-exceptions", "Orders & reconciliation");
  const monitoring = r.services?.monitoring ?? null;
  const off = (r.unattended_blocking_reasons ?? []).some((b) => b.code === "monitoring_not_activated") || monitoring?.enabled === false;
  return off
    ? ["idle", "Off", "Automatic broker checks are not switched on. Positions are read when a page asks for them.", "order-exceptions", "Orders & reconciliation"]
    : ["ok", "On", "Automatic broker checks are on.", "order-exceptions", "Orders & reconciliation"];
}

function aiProvider() {
  const ai = engine.ai;
  if (ai === undefined) return checking("ai-settings", "AI & Intelligence");
  if (ai?.error) return ["bad", "Unavailable", "The AI status could not be read.", "ai-settings", "AI & Intelligence"];
  const on = ai.assistant?.state === "ENABLED" || ai.trading_intelligence?.state === "ENABLED";
  return [on ? "ok" : "idle", on ? "On" : "Off", on ? "AI features are on." : "AI features are off.", "ai-settings", "AI & Intelligence"];
}

function scheduler() {
  const sched = state.ops.readiness?.scheduler;
  if (!sched) return checking("control", "System & Safeguards");
  return ["idle", "Locked", "Automatic scanning is off and cannot be switched on in this version.", "control", "System & Safeguards"];
}

function attention(tiles) {
  const items = tiles.filter(([, , [tone]]) => tone === "bad" || tone === "warn");
  if (!items.length) return '<p class="admin-clear">Nothing needs you right now.</p>';
  return `<ul class="admin-attention">${items.map(([, title, [tone, value, text, page, label]]) => `<li class="${esc(tone)}"><strong>${esc(title)}: ${esc(value)}</strong><span>${esc(text)}</span><button class="text-link" type="button" data-page="${esc(page)}">${esc(label)}</button></li>`).join("")}</ul>`;
}

// One compact row per area: name, status and the page with the detail; the sentence is the
// row's tooltip (it is shown in full under "Needs attention" when it matters).
const row = (id, title, [tone, value, text, page, label]) => `<article class="admin-answer admin-row ${esc(tone)}" id="admin-${esc(id)}" data-admin-answer="${esc(id)}" title="${esc(text)}">
    <span class="admin-answer-dot" aria-hidden="true"></span><h3>${esc(title)}</h3><strong class="admin-answer-value">${esc(value)}</strong>
    <button class="text-link" type="button" data-page="${esc(page)}" aria-label="${esc(`${title}: ${label}`)}">${esc(label)}</button>
  </article>`;

function answers() {
  const tiles = [
    ["health", "System", health()], ["market", "Market data", marketData()], ["engine", "Trading mode", tradingEngine()],
    ["coverage", "Analysis", coverage()], ["risk", "Risk protection", riskControls()], ["automatic", "Automatic trading", automatic()],
    ["users", "Users", users()], ["reconciliation", "Broker checks", brokerSync()], ["ai", "AI", aiProvider()], ["scheduler", "Automatic scanning", scheduler()],
  ];
  return `<section class="admin-area" id="admin-area-attention" aria-labelledby="admin-area-attention-title"><h2 id="admin-area-attention-title">Needs attention</h2>${attention(tiles)}</section>
    <section class="admin-area" id="admin-area-glance" aria-labelledby="admin-area-glance-title"><h2 id="admin-area-glance-title">At a glance</h2><div class="admin-rows">${tiles.map(([id, title, data]) => row(id, title, data)).join("")}</div></section>`;
}

export function adminHomePage() {
  return `${pageHeading("Admin Dashboard", "What needs you, and the state of Johanna at a glance", '<button class="text-link" type="button" data-ops-refresh>Refresh</button>')}
    <div class="admin-areas" id="admin-answers">${answers()}</div>
    <section class="panel"><div class="panel-head"><span class="panel-title">Recent activity</span><span class="panel-meta" id="admin-chain">${chainBadge()}</span></div><div id="admin-audit-recent">${recentAudit()}</div>
      <div class="panel-foot"><button class="text-link" type="button" data-page="audit">Open the audit log</button></div></section>`;
}

opsViews.admin = () => renderAdminHome();
for (const name of ["johanna:users-loaded", "johanna:configuration-loaded"]) document.addEventListener(name, renderAdminHome);
document.addEventListener("johanna:audit-loaded", () => {
  if (state.page === "admin") setInner(document.querySelector("#admin-chain"), chainBadge());
});
