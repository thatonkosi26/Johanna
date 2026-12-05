import { NAV_SECTIONS, sectionOf, state } from "./state.js";
import { STATUS_HELP, clockTime, esc, icon, statusBadge, tz } from "./format.js";
import { connection, marketStatus, quoteView, quotesProblemText } from "./status.js";
import { syncAnalysisPolling } from "./analysis.js";
import { accountActive } from "./account.js";
import { riskActive } from "./risk.js";
import { decisionsActive } from "./decisions.js";
import { loadTrades } from "./trades.js";
import { loadShadow } from "./shadow.js";
import { OPS_PAGES, loadOps } from "./control.js";
import { loadOverview } from "./overview.js";
import { CONFIG_PAGES, loadConfiguration } from "./configuration.js";
import { render } from "./pages.js";
import { livePolling } from "./polling.js";

// Redesign navigation: eight destinations. A destination with several pages shows them as
// sub-items under its head while it is current (expanded sidebar) and as workspace tabs on the page.
// Every page keeps its own [data-page] id; a section head carries data-nav-head (never a second
// data-page), so each page id matches exactly one control.
export function renderNavigation() {
  const current = sectionOf(state.page);
  const link = (id, label, cls, iconPath) => `<button class="nav-link ${cls} ${state.page === id ? "active" : ""}" data-page="${id}" title="${label}" ${state.page === id ? 'aria-current="page"' : ""}>${iconPath ? icon(iconPath) : ""}<span>${label}</span></button>`;
  document.querySelector("#primary-nav").innerHTML = NAV_SECTIONS.map((section) => {
    const isCurrent = section.id === current.id;
    if (section.pages.length === 1) {
      const [id] = section.pages[0];
      return `<div class="nav-section ${isCurrent ? "current" : ""}" data-nav-section="${section.id}">${link(id, section.label, "nav-section-link", section.icon)}</div>`;
    }
    return `<div class="nav-section ${isCurrent ? "current" : ""}" data-nav-section="${section.id}">
      <button class="nav-link section-head ${isCurrent ? "current" : ""}" type="button" data-nav-head="${section.id}" title="${section.label}" aria-expanded="${isCurrent}">${icon(section.icon)}<span>${section.label}</span></button>
      <div class="nav-sub" role="group" aria-label="${section.label}">${section.pages.map(([id, label]) => link(id, label, "nav-sub-link")).join("")}</div></div>`;
  }).join("");
  applySidebarState();
}

// The collapsed icon rail is a per-browser convenience (localStorage); the page works without it.
const SIDEBAR_KEY = "johanna.sidebar.collapsed.v1";
export function sidebarCollapsed() {
  try { return window.localStorage.getItem(SIDEBAR_KEY) === "1"; } catch { return false; }
}
export function setSidebarCollapsed(collapsed) {
  try { window.localStorage.setItem(SIDEBAR_KEY, collapsed ? "1" : "0"); } catch { /* not stored */ }
  applySidebarState(collapsed);
}
export function applySidebarState(collapsed = sidebarCollapsed()) {
  document.querySelector("#app-shell")?.classList.toggle("nav-collapsed", collapsed);
  const button = document.querySelector("#nav-collapse");
  if (button) {
    button.setAttribute("aria-expanded", String(!collapsed));
    button.title = collapsed ? "Expand navigation" : "Collapse navigation";
    const label = button.querySelector("span");
    if (label) label.textContent = collapsed ? "Expand" : "Collapse";
  }
}

export function renderTopbar() {
  const status = state.data?.status;
  const appOnline = status?.state === "running";
  // B7.2: execution is shown as the backend reports it (never inferred from a saved preference).
  const executionLabel = status?.autonomous_execution_active === true ? "ACTIVE" : "Disabled";
  const executionNote = status?.autonomous_execution_preference
    ? "A previously saved preference exists; autonomous execution is not available and stays disabled."
    : "Johanna does not execute trades.";
  const healthDot = status?.health === "ok" ? "online" : status?.health === "degraded" ? "error" : "";
  const market = marketStatus();
  const server = connection().server?.server;
  const lastQuote = quoteView()?.quotes?.map((row) => row.fetched_at_utc).filter(Boolean).sort().at(-1);
  document.querySelector("#top-status").innerHTML = `
    <div class="status-item app-status"><span class="state-dot ${appOnline ? healthDot : ""}"></span>Application <strong>${appOnline ? (status?.health === "ok" ? "Online" : "Degraded") : "Offline"}</strong></div>
    <div class="status-item market-status" title="${esc(STATUS_HELP[market] ?? "")}">Market data ${statusBadge(market, quotesProblemText())}${server ? `<strong class="server-name">${esc(server)}</strong>` : ""}</div>
    <div class="status-item execution-status" title="${esc(executionNote)}">Execution <strong>${esc(executionLabel)}</strong></div>
    <div class="status-item last-update">Last quote <strong>${lastQuote ? esc(clockTime(lastQuote)) : "—"}</strong></div>`;
  // Effective mode is manual: autonomous operation is not implemented (a saved preference has no effect).
  const modeLabel = document.querySelector("#mode-label");
  modeLabel.textContent = "MANUAL";
  modeLabel.title = status?.trading_mode && status.trading_mode !== "manual" ? `Saved preference "${status.trading_mode}" has no effect: autonomous operation is not available.` : "Manual operation";
  document.querySelector("#sidebar-dot").className = `state-dot ${appOnline ? healthDot : ""}`;
  document.querySelector("#sidebar-state").textContent = !appOnline
    ? "Application offline"
    : status?.health === "ok" ? "Application online" : "Application degraded";
  document.querySelector("#footer-clock").textContent = new Intl.DateTimeFormat(undefined, { timeZone: tz(), dateStyle: "medium", timeStyle: "short" }).format(new Date());
}

export function showPage(page) {
  state.page = page;
  render();
  syncAnalysisPolling();
  // Account polling exists only while the Account & Broker page is open.
  if (accountActive()) livePolling.account.now();
  else livePolling.account.suspend();
  if (riskActive()) livePolling.risk.now();
  else livePolling.risk.suspend();
  if (decisionsActive()) livePolling.decisions.now();
  else livePolling.decisions.suspend();
  loadPageData(page);
  window.scrollTo({ top: 0, behavior: "smooth" });
}

// On-demand loads for pages without a poller (one request set per page open; never periodic).
export function loadPageData(page) {
  if (page === "history") loadTrades();
  if (page === "analytics") loadShadow();
  if (OPS_PAGES.has(page)) loadOps();
  if (page === "overview") loadOverview();
  // Saved vs active configuration and the session schedule: no MT5 read.
  if (page === "overview" || CONFIG_PAGES.has(page)) loadConfiguration();
}
