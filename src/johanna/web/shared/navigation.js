import { ADMIN_SECTIONS, NAVBAR, TRADER_SECTIONS, sectionOf, state, workspaceOf } from "./state.js";
import { STATUS_HELP, clockTime, esc, statusBadge } from "./format.js";
import { connection, marketStatus, quoteView, quotesProblemText } from "./status.js";
import { syncAnalysisPolling } from "./analysis.js";
import { isAdmin, session } from "./session.js";
import { dialogOpen, svgIcon } from "./ui.js";
import { accountActive } from "../trader/account.js";
import { riskActive } from "../admin/risk.js";
import { decisionsActive } from "../trader/decisions.js";
import { loadTrades } from "../trader/trades.js";
import { loadShadow } from "../admin/shadow.js";
import { loadGuardrailsLive } from "../trader/guardrails.js";
import { loadPositionsLive } from "../trader/positions.js";
import { OPS_PAGES, loadOps } from "../admin/control.js";
import { loadOverview } from "../admin/market_ops.js";
import { loadHome, refreshHomeLive } from "../trader/home.js";
import { CONFIG_PAGES, loadConfiguration } from "../admin/configuration.js";
import { loadUsers } from "../admin/users.js";
import { loadAudit } from "../admin/audit.js";
import { loadAdminHome, refreshAdminLive } from "../admin/admin_home.js";
import { loadEngineFlow } from "../admin/engine_flow.js";
import { render } from "./pages.js";
import { livePolling } from "./polling.js";
import { isWorkspacePage, loadWorkspacePage } from "./workspace.js";
import { control, loadControl, renderAutonomy } from "./autonomy.js";
import { applySetupLock } from "./setup_gate.js";

const CONTROL_PAGES = new Set(["trading", "agent", "guardrails"]);

// The sections this account may open (display only: the backend refuses the rest anyway).
export const allowedSections = () => (isAdmin() ? [...TRADER_SECTIONS, ...ADMIN_SECTIONS] : TRADER_SECTIONS);
export const pageAllowed = (page) => allowedSections().some((section) => section.pages.some(([id]) => id === page));
export const homePage = () => (isAdmin() ? "admin" : "overview");

// Floating glass navbar: five destinations of the current workspace plus More. A destination is
// current when the page belongs to its section; the indicator slides under the current item.
export function renderNavigation() {
  const workspace = isAdmin() ? workspaceOf(state.page) : "trader";
  const items = NAVBAR[workspace];
  const current = sectionOf(state.page).id;
  const navbar = document.querySelector("#navbar");
  if (navbar) {
    // The exact page wins (Trading and Opportunities share a section), then the section.
    const exact = items.findIndex(([page]) => page === state.page);
    const currentIndex = exact >= 0 ? exact : items.findIndex(([page]) => sectionOf(page).id === current);
    navbar.dataset.workspace = workspace;
    navbar.innerHTML = `<span class="nav-indicator" aria-hidden="true"></span>${items.map(([page, label, glyph], index) => {
      const on = index === currentIndex;
      return `<button class="navbar-item" type="button" data-nav-target="${esc(page)}" data-index="${index}"${on ? ' aria-current="page"' : ""} aria-label="${esc(label)}" title="${esc(label)} (Alt+${index + 1})">${svgIcon(glyph)}<span class="navbar-label">${esc(label)}</span></button>`;
    }).join("")}<button class="navbar-item" type="button" data-sheet-toggle aria-haspopup="dialog" aria-expanded="${sheetOpen()}" aria-controls="workspace-sheet"${currentIndex < 0 ? ' data-more-current="true"' : ""} aria-label="More pages" title="More (Alt+6)">${svgIcon("more")}<span class="navbar-label">More</span></button>`;
    positionIndicator(currentIndex < 0 ? items.length : currentIndex);
  }
  renderSheet(current);
  applySetupLock();
}

function positionIndicator(index) {
  const navbar = document.querySelector("#navbar");
  const indicator = navbar?.querySelector(".nav-indicator");
  const target = navbar?.querySelectorAll(".navbar-item")[index];
  if (!indicator || !target) return;
  requestAnimationFrame(() => {
    indicator.style.width = `${target.offsetWidth}px`;
    indicator.style.transform = `translateX(${target.offsetLeft}px)`;
    indicator.dataset.ready = "true";
  });
}

// The More sheet lists every page this account may open, grouped by section. #primary-nav keeps
// one [data-page] control per page (aria-current on the open one).
function renderSheet(current) {
  const nav = document.querySelector("#primary-nav");
  if (!nav) return;
  const group = (section) => `<div class="nav-group${ADMIN_SECTIONS.includes(section) ? " admin-group" : ""}${section.id === current ? " current" : ""}" data-nav-section="${esc(section.id)}">
      <div class="nav-group-head">${svgIcon(section.glyph)}<span>${esc(section.label)}</span></div>
      ${section.pages.map(([id, label]) => `<button class="nav-link" type="button" data-page="${esc(id)}"${state.page === id ? ' aria-current="page"' : ""}>${esc(label)}</button>`).join("")}
    </div>`;
  const trader = TRADER_SECTIONS.map(group).join("");
  const admin = isAdmin() ? `<div class="sheet-divider"><span>Administration</span></div>${ADMIN_SECTIONS.map(group).join("")}` : "";
  nav.innerHTML = `<div class="sheet-heading"><span>Trader workspace</span></div>${trader}${admin}`;
}

export const sheetOpen = () => document.querySelector("#workspace-sheet")?.dataset.open === "true";
export function setSheet(open) {
  const sheet = document.querySelector("#workspace-sheet");
  if (!sheet) return;
  sheet.dataset.open = String(open);
  sheet.hidden = !open;
  document.querySelector("[data-sheet-toggle]")?.setAttribute("aria-expanded", String(open));
  if (open) sheet.querySelector('[aria-current="page"], .nav-link')?.focus();
  else document.querySelector("[data-sheet-toggle]")?.focus({ preventScroll: true });
}

// Alt+1..6 open the navbar destinations; arrows move between navbar items; Escape closes the
// sheet. Nothing fires while a dialog is open or the user is typing.
export function navigationKeys(event) {
  if (dialogOpen() || !session.authenticated) return false;
  if (event.key === "Escape" && sheetOpen()) {
    setSheet(false);
    return true;
  }
  const typing = event.target.closest?.("input, select, textarea, [contenteditable]");
  if (event.altKey && !event.ctrlKey && !event.metaKey && /^[1-6]$/.test(event.key) && !typing) {
    const buttons = [...document.querySelectorAll("#navbar .navbar-item")];
    buttons[Number(event.key) - 1]?.click();
    event.preventDefault();
    return true;
  }
  const item = event.target.closest?.("#navbar .navbar-item");
  if (item && (event.key === "ArrowRight" || event.key === "ArrowLeft")) {
    const buttons = [...document.querySelectorAll("#navbar .navbar-item")];
    const next = (buttons.indexOf(item) + (event.key === "ArrowRight" ? 1 : -1) + buttons.length) % buttons.length;
    buttons[next].focus();
    event.preventDefault();
    return true;
  }
  return false;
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
  const top = document.querySelector("#top-status");
  if (top) {
    top.innerHTML = `
    <div class="status-item app-status"><span class="state-dot ${appOnline ? healthDot : ""}"></span>Application <strong>${appOnline ? (status?.health === "ok" ? "Online" : "Degraded") : "Offline"}</strong></div>
    <div class="status-item market-status" title="${esc(STATUS_HELP[market] ?? "")}">Market data ${statusBadge(market, quotesProblemText())}${server ? `<strong class="server-name">${esc(server)}</strong>` : ""}</div>
    <div class="status-item execution-status" title="${esc(executionNote)}">Execution <strong>${esc(executionLabel)}</strong></div>
    <div class="status-item last-update">Last quote <strong>${lastQuote ? esc(clockTime(lastQuote)) : "—"}</strong></div>`;
  }
  // Operating mode as the backend reports it (shared/autonomy.js); never from a saved preference.
  renderAutonomy();
  renderProfile();
  refreshHomeLive();
  refreshAdminLive();
}

export function renderProfile() {
  const user = session.user;
  const button = document.querySelector("#profile-button");
  if (!button || !user) return;
  const name = user.display_name || user.username;
  const initials = name.split(/[\s._@-]+/).filter(Boolean).slice(0, 2).map((part) => part[0].toUpperCase()).join("") || "J";
  button.querySelector(".avatar").textContent = initials;
  button.querySelector(".profile-name").textContent = name;
  button.querySelector(".profile-role").textContent = user.role === "ADMINISTRATOR" ? "Administrator" : "Trader";
  const menu = document.querySelector("#profile-menu");
  if (menu) {
    menu.querySelector(".profile-menu-name").textContent = name;
    menu.querySelector(".profile-menu-user").textContent = user.username;
    const swap = menu.querySelector("[data-workspace-switch]");
    swap.hidden = user.role !== "ADMINISTRATOR";
    const inAdmin = workspaceOf(state.page) === "admin";
    swap.dataset.workspaceSwitch = inAdmin ? "overview" : "admin";
    swap.querySelector("span").textContent = inAdmin ? "Open Trader workspace" : "Open Admin workspace";
  }
  const band = document.querySelector("#admin-band");
  if (band) band.hidden = !(user.role === "ADMINISTRATOR" && workspaceOf(state.page) === "admin");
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
// Administrator-only endpoints are requested only for administrators.
export function loadPageData(page) {
  if (!pageAllowed(page)) return;
  if (page === "history" || page === "performance" || page === "positions") loadTrades();
  if (page === "analytics") loadShadow();
  if (OPS_PAGES.has(page) || page === "admin") loadOps();
  if (page === "overview") loadHome();
  if (page === "guardrails") loadGuardrailsLive();
  if (page === "positions") loadPositionsLive();
  if (page === "market-ops" || page === "agent" || page === "performance") loadOverview();
  // Saved vs active configuration and the session schedule: no MT5 read.
  if (page === "market-ops" || page === "admin" || page === "agent" || page === "guardrails" || CONFIG_PAGES.has(page)) loadConfiguration();
  if (page === "admin") loadAdminHome();
  if (page === "engine-flow") loadEngineFlow();
  if (page === "users" || page === "admin") loadUsers();
  if (page === "audit" || page === "admin") loadAudit();
  // Workspace pages (Trading, News, Notebook, Intelligence, ...): one load per page open.
  if (isWorkspacePage(page)) loadWorkspacePage(page);
  // The operating mode in the topbar: read once, then again only on the pages that show it
  // (mode actions update it in place). Never periodic.
  if (!control.state || CONTROL_PAGES.has(page)) loadControl();
}
