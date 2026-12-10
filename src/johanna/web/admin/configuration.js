// Redesign: Configuration workspace -- the user's saved trading preferences next to what the
// backend enforces (GET/POST /api/configuration). Saved preferences are display only: the risk
// engine, strategies, scheduler and execution policy never read them. Saving needs an explicit
// confirmation and creates a new version; an invalid configuration is refused whole (fail closed).
import { hooks } from "../shared/hooks.js";
import { state } from "../shared/state.js";
import { esc, pageHeading, setInner } from "../shared/format.js";
import { tradeGet, malformed } from "../shared/api.js";
import { card, diagnostics } from "../shared/components.js";

export const CONFIG_PAGES = new Set(["configuration", "config-risk", "config-sessions", "config-management", "config-restrictions"]);
const TIMEFRAMES = ["M1", "M5", "M15", "M30", "H1", "H4", "D1"];
const SAST = "Africa/Johannesburg";

// The profile the user approved in the redesign brief; offered (never applied) when nothing is saved.
export const APPROVED_PROFILE = {
  trading_profile: { direction_timeframe: "H4", setup_timeframe: "M15", confirmation_timeframes: ["M5", "M1"] },
  risk: { risk_per_trade_pct: 1, risk_capital_reference: "balance", min_reward_risk: 2, max_aggregate_open_risk_pct: 5, max_open_positions: 5 },
  consecutive_loss: { enabled: true },
  sessions: { london: { enabled: true }, new_york: { enabled: true } },
  trade_management: {},
  restrictions: {},
};

const STATUS_TEXT = {
  enforced: "Enforced", matches_active: "Matches active policy", saved_not_active: "Saved — not active",
  conflict: "Conflicts with active policy", unsupported: "Saved — Not Currently Supported",
  awaiting_approval: "Not yet active — awaiting approval", unconfigured: "Unconfigured",
};
export const cfgTag = (status) => `<span class="cfg-tag ${esc(status)}" data-cfg-status="${esc(status)}">${esc(STATUS_TEXT[status] ?? status)}</span>`;

// ---------------------------------------------------------------- data
export async function loadConfiguration() {
  const seq = ++state.config.seq;
  const result = await tradeGet("/api/configuration");
  if (seq !== state.config.seq) return;
  if (result.payload?.schema_version) {
    state.config.payload = result.payload;
    state.config.error = null;
    state.config.receivedAt = Date.now();
    if (!state.config.draft) state.config.draft = clone(result.payload.saved?.config ?? null);
  } else {
    state.config.error = result.error ?? malformed();
  }
  renderConfiguration();
  document.dispatchEvent(new CustomEvent("johanna:configuration-loaded"));
}

const clone = (value) => (value == null ? null : JSON.parse(JSON.stringify(value)));

export function configField(path) {
  return path.split(".").reduce((node, key) => (node == null ? undefined : node[key]), state.config.draft);
}

function setDraft(path, value) {
  if (!state.config.draft) state.config.draft = { trading_profile: {}, risk: {}, consecutive_loss: {}, sessions: { london: {}, new_york: {} }, trade_management: {}, restrictions: {} };
  const keys = path.split(".");
  let node = state.config.draft;
  for (const key of keys.slice(0, -1)) node = node[key] ??= {};
  node[keys.at(-1)] = value;
}

// A form control changed: update the draft only (nothing is saved until confirmed).
export function onConfigInput(target) {
  const path = target.dataset.cfgField;
  const kind = target.dataset.cfgKind;
  if (kind === "bool") setDraft(path, target.checked);
  else if (kind === "number") setDraft(path, target.value.trim() === "" ? null : Number(target.value));
  else if (kind === "timeframes") {
    const chosen = [...document.querySelectorAll(`[data-cfg-field="${path}"]`)].filter((el) => el.checked).map((el) => el.value);
    setDraft(path, chosen);
  } else setDraft(path, target.value.trim() === "" ? null : target.value);
  state.config.message = "Unsaved changes: review, then save to create a new version.";
  renderConfigBanner();
}

export function useApprovedProfile() {
  state.config.draft = clone(APPROVED_PROFILE);
  state.config.errors = [];
  state.config.message = "The approved profile is filled in. Review it, then save to create a version.";
  renderConfiguration();
}

export function discardDraft() {
  state.config.draft = clone(state.config.payload?.saved?.config ?? null);
  state.config.errors = [];
  state.config.message = "";
  renderConfiguration();
}

export function requestSave() {
  state.config.errors = [];
  state.config.confirm = true;
  renderConfiguration();
  document.querySelector("#config-confirm")?.showModal?.();
}

export function cancelSave() {
  state.config.confirm = false;
  document.querySelector("#config-confirm")?.close?.();
  renderConfiguration();
}

export async function confirmSave() {
  state.config.saving = true;
  state.config.confirm = false;
  document.querySelector("#config-confirm")?.close?.();
  const expected = state.config.payload?.saved?.version ?? null;
  try {
    const response = await fetch("/api/configuration", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ expected_version: expected, config: state.config.draft }),
    });
    const payload = await response.json();
    if (response.ok) {
      state.config.payload = payload;
      state.config.receivedAt = Date.now();
      state.config.draft = clone(payload.saved?.config ?? null);
      state.config.errors = [];
      state.config.message = `Saved as version ${payload.saved?.version}. Your risk settings now apply to new proposals and manual orders.`;
    } else if (payload.error === "invalid_configuration") {
      state.config.errors = payload.errors ?? [];
      state.config.message = "Not saved: correct the highlighted settings. Nothing was written.";
    } else if (payload.error === "version_conflict") {
      state.config.message = `Not saved: the configuration changed (now version ${payload.current_version}). Reload before saving.`;
    } else {
      state.config.message = `Not saved: ${payload.message ?? payload.error ?? response.status}.`;
    }
  } catch {
    state.config.message = "Not saved: the backend did not answer.";
  }
  state.config.saving = false;
  renderConfiguration();
}

// ---------------------------------------------------------------- rendering helpers
const fieldStatus = (path) => state.config.payload?.fields?.[path];
const errorsFor = (path) => (state.config.errors ?? []).filter((e) => e.field === path || e.field.startsWith(`${path}.`));
const showValue = (value, path = "") => {
  if (value == null) return "—";
  if (Array.isArray(value)) return value.join(" or ");
  if (path.endsWith("_pct")) return `${value}%`;
  if (path.endsWith("min_reward_risk")) return `1:${value}`;
  if (value === "equity" || value === "balance") return value === "equity" ? "Equity" : "Account balance";
  return String(value);
};

function fieldRow(path, label, help, input, { activeLabel = "Active" } = {}) {
  const status = fieldStatus(path);
  const errs = errorsFor(path);
  const active = status ? `${cfgTag(status.status)}<span>${esc(activeLabel)}: <strong>${esc(showValue(status.active, path))}</strong></span><span>${esc(status.reason ?? "")}</span>` : `<span class="freshness">Not loaded</span>`;
  return `<div class="field ${errs.length ? "invalid" : ""}" data-cfg-row="${esc(path)}">
    <div><span class="field-label" id="lbl-${esc(path)}">${esc(label)}</span><span class="field-help">${esc(help)}</span></div>
    <div class="field-input">${input}${errs.map((e) => `<span class="field-error" role="alert">${esc(e.message)}</span>`).join("")}</div>
    <div class="field-active">${active}</div></div>`;
}

const inputId = (path) => `cfg-${path.replaceAll(".", "-")}`;
function numberInput(path, { step = "any", min = "", max = "", placeholder = "Unconfigured" } = {}) {
  const value = configField(path);
  return `<input class="text-input" type="number" id="${inputId(path)}" data-cfg-field="${esc(path)}" data-cfg-kind="number" step="${step}" ${min !== "" ? `min="${min}"` : ""} ${max !== "" ? `max="${max}"` : ""} value="${value == null ? "" : esc(value)}" placeholder="${esc(placeholder)}" aria-labelledby="lbl-${esc(path)}">`;
}
function textInput(path) {
  const value = configField(path);
  return `<input class="text-input" type="text" id="${inputId(path)}" maxlength="300" data-cfg-field="${esc(path)}" data-cfg-kind="text" value="${value == null ? "" : esc(value)}" placeholder="Unconfigured" aria-labelledby="lbl-${esc(path)}">`;
}
function selectInput(path, options) {
  const value = configField(path);
  return `<select class="select" id="${inputId(path)}" data-cfg-field="${esc(path)}" data-cfg-kind="text" aria-labelledby="lbl-${esc(path)}"><option value="" ${value == null ? "selected" : ""}>Select…</option>${options.map(([v, l]) => `<option value="${esc(v)}" ${v === value ? "selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
}
function checkbox(path, label) {
  return `<label class="check-row"><input type="checkbox" id="${inputId(path)}" data-cfg-field="${esc(path)}" data-cfg-kind="bool" ${configField(path) === true ? "checked" : ""}> ${esc(label)}</label>`;
}

function configStatusBar() {
  const p = state.config.payload;
  if (!p) return `<div class="config-status" id="config-status">${state.config.error ? `Configuration unavailable: ${esc(state.config.error.message ?? "request failed")}` : "Loading configuration…"}</div>`;
  const saved = p.saved;
  const validation = p.validation?.state ?? "unsaved";
  return `<div class="config-status" id="config-status" data-config-validation="${esc(validation)}">
    <span>Saved configuration: <strong id="config-version">${saved ? `version ${esc(saved.version)}` : "none saved"}</strong></span>
    <span>Last updated: <strong>${saved ? esc(formatIn(saved.saved_at_utc, SAST, true)) + " SAST" : "—"}</strong></span>
    <span>Validation: <strong>${esc({ valid: "Valid", invalid: "Invalid — fails closed", unsaved: "Nothing saved" }[validation] ?? validation)}</strong></span>
    <span>Rules in force: <strong>built-in (fixed)</strong></span>
    <span class="freshness">Saved preferences are stored and displayed only; they are never enforced.</span></div>`;
}

function configBanner() {
  const m = state.config.message;
  const empty = state.config.payload && !state.config.payload.saved && !state.config.draft;
  return `${m ? `<div class="risk-stale" id="config-message" role="status">${esc(m)}</div>` : ""}
    ${empty ? `<div class="panel-note account-note" id="config-empty">No configuration has been saved. <button class="text-link" type="button" data-cfg-action="approved">Fill in the approved profile</button> to review and save it.</div>` : ""}`;
}

function formActions() {
  return `<div class="form-actions"><button class="button primary" type="button" data-cfg-action="save" ${state.config.saving ? "disabled" : ""}>Save configuration</button>
    <button class="button" type="button" data-cfg-action="discard">Discard changes</button>
    <span class="freshness">Saving creates a new version. It changes no enforced rule, trading permission or scheduler state.</span></div>`;
}

function confirmDialog() {
  const next = (state.config.payload?.saved?.version ?? 0) + 1;
  return `<dialog class="confirm" id="config-confirm" aria-labelledby="config-confirm-title">
    <h2 id="config-confirm-title">Save configuration version ${next}?</h2>
    <p>Your preferences will be stored and shown next to the active backend policy. They will not change the enforced risk policy, execution, autonomy or the scheduler.</p>
    <div class="form-actions"><button class="button primary" type="button" data-cfg-action="confirm">Save version ${next}</button><button class="button" type="button" data-cfg-action="cancel">Cancel</button></div></dialog>`;
}

// ---------------------------------------------------------------- pages
function profilePage() {
  const tfOptions = TIMEFRAMES.map((tf) => [tf, tf]);
  const confirmations = ["M1", "M5", "M15", "M30"].map((tf) => `<label class="check-row"><input type="checkbox" data-cfg-field="trading_profile.confirmation_timeframes" data-cfg-kind="timeframes" value="${tf}" ${(configField("trading_profile.confirmation_timeframes") ?? []).includes(tf) ? "checked" : ""}> ${tf}</label>`).join("");
  return `<section class="panel" id="config-profile"><div class="panel-head"><span class="panel-title">Preferred trading workflow</span><span class="panel-meta">SAVED PREFERENCE</span></div>
    ${fieldRow("trading_profile.direction_timeframe", "Market direction", "Higher timeframe for direction.", selectInput("trading_profile.direction_timeframe", tfOptions))}
    ${fieldRow("trading_profile.setup_timeframe", "Setup, entry, stop loss and take profit", "Timeframe for setup and trade levels.", selectInput("trading_profile.setup_timeframe", tfOptions))}
    ${fieldRow("trading_profile.confirmation_timeframes", "Confirmation before entry", "Either alternative is acceptable.", `<div class="check-group">${confirmations}</div>`)}
  </section>
  <div class="panel-note account-note" id="config-timeframe-note">The analysis pipeline evaluates only ${esc((state.config.payload?.active?.analysis_timeframes ?? ["M15", "H1", "H4", "D1"]).join(", "))}. Unsupported timeframes are saved but never analysed; no M5 or M1 analysis is shown anywhere. Saved setup and confirmation preferences are recorded, not applied: no strategy uses a separate setup timeframe.</div>`;
}

function riskPage() {
  const cl = state.config.payload?.consecutive_loss;
  const next = cl?.next_reset_utc;
  const unknown = "Evaluated live — see Risk Protection";
  const enforced = cl?.enforcement === "enforced_by_guardrails";
  return `<section class="panel" id="config-risk-panel"><div class="panel-head"><span class="panel-title">Your risk settings</span><span class="panel-meta">APPLIED BY THE RISK ENGINE · EMPTY = BUILT-IN VALUE</span></div>
    <p class="panel-note" id="config-risk-override-note">What you save here replaces Johanna's built-in risk values for every new proposal and manual order, including values looser than the built-in ones (within the Risk Engine's hard limits, for example at most 5% per trade). A combination the Risk Engine cannot use is refused when you save, with the reason.</p>
    ${fieldRow("risk.risk_per_trade_pct", "Risk per trade (%)", "Percentage of the risk capital reference.", numberInput("risk.risk_per_trade_pct", { step: "0.1", min: "0", max: "5" }))}
    ${fieldRow("risk.risk_capital_reference", "Risk capital reference", "What the percentage applies to.", selectInput("risk.risk_capital_reference", [["balance", "Account balance"], ["equity", "Equity"]]))}
    ${fieldRow("risk.min_reward_risk", "Minimum risk/reward (1:N)", "Reward required per unit of risk.", numberInput("risk.min_reward_risk", { step: "0.1", min: "1", max: "10" }))}
    ${fieldRow("risk.max_aggregate_open_risk_pct", "Maximum aggregate planned open risk (%)", "Across all open positions. Not the daily risk limit.", numberInput("risk.max_aggregate_open_risk_pct", { step: "0.1", min: "0", max: "100" }))}
    ${fieldRow("risk.max_open_positions", "Maximum simultaneous positions", "Whole number.", numberInput("risk.max_open_positions", { step: "1", min: "1", max: "50" }))}
    ${fieldRow("risk.daily_risk_limit_pct", "Daily risk limit (%)", "Realised loss plus open and pending risk for the day, of min(balance, equity). Must be at least the risk per trade. Empty: built-in 2%.", numberInput("restrictions.daily_risk_limit_pct", { step: "0.1", min: "0", max: "10" }))}
  </section>
  <section class="panel" id="config-consecutive-loss"><div class="panel-head"><span class="panel-title">Consecutive-loss protection</span>${enforced ? cfgTag("enforced") : `<span class="cfg-tag unconfigured" data-cfg-status="off">Off — not applied</span>`}</div>
    <div class="settings-section"><ol class="rule-list">
      <li>After two consecutive losses, one additional trade may still be evaluated.</li>
      <li>If that third consecutive trade loses, new entries are blocked for the rest of the trading day.</li>
      <li>If that third trade wins, the consecutive-loss count resets.</li>
      <li>Position size is never increased to recover losses.</li></ol>
      <p class="panel-note">A loss is a completed trade with negative net realised P&amp;L after costs; break-even is not a loss; incomplete or unverified outcomes never count. The trading day resets at 00:00 SAST (Africa/Johannesburg, UTC+2 all year). This is not a daily monetary loss limit.</p></div>
    ${fieldRow("consecutive_loss.enabled", "Protection", "When on, the guardrails apply it to manual orders and opportunities from broker-verified MT5 outcomes (owner decision, 2026-12-10).", checkbox("consecutive_loss.enabled", "Enforce consecutive-loss protection"))}
    <div class="metric-row settings-section" id="consecutive-loss-state">
      <div class="metric"><span class="metric-label">Consecutive losses</span><span class="metric-value small">${cl?.consecutive_losses ?? unknown}</span></div>
      <div class="metric"><span class="metric-label">Third-trade allowance</span><span class="metric-value small">${cl?.third_trade_allowance_available == null ? unknown : cl.third_trade_allowance_available ? "Available" : "Not available"}</span></div>
      <div class="metric"><span class="metric-label">New entries</span><span class="metric-value small">${cl?.new_entries_blocked == null ? "Not evaluated here" : cl.new_entries_blocked ? "Blocked" : "Not blocked"}</span></div>
      <div class="metric"><span class="metric-label">Next trading-day reset</span><span class="metric-value small" id="consecutive-loss-reset">${next ? `${esc(formatIn(next, SAST, true))} SAST` : "—"}</span></div>
      <div class="metric"><span class="metric-label">Outcome source</span><span class="metric-value small">${esc(cl?.outcome_source ?? "—")}</span></div>
    </div>
    <div class="panel-note account-note" id="consecutive-loss-reason">${esc(cl?.reason ?? "")}</div>
  </section>`;
}

function managementPage() {
  const rows = [
    ["trade_management.stop_loss_method", "Stop-loss methodology", "Strategies currently use their own structural stops."],
    ["trade_management.take_profit_method", "Take-profit methodology", "Strategies currently use their own structural targets."],
    ["trade_management.break_even_rule", "Break-even rule", "When a stop moves to break-even."],
    ["trade_management.trailing_stop_rule", "Trailing stop", "How a stop follows price."],
    ["trade_management.partial_profit_rule", "Partial profit-taking", "When part of a position is closed."],
  ];
  return `<section class="panel" id="config-management-panel"><div class="panel-head"><span class="panel-title">Trade management preferences</span><span class="panel-meta">OPTIONAL · NOT ENFORCED</span></div>
    ${rows.map(([path, label, help]) => fieldRow(path, label, help, textInput(path))).join("")}</section>`;
}

function restrictionsPage() {
  const numbers = [
    ["restrictions.daily_loss_limit_pct", "Daily monetary loss limit (%)", "Guardrail: realised loss since 00:00 SAST. Separate from consecutive-loss protection.", "0.1"],
    ["restrictions.weekly_loss_limit_pct", "Weekly loss limit (%)", "Guardrail: realised loss since Monday 00:00 SAST.", "0.1"],
    ["restrictions.daily_profit_limit_pct", "Daily profit target (%)", "Guardrail: stop for the day once realised profit reaches it.", "0.1"],
    ["restrictions.max_trades_per_day", "Maximum trades per day", "Guardrail: positions opened since 00:00 SAST.", "1"],
    ["restrictions.max_spread_pips", "Maximum spread (pips)", "", "0.1"],
    ["restrictions.signal_expiry_minutes", "Signal expiry (minutes)", "", "1"],
    ["restrictions.slippage_tolerance_pips", "Slippage tolerance (pips)", "", "0.1"],
    ["restrictions.currency_exposure_limit_pct", "Currency exposure limit (%)", "Risk per currency direction, of min(balance, equity); at most 10. Empty: built-in 1.5%.", "0.1"],
    ["restrictions.correlated_risk_limit_pct", "Correlated-group risk limit (%)", "Risk in one correlated group; at most 10. Empty: built-in 1.5%.", "0.1"],
    ["restrictions.correlation_limit", "Correlation limit (0–0.99)", "Pairs at or above it count as one group. Empty: built-in 0.70.", "0.01"],
  ];
  return `<section class="panel" id="config-restrictions-panel"><div class="panel-head"><span class="panel-title">Restrictions and preferences</span><span class="panel-meta">EMPTY = NOT APPLIED · EACH ROW SHOWS ITS STATUS</span></div>
    ${numbers.map(([path, label, help, step]) => fieldRow(path, label, help || "Leave empty to keep it unconfigured.", numberInput(path, { step }))).join("")}
    ${fieldRow("restrictions.trading_window_enforced", "Trade only in enabled sessions", "Guardrail: new entries only while an enabled London or New York session is open.", checkbox("restrictions.trading_window_enforced", "Enforce the trading window"))}
    ${fieldRow("restrictions.news_restrictions", "News restrictions", "The news service is not implemented.", textInput("restrictions.news_restrictions"))}</section>`;
}

const PAGES = {
  configuration: ["Trading Profile", "Preferred timeframes for direction, setup and confirmation", profilePage],
  "config-risk": ["Risk Management", "Requested risk preferences beside the enforced backend policy", riskPage],
  "config-sessions": ["Trading Sessions", "London and New York windows in local time, UTC and SAST", sessionsPage],
  "config-management": ["Trade Management", "Stop, target and position-management preferences", managementPage],
  "config-restrictions": ["Restrictions & Preferences", "Optional limits and trading preferences", restrictionsPage],
};

export function configurationPage(page) {
  const [title, subtitle] = PAGES[page];
  return `${pageHeading(title, subtitle)}<div id="config-content">${configurationContent(page)}</div>`;
}

function configurationContent(page) {
  const body = PAGES[page][2]();
  return `${configStatusBar()}<div id="config-banner">${configBanner()}</div>${body}${formActions()}${state.config.confirm ? confirmDialog() : ""}`;
}

export function renderConfiguration() {
  if (CONFIG_PAGES.has(state.page)) {
    const target = document.querySelector("#config-content");
    if (target) {
      setInner(target, configurationContent(state.page));
      if (state.config.confirm) document.querySelector("#config-confirm")?.showModal?.();
    }
  }
  if (state.page === "market-ops") {
    setInner(document.querySelector("#overview-sessions"), sessionsSummaryCard());
    hooks.renderOverviewCards?.();
  }
}

function renderConfigBanner() {
  setInner(document.querySelector("#config-banner"), configBanner());
}

// ---------------------------------------------------------------- sessions (shared with Overview)
// Clock source for countdowns; replaceable for tests (window diagnostics).
export const sessionClock = { now: () => Date.now() };

export function formatIn(iso, zone, withDate = false) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  const opts = { timeZone: zone, hour: "2-digit", minute: "2-digit", hourCycle: "h23" };
  if (withDate) Object.assign(opts, { weekday: "short", day: "2-digit", month: "short" });
  return new Intl.DateTimeFormat("en-GB", opts).format(date);
}
const zoneDate = (ms, zone) => new Intl.DateTimeFormat("en-CA", { timeZone: zone, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date(ms));

export function sessionView(payload, key, nowMs = sessionClock.now()) {
  const spec = payload.reference_hours[key];
  const mine = payload.occurrences.filter((o) => o.session === key && !o.broker_holiday);
  const current = mine.find((o) => Date.parse(o.open_utc) <= nowMs && nowMs < Date.parse(o.close_utc));
  const next = mine.find((o) => Date.parse(o.open_utc) > nowMs);
  const today = zoneDate(nowMs, spec.zone);
  const status = current ? "active" : next && next.local_date === today ? "upcoming" : "closed";
  const holidayToday = payload.occurrences.some((o) => o.session === key && o.broker_holiday && o.local_date === today);
  return { key, spec, status, current, next, holidayToday, enabled: payload.enabled?.[key] };
}

export function overlapView(payload, nowMs = sessionClock.now()) {
  const london = payload.occurrences.filter((o) => o.session === "london" && !o.broker_holiday);
  for (const o of london) {
    const ny = payload.occurrences.find((n) => n.session === "new_york" && n.local_date === o.local_date && !n.broker_holiday);
    if (!ny) continue;
    const start = Math.max(Date.parse(o.open_utc), Date.parse(ny.open_utc));
    const end = Math.min(Date.parse(o.close_utc), Date.parse(ny.close_utc));
    if (end <= start || end <= nowMs) continue;
    return { start: new Date(start).toISOString(), end: new Date(end).toISOString(), active: start <= nowMs && nowMs < end, minutes: Math.round((end - start) / 60000) };
  }
  return null;
}

export function countdownText(targetIso, nowMs = sessionClock.now()) {
  let seconds = Math.max(0, Math.round((Date.parse(targetIso) - nowMs) / 1000));
  const days = Math.floor(seconds / 86400); seconds -= days * 86400;
  const hours = Math.floor(seconds / 3600); seconds -= hours * 3600;
  const minutes = Math.floor(seconds / 60); seconds -= minutes * 60;
  const pad = (n) => String(n).padStart(2, "0");
  return `${days ? `${days} d ` : ""}${pad(hours)}:${pad(minutes)}:${pad(seconds)}`;
}

function sessionCard(payload, key) {
  const v = sessionView(payload, key);
  const occurrence = v.current ?? v.next;
  const label = { active: "Active", upcoming: "Upcoming", closed: "Closed" }[v.status];
  const target = v.current ? v.current.close_utc : v.next?.open_utc;
  const countdown = target ? `<div><span class="metric-label">${v.current ? "Closes in" : "Opens in"}</span><div class="countdown" data-countdown-to="${esc(target)}">${esc(countdownText(target))}</div></div>` : "";
  const times = occurrence ? `<dl class="session-times">
      <dt>Local (${esc(v.spec.zone)})</dt><dd>${esc(occurrence.local_open)}–${esc(occurrence.local_close)} <span class="freshness">UTC${esc(occurrence.utc_offset.slice(0, 3))}:${esc(occurrence.utc_offset.slice(3))}</span></dd>
      <dt>UTC</dt><dd>${esc(formatIn(occurrence.open_utc, "UTC"))}–${esc(formatIn(occurrence.close_utc, "UTC"))}</dd>
      <dt>SAST (UTC+2)</dt><dd>${esc(formatIn(occurrence.open_utc, SAST))}–${esc(formatIn(occurrence.close_utc, SAST))}</dd>
      <dt>${v.current ? "Today" : "Next opening"}</dt><dd>${esc(formatIn(occurrence.open_utc, v.spec.zone, true))} local</dd></dl>` : `<p class="freshness">No upcoming session in the computed window.</p>`;
  const enabled = v.enabled == null ? cfgTag("unconfigured") : v.enabled ? `<span class="cfg-tag saved_not_active">Enabled (preference)</span>` : `<span class="cfg-tag unconfigured">Disabled (preference)</span>`;
  return `<section class="session-card" id="session-${esc(key)}" data-session="${esc(key)}" data-session-status="${v.status}">
    <div class="card-head"><span class="card-title">${esc(v.spec.name)} Session</span><span class="session-status ${v.status}">${label}</span></div>
    ${countdown}${times}
    ${v.holidayToday ? `<p class="freshness">Today is a configured broker holiday: no session.</p>` : ""}
    <div class="card-foot">${enabled}</div></section>`;
}

function overlapCard(payload) {
  const o = overlapView(payload);
  if (!o) return card("London / New York overlap", "", `<p class="freshness">No overlap in the computed window.</p>`, { id: "session-overlap" });
  return card("London / New York overlap", o.active ? "OVERLAPPING NOW" : "NEXT OVERLAP", `<dl class="session-times">
      <dt>UTC</dt><dd>${esc(formatIn(o.start, "UTC"))}–${esc(formatIn(o.end, "UTC"))}</dd>
      <dt>SAST</dt><dd>${esc(formatIn(o.start, SAST))}–${esc(formatIn(o.end, SAST))}</dd>
      <dt>Date</dt><dd>${esc(formatIn(o.start, SAST, true))} SAST</dd>
      <dt>Length</dt><dd>${Math.floor(o.minutes / 60)} h${o.minutes % 60 ? ` ${o.minutes % 60} min` : ""}</dd></dl>
      <div><span class="metric-label">${o.active ? "Overlap ends in" : "Overlap starts in"}</span><div class="countdown" data-countdown-to="${esc(o.active ? o.end : o.start)}">${esc(countdownText(o.active ? o.end : o.start))}</div></div>`, { id: "session-overlap" });
}

function sessionsPage() {
  const payload = state.config.payload?.sessions;
  if (!payload) return `<section class="panel">${state.config.error ? "Session schedule unavailable." : "Loading session schedule…"}</section>`;
  return `<div class="session-grid">${sessionCard(payload, "london")}${sessionCard(payload, "new_york")}${overlapCard(payload)}</div>
    <section class="panel" id="config-session-prefs"><div class="panel-head"><span class="panel-title">Session preferences</span><span class="panel-meta">SAVED PREFERENCE · NEVER A PERMISSION</span></div>
      ${fieldRow("sessions.london.enabled", "London Session", "08:00–17:00 Europe/London (indicative).", checkbox("sessions.london.enabled", "Preferred trading window"))}
      ${fieldRow("sessions.new_york.enabled", "New York Session", "08:00–17:00 America/New_York (indicative).", checkbox("sessions.new_york.enabled", "Preferred trading window"))}</section>
    <div class="panel-note account-note" id="session-notes">${esc(payload.permission_note)} ${esc(payload.holiday_note)} Times are computed from IANA time-zone data on every request, so UK and US daylight-saving changes apply on their own dates; South Africa stays UTC+2.</div>
    ${diagnostics("Computed occurrences (UTC)", `<div class="table-scroll"><table class="data-table"><thead><tr><th scope="col">Session</th><th scope="col">Local date</th><th scope="col">Open UTC</th><th scope="col">Close UTC</th><th scope="col">Broker holiday</th></tr></thead><tbody>${payload.occurrences.map((o) => `<tr><td>${esc(o.name)}</td><td>${esc(o.local_date)}</td><td>${esc(formatIn(o.open_utc, "UTC"))}</td><td>${esc(formatIn(o.close_utc, "UTC"))}</td><td>${o.broker_holiday ? "Yes" : "No"}</td></tr>`).join("")}</tbody></table></div>`)}`;
}

// Overview: compact session summary (same computation as the Trading Sessions page).
export function sessionsSummaryCard() {
  const payload = state.config.payload?.sessions;
  if (!payload) return card("Trading sessions", "NOT LOADED", `<p class="freshness">${state.config.error ? "Session schedule unavailable." : "Loading session schedule…"}</p>`, { id: "overview-sessions-card" });
  const line = (key) => {
    const v = sessionView(payload, key);
    const target = v.current ? v.current.close_utc : v.next?.open_utc;
    return `<div class="info-row" data-session-summary="${key}"><span>${esc(v.spec.name)} <span class="session-status ${v.status}">${esc(v.status)}</span></span><strong>${target ? `${v.current ? "closes" : "opens"} in <span data-countdown-to="${esc(target)}">${esc(countdownText(target))}</span>` : "—"}</strong></div>`;
  };
  const o = overlapView(payload);
  return card("Trading sessions", "PREFERRED WINDOWS", `<div class="info-list">${line("london")}${line("new_york")}
    <div class="info-row"><span>Overlap</span><strong>${o ? `${esc(formatIn(o.start, SAST))}–${esc(formatIn(o.end, SAST))} SAST${o.active ? " · now" : ""}` : "—"}</strong></div></div>`,
  { id: "overview-sessions-card", foot: `<button class="text-link" type="button" data-page="config-sessions">Open Trading Sessions</button>` });
}

// One shared 1 s ticker updates every visible countdown (no request is made).
let ticker = null;
export function startSessionClock() {
  if (ticker) return;
  ticker = setInterval(() => {
    document.querySelectorAll("[data-countdown-to]").forEach((el) => {
      const text = countdownText(el.dataset.countdownTo);
      if (el.textContent !== text) el.textContent = text;
    });
    // a session changed state (opened or closed): re-render the session views from the schedule
    const signature = state.config.payload?.sessions ? ["london", "new_york"].map((k) => sessionView(state.config.payload.sessions, k).status).join(",") : "";
    if (signature && signature !== startSessionClock.last) {
      startSessionClock.last = signature;
      renderConfiguration();
    }
  }, 1000);
}

