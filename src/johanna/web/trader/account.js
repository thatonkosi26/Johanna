import { POLL, state } from "../shared/state.js";
import { decimal, emptyState, esc, pageHeading, reasonText, setInner, stampSeconds, statusBadge } from "../shared/format.js";
import { isAdmin } from "../shared/session.js";
import { stat } from "../shared/discipline.js";
import { fetchJson, malformed } from "../shared/api.js";

// ---------------------------------------------------------------- account & broker (Phase 3)
// Read-only account metrics and broker instrument specifications from /api/account/*. Every
// value arrives with a validation status; "unavailable", "invalid", "not applicable" and
// "unverified" are always shown as labelled chips, never as 0 or a blank. No execution controls.
export const ACCOUNT_EXPIRE_MS = 30000; // no fresh answer for this long: shown as not live
export const FIELD_STATUS_LABELS = { unavailable: "Unavailable", invalid: "Invalid", not_applicable: "N/A", unverified: "Unverified" };
export const ACCOUNT_CARDS = [
  ["currency", "Account currency"], ["balance", "Balance"], ["equity", "Equity"], ["margin_free", "Free margin"],
  ["margin", "Used margin"], ["margin_level", "Margin level"], ["leverage", "Leverage"],
];
export const ACCOUNT_PERMISSIONS = [
  ["trade_allowed", "Account trading allowed"], ["trade_expert", "Expert (API) trading allowed"],
  ["terminal_trade_allowed", "Terminal trading allowed"], ["terminal_tradeapi_disabled", "Terminal trade API disabled"],
  ["trade_mode", "Account mode"], ["margin_mode", "Margin mode"], ["margin_so_mode", "Stop-out mode"],
  ["margin_so_call", "Margin call level"], ["margin_so_so", "Stop-out level"], ["limit_orders", "Pending order limit"],
  ["profit", "Floating profit"], ["credit", "Credit"],
];
export const INSTRUMENT_ROWS = [
  ["Instrument", [["broker_symbol", "Broker symbol"], ["currency_base", "Base currency"], ["currency_profit", "Profit currency"], ["currency_margin", "Margin currency"], ["contract_size", "Contract size"], ["digits", "Digits"], ["point", "Point"]]],
  ["Tick", [["tick_size", "Tick size"], ["tick_value", "Tick value"], ["tick_value_profit", "Tick value (profit)"], ["tick_value_loss", "Tick value (loss)"]]],
  ["Volume", [["volume_min", "Minimum volume"], ["volume_max", "Maximum volume"], ["volume_step", "Volume step"], ["volume_limit", "Aggregate limit"]]],
  ["Trading", [["trade_mode", "Trade permission"], ["calculation_mode", "Calculation mode"], ["execution_mode", "Execution mode"], ["order_types", "Order types"], ["filling_modes", "Filling modes"], ["stops_level", "Stops level"], ["freeze_level", "Freeze level"]]],
  ["Swap", [["swap_mode", "Swap mode"], ["swap_long", "Swap long"], ["swap_short", "Swap short"], ["swap_rollover3days", "Triple-swap day"]]],
];
export const QUOTE_ROWS = [["bid", "Bid"], ["ask", "Ask"], ["spread_points", "Spread (points)"], ["spread_reported_points", "Spread reported by MT5"]];

export const accountExpired = () => !state.account.receivedAt || Date.now() - state.account.receivedAt > ACCOUNT_EXPIRE_MS;
// What the page shows: the backend's own status, downgraded when a refresh failed or expired.
export function accountView() {
  const { summary, instruments, error } = state.account;
  let status = summary?.status ?? "UNAVAILABLE";
  if (summary && (error || accountExpired())) status = "CACHED";
  if (!summary && !error && !state.account.receivedAt) status = "LOADING";
  return { summary, instruments, status, error };
}

export function fieldText(report) {
  if (!report || typeof report !== "object") return { text: "Unavailable", chip: "unavailable", title: "No value" };
  const { value, status, unit, reason } = report;
  // Never show a number next to these labels: MT5 reports 0 for an undefined margin level.
  if (status === "unavailable" || status === "invalid" || status === "not_applicable") {
    return { text: FIELD_STATUS_LABELS[status], chip: status, title: reason ?? "" };
  }
  let text;
  if (typeof value === "boolean") text = value ? "Yes" : "No";
  else if (Array.isArray(value)) text = value.length ? value.map((item) => String(item).replaceAll("_", " ")).join(", ") : "None";
  else if (typeof value === "number") text = unit === "1:x" ? `1:${value}` : String(value);
  else text = String(value ?? "").replaceAll("_", " ");
  if (typeof value === "number" && unit && unit !== "1:x") text += ` ${unit}`;
  const chip = status === "verified" ? null : status;
  return { text, chip, title: reason ?? (report.source ? `Source: ${report.source}` : "") };
}
export function fieldMarkup(report) {
  const { text, chip, title } = fieldText(report);
  const chipMarkup = chip ? `<span class="field-chip ${esc(chip)}">${esc(FIELD_STATUS_LABELS[chip] ?? chip)}</span>` : "";
  if (chip && FIELD_STATUS_LABELS[chip] === text) return `<span class="field-value missing" data-field-status="${esc(chip)}" title="${esc(title)}">${chipMarkup}</span>`;
  return `<span class="field-value" data-field-status="${esc(report?.status ?? "unavailable")}" title="${esc(title)}">${esc(text)}${chipMarkup ? ` ${chipMarkup}` : ""}</span>`;
}
export const validationChip = (validation) => `<span class="field-chip validation ${esc(validation ?? "unavailable")}">${esc(String(validation ?? "unavailable").replaceAll("_", " "))}</span>`;

export function currencyNote(currency) {
  const unit = currency?.unit;
  if (!unit || currency.status !== "verified") return "";
  if (unit.kind === "cent") {
    const confirmed = unit.confirmation === "consistent" ? "confirmed by tick values" : `not confirmed (${String(unit.confirmation ?? "not checked").replaceAll("_", " ")})`;
    return `1 ${currency.value} = 1/${unit.units_per_major} ${unit.major} (cent unit) · ${confirmed}`;
  }
  return `${currency.value} (ISO currency)`;
}

// ---------------------------------------------------------------- trader summary (2026-12-10)
// Plain language, each fact once; verified values only (anything else: "Not available"). Prices
// and spreads are on Trading and Markets, so they are not repeated here. The full MT5 detail
// follows in "Technical details" (open for administrators, closed for traders).
const NA = "Not available";
const verified = (report) => (report && report.status === "verified" ? report.value : null);
const pairName = (item) => {
  const s = String(item.symbol ?? item.broker_symbol ?? "");
  return /^[A-Z]{6}/.test(s) ? `${s.slice(0, 3)}/${s.slice(3, 6)}` : s;
};
const pipPoints = (digits) => (digits === 3 || digits === 5 ? 10 : 1);

function money(report, currency) {
  const v = verified(report);
  return v == null ? NA : `${decimal(v)}${currency ? ` ${currency}` : ""}`;
}

export function traderAccountSummary(summary, instruments, status, error) {
  const f = summary.account ?? {};
  const cur = verified(f.currency);
  const prov = summary.provenance ?? {};
  const used = verified(f.margin), equity = verified(f.equity), lev = verified(f.leverage);
  const usedShare = used && equity ? ` · ${decimal((used / equity) * 100, 1)}% of equity` : "";
  const unit = f.currency?.unit;
  const currencyNoteText = unit?.kind === "cent" ? `${cur} is US cents: 100 ${cur} = 1 ${unit.major}.` : cur ? `Amounts in ${cur}.` : "";
  const strip = [
    ["Balance", money(f.balance, cur)],
    ["Equity", money(f.equity, cur), "Balance plus open results"],
    ["Free margin", money(f.margin_free, cur), "Available for new trades"],
    ["Margin in use", money(f.margin, cur), usedShare.slice(3)],
    ["Leverage", lev == null ? NA : `1:${lev}`],
  ].map(([label, value, note]) => stat(label, esc(value), note ? esc(note) : "")).join("");

  const tradeOk = verified(f.trade_allowed) === true && verified(f.terminal_trade_allowed) !== false;
  const tradeKnown = verified(f.trade_allowed) != null;
  const age = state.account.receivedAt ? Math.round((Date.now() - state.account.receivedAt) / 1000) : null;
  const live = status === "LIVE";
  const problems = (summary.checks ?? []).filter((c) => c.status !== "consistent" && c.status !== "not_applicable");
  const type = prov.account_type ? `${String(prov.account_type)[0].toUpperCase()}${String(prov.account_type).slice(1)} account` : "";
  const statusRows = [
    [live ? "ok" : "warn", live ? `Up to date${age != null ? ` (updated ${age} s ago)` : ""}` : `Not live: last updated ${stampSeconds(summary.retrieved_at_utc)}${error ? ` · ${error.message || reasonText(error.reason)}` : ""}`],
    [prov.status === "established" ? "ok" : "warn", prov.status === "established" ? `${prov.company ?? "Broker"} · ${type || "account"} · ${prov.server ?? ""}` : "The account's identity could not be established"],
    [!tradeKnown ? "warn" : tradeOk ? "ok" : "bad", !tradeKnown ? "Whether trading is allowed is not known" : tradeOk ? "Trading is allowed on this account" : "Trading is not allowed on this account right now"],
    [problems.length ? "warn" : "ok", problems.length ? `Figures to check: ${problems.map((c) => c.check.replaceAll("_", " ")).join(", ")}` : "Account figures add up"],
  ].map(([tone, text]) => `<li class="acct-${tone}">${esc(text)}</li>`).join("");

  const level = f.margin_level?.status === "verified" ? `Your margin level is ${decimal(f.margin_level.value, 0)}%.` : "No margin is in use, so there is no margin level.";
  const call = verified(f.margin_so_call), so = verified(f.margin_so_so);
  const pct = verified(f.margin_so_mode) === "percent";
  const fmt = (v) => (v == null ? NA : pct ? `${decimal(v, 0)}%` : `${decimal(v)} ${cur ?? ""}`.trim());
  const safety = `<p>${esc(level)}</p><p class="muted">The broker warns you at a margin level of <strong>${esc(fmt(call))}</strong> and starts closing positions at <strong>${esc(fmt(so))}</strong>. Margin level is equity divided by margin in use.</p>`;

  const cards = (instruments?.instruments ?? []).map((item) => {
    const x = item.fields ?? {};
    const digits = verified(x.digits), tickSize = verified(x.tick_size), tickValue = verified(x.tick_value);
    const pipSize = verified(x.point) != null && digits != null ? verified(x.point) * pipPoints(digits) : null;
    const pipValue = pipSize != null && tickSize && tickValue != null ? (tickValue * pipSize) / tickSize : null;
    const mode = verified(x.trade_mode);
    const [tone, modeText] = mode === "full" ? ["ok", "Open for trading"] : mode === "close_only" ? ["warn", "Close only"] : mode == null ? ["warn", NA] : ["bad", "Trading disabled"];
    const vmin = verified(x.volume_min), vmax = verified(x.volume_max), vstep = verified(x.volume_step);
    const lots = vmin != null && vmax != null ? `${decimal(vmin, null)} to ${decimal(vmax, null)} lots${vstep != null ? `, steps of ${decimal(vstep, null)}` : ""}` : NA;
    const sl = verified(x.swap_long), ss = verified(x.swap_short), day = verified(x.swap_rollover3days);
    const swapUnit = String(verified(x.swap_mode) ?? "").replaceAll("_", " ");
    const fee = sl == null || ss == null ? NA : sl === 0 && ss === 0 ? "None" : `Long ${decimal(sl, null)} · short ${decimal(ss, null)} ${swapUnit} a night${day ? ` (three nights on ${String(day)[0].toUpperCase()}${String(day).slice(1)})` : ""}`;
    const stops = verified(x.stops_level);
    const stopText = stops == null ? NA : stops === 0 ? "No minimum" : `${stops} points (${decimal(stops / pipPoints(digits ?? 0), 1)} pips) from the price`;
    const rows = [
      ["Value of 1 pip", pipValue == null ? NA : `${decimal(pipValue)} ${cur ?? ""} per 1.00 lot`.trim()],
      ["Volume range", lots],
      ["Overnight fee", fee],
      ["Closest stop-loss", stopText],
    ].map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("");
    return `<article class="acct-instrument" data-instrument-card="${esc(item.symbol)}"><header><strong>${esc(pairName(item))}</strong><small>${esc(item.broker_symbol ?? "")}</small><span class="tr-pill ${tone}">${esc(modeText)}</span></header><dl>${rows}</dl></article>`;
  }).join("");

  return `<div class="tr-stats acct-strip" id="account-summary">${strip}</div>
    ${currencyNoteText ? `<p class="muted small acct-currency" id="account-currency">${esc(currencyNoteText)}</p>` : ""}
    <div class="acct-grid">
      <section class="panel"><div class="panel-head"><span class="panel-title">Account status</span></div><ul class="acct-status" id="account-status">${statusRows}</ul></section>
      <section class="panel"><div class="panel-head"><span class="panel-title">Margin safety</span></div><div class="acct-safety" id="account-safety">${safety}</div></section>
    </div>
    <section class="panel"><div class="panel-head"><span class="panel-title">Your instruments</span><span class="panel-meta">Prices and spreads are on the Trading page</span></div><div class="acct-instruments" id="account-instruments">${cards || `<p class="muted">${NA}</p>`}</div></section>`;
}

export function accountContent() {
  const { summary, instruments, status, error } = accountView();
  if (!summary) {
    const message = status === "LOADING" ? "Waiting for the first answer from MT5." : (error?.message || "MT5 account information is unavailable.");
    return `<section class="panel">${emptyState(status === "LOADING" ? "Loading account information" : "Account information unavailable", message, status === "LOADING" ? "" : "error-state")}</section>`;
  }
  const fields = summary.account ?? {};
  const provenance = summary.provenance ?? {};
  const age = state.account.receivedAt ? Math.round((Date.now() - state.account.receivedAt) / 1000) : null;
  const freshness = status === "LIVE"
    ? "Live: fetched from MT5 just now"
    : `Not live: last retrieved ${stampSeconds(summary.retrieved_at_utc)}${error ? ` · ${error.message || reasonText(error.reason)}` : summary.reason ? ` · ${reasonText(summary.reason)}` : ""}`;
  const cards = ACCOUNT_CARDS.map(([key, label]) => `<div class="stat" data-account-field="${key}"><div class="stat-label">${esc(label)}</div><div class="stat-value">${fieldMarkup(fields[key])}</div></div>`).join("")
    + `<div class="stat" data-account-field="freshness"><div class="stat-label">Data status</div><div class="stat-value">${statusBadge(status)}</div></div>`;
  const permissions = ACCOUNT_PERMISSIONS.map(([key, label]) => `<div class="info-row" data-account-field="${key}"><span>${esc(label)}</span><strong>${fieldMarkup(fields[key])}</strong></div>`).join("");
  const checks = (summary.checks ?? []).map((check) => `<div class="info-row" data-check="${esc(check.check)}"><span>${esc(check.check.replaceAll("_", " "))}</span><strong class="check-${esc(check.status)}">${esc(check.status.replaceAll("_", " "))}<small> · ${esc(check.detail)}</small></strong></div>`).join("");
  const sourceRows = [
    ["Broker", provenance.company ?? "—"], ["Trade server", provenance.server ?? "—"], ["Account type", provenance.account_type ?? "—"],
    ["Provenance", provenance.status === "established" ? "Established (identity re-checked after the read)" : `Not established: ${provenance.reason ?? "unknown"}`],
    ["Retrieved", `${stampSeconds(summary.retrieved_at_utc)}${age !== null ? ` · received ${age} s ago` : ""}`],
    ["Freshness", freshness],
    ["Account validation", String(summary.validation ?? "—").replaceAll("_", " ")],
  ];
  const sources = sourceRows.map(([label, value]) => `<div class="info-row"><span>${esc(label)}</span><strong>${esc(value)}</strong></div>`).join("");
  const note = currencyNote(fields.currency);
  const open = state.account.technicalOpen ?? isAdmin();
  return `${traderAccountSummary(summary, instruments, status, error)}
    <details class="disclosure acct-technical" id="account-technical"${open ? " open" : ""}><summary>Technical details from MT5</summary>
    <div class="stats-strip account-strip" id="account-overview">${cards}</div>
    <div class="account-grid">
      <section class="panel"><div class="panel-head"><span class="panel-title">Source &amp; freshness</span><span class="panel-meta">${provenance.status === "established" ? "PROVENANCE ESTABLISHED" : "PROVENANCE NOT ESTABLISHED"}</span></div><div class="info-list" id="account-source">${sources}${note ? `<div class="info-row"><span>Currency unit</span><strong id="account-currency-note">${esc(note)}</strong></div>` : ""}</div></section>
      <section class="panel"><div class="panel-head"><span class="panel-title">Permissions &amp; margin rules</span><span class="panel-meta">AS REPORTED BY MT5</span></div><div class="info-list" id="account-permissions">${permissions}</div></section>
      <section class="panel"><div class="panel-head"><span class="panel-title">Consistency checks</span><span class="panel-meta">ACCOUNT</span></div><div class="info-list" id="account-checks">${checks || '<div class="info-row"><span>No checks</span><strong>—</strong></div>'}</div></section>
    </div>
    ${instrumentsMarkup(instruments, status)}
    <div class="panel-note account-note">Read-only. Account and symbol values are read one after another on one MT5 connection (not atomically); each has its own retrieval time. Tick values are point-in-time, in the account currency.</div></details>`;
}

export function instrumentsMarkup(payload, status) {
  const items = payload?.instruments ?? [];
  if (!items.length) return `<section class="panel"><div class="panel-head"><span class="panel-title">Instrument specifications</span></div>${emptyState("No instrument data", "The broker specifications are unavailable.", "error-state")}</section>`;
  const head = `<tr><th>Field</th>${items.map((item) => `<th data-instrument="${esc(item.symbol)}">${esc(item.broker_symbol ?? item.symbol)} ${validationChip(item.validation)}</th>`).join("")}</tr>`;
  const row = (label, key, cell) => `<tr data-row="${esc(key)}"><td class="field-name">${esc(label)}</td>${items.map((item) => `<td>${cell(item)}</td>`).join("")}</tr>`;
  const groups = INSTRUMENT_ROWS.map(([group, rows]) => `<tr class="group-row"><td colspan="${items.length + 1}">${esc(group)}</td></tr>${rows.map(([key, label]) => row(label, key, (item) => (item.fields && Object.keys(item.fields).length ? fieldMarkup(item.fields[key]) : fieldMarkup(null)))).join("")}`).join("");
  const quotes = `<tr class="group-row"><td colspan="${items.length + 1}">Current quote</td></tr>${QUOTE_ROWS.map(([key, label]) => row(label, key, (item) => fieldMarkup(item.quote?.[key]))).join("")}`
    + row("Quote freshness", "quote_freshness", (item) => statusBadge(status === "LIVE" ? (item.quote?.freshness ?? "UNAVAILABLE") : status === "LOADING" ? "LOADING" : "CACHED", item.quote?.quote_age_seconds != null ? `${item.quote.quote_age_seconds} s` : ""))
    + row("Retrieved", "retrieved", (item) => esc(stampSeconds(item.retrieved_at_utc)))
    + row("Checks", "checks", (item) => esc((item.checks ?? []).filter((check) => check.status !== "consistent").map((check) => `${check.check.replaceAll("_", " ")}: ${check.status.replaceAll("_", " ")}`).join("; ") || "all consistent"));
  return `<section class="panel"><div class="panel-head"><span class="panel-title">Instrument specifications</span><span class="panel-meta">FROM THE CONNECTED BROKER · ${items.length} SYMBOLS</span></div><div class="table-scroll"><table class="data-table instrument-table" id="instrument-table"><thead>${head}</thead><tbody>${groups}${quotes}</tbody></table></div></section>`;
}

export function accountPage() {
  // Administrators keep the freshness badge in the heading; for traders freshness is one line in
  // Account status (the status bar already shows the market-data state).
  const badge = isAdmin() ? `<span id="account-heading-badge">${statusBadge(accountView().status)}</span>` : "";
  return `${pageHeading("Account & Instruments", "Your trading account and the conditions for each instrument, read from MetaTrader 5", badge)}<div id="account-content">${accountContent()}</div>`;
}

// The disclosure keeps its open/closed state across the periodic refresh.
document.addEventListener("toggle", (event) => {
  if (event.target?.id === "account-technical") state.account.technicalOpen = event.target.open;
}, true);

export function renderAccount() {
  if (state.page !== "account") return;
  setInner(document.querySelector("#account-heading-badge"), statusBadge(accountView().status));
  setInner(document.querySelector("#account-content"), accountContent());
}

export async function refreshAccount(poller) {
  const seq = ++state.account.seq;
  const summary = await fetchJson("/api/account/summary", poller, POLL.accountTimeoutMs);
  if (summary.aborted || seq !== state.account.seq) return "aborted";
  const instruments = summary.error ? summary : await fetchJson("/api/account/instruments", poller, POLL.accountTimeoutMs);
  if (instruments.aborted || seq !== state.account.seq) return "aborted";
  const valid = (payload) => typeof payload?.status === "string" && "provenance" in payload;
  const error = summary.error ?? instruments.error
    ?? (valid(summary.payload) && valid(instruments.payload) && Array.isArray(instruments.payload.instruments) ? null : malformed());
  if (error) {
    state.account.error = error; // earlier values stay, shown as not live
  } else {
    state.account.summary = summary.payload;
    state.account.instruments = instruments.payload;
    state.account.receivedAt = Date.now();
    state.account.error = null;
  }
  renderAccount();
  return !error;
}

export const accountInterval = () => (accountView().status === "LIVE" ? POLL.accountMs : POLL.quietAccountMs);
export const accountActive = () => state.page === "account";
