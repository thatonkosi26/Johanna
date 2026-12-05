import { hooks } from "./modules/hooks.js";
import { ANALYSIS_EXPIRE_MS, MAX_WATCHLIST, POLL, ROUTE_ALIASES, pageFromHash, state } from "./modules/state.js";
import { prefs, price, setInner, stampSeconds } from "./modules/format.js";
import { CHART_PAD, candleAtX, candleEvidence, chartData, chartGeometry, chartKey, chartViewState, drawChart, goLive, mergeBars, renderChartArea } from "./modules/chart.js";
import { analysisInterval, analysisStatus, refreshAnalysis } from "./modules/analysis.js";
import { ANNOTATION_KEYS, annotationMenuMarkup, drawOverlay, overlayModel, overlayState, overlayToggleMarkup, setAnnotationMenu, setAnnotations, setOverlay } from "./modules/overlay.js";
import { ANNOTATION_STRATEGIES, setStrategyFilter, strategyFilter, strategyFilterMarkup } from "./modules/strategies.js";
import { confirmDecisionLink, decisionLinkMarkup, loadTrades, lots, openDecisionLink, renderDecisionLink, renderTrades, tradeAction } from "./modules/trades.js";
import { loadShadow, loadShadowIntents, renderPerformanceManual, selectIntent } from "./modules/shadow.js";
import { loadOps } from "./modules/control.js";
import { loadOverview, overviewCards } from "./modules/overview.js";
import { applyTheme, render, systemDark } from "./modules/pages.js";
import { loadDashboard, savePreferences, showSaveMessage } from "./modules/data.js";
import { checkExpiry, livePolling, livePollingState, loadBars, loadQuotes, startLivePolling, stopLivePolling } from "./modules/polling.js";
import { applySidebarState, loadPageData, renderNavigation, renderTopbar, setSidebarCollapsed, showPage, sidebarCollapsed } from "./modules/navigation.js";
import { cancelSave, confirmSave, discardDraft, onConfigInput, requestSave, sessionClock, startSessionClock, useApprovedProfile } from "./modules/configuration.js";
import { closeDrawer, openStrategyDrawer } from "./modules/strategies.js";
import { closeDecisionDetail, openDecisionDetail } from "./modules/decisions.js";
import { setRiskStrategy } from "./modules/risk.js";
import { renderDecisionCycle, runDecisionCycle, setCyclePair, setResearchTimeframe } from "./modules/decision_cycle.js";
import { NAV_SECTIONS } from "./modules/state.js";

// Late-bound references keeping the module graph acyclic (modules/hooks.js).
Object.assign(hooks, { renderOverviewCards: () => { if (state.page === "overview") setInner(document.querySelector("#overview-cards"), overviewCards()); }, annotationMenuMarkup, decisionLinkMarkup, drawOverlay, livePolling, overlayToggleMarkup, renderChartArea, renderNavigation, renderTopbar, strategyFilterMarkup });
// Diagnostics used by the browser tests (formerly page globals); read-only use.
Object.assign(window, { sessionClock, ANNOTATION_STRATEGIES, strategyFilter, ANALYSIS_EXPIRE_MS, analysisStatus, loadQuotes, POLL, state, prefs, price, chartKey, candleEvidence, mergeBars, chartData, renderChartArea, CHART_PAD, chartGeometry, drawChart, candleAtX, chartViewState, overlayModel, overlayState, analysisInterval, stampSeconds, refreshAnalysis, lots, savePreferences, loadDashboard, checkExpiry, livePolling, startLivePolling, stopLivePolling, livePollingState, loadBars });

// ---------------------------------------------------------------- events
document.addEventListener("click", async (event) => {
  // Annotations dropdown: toggle, select/clear all, close on any click outside it.
  if (event.target.closest("[data-annotation-menu]")) return setAnnotationMenu(!state.overlay.menuOpen);
  const all = event.target.closest("[data-annotation-all]");
  if (all) return setAnnotations(Object.fromEntries(ANNOTATION_KEYS.map((key) => [key, all.dataset.annotationAll === "1"])));
  if (state.overlay.menuOpen && !event.target.closest(".annotation-menu")) setAnnotationMenu(false);
  const overlayMode = event.target.closest("[data-overlay-mode]");
  if (overlayMode) return setOverlay(overlayMode.dataset.overlayMode === "analysis");
  // Redesign shell: collapse the sidebar; a section head opens its destination's first page.
  if (event.target.closest("#nav-collapse")) return setSidebarCollapsed(!sidebarCollapsed());
  const head = event.target.closest("[data-nav-head]");
  if (head) {
    const section = NAV_SECTIONS.find((s) => s.id === head.dataset.navHead);
    if (section) window.location.hash = section.pages[0][0];
    return;
  }
  // Configuration: explicit actions only (nothing is saved without confirmation).
  const cfgAction = event.target.closest("[data-cfg-action]")?.dataset.cfgAction;
  if (cfgAction === "save") return requestSave();
  if (cfgAction === "confirm") return confirmSave();
  if (cfgAction === "cancel") return cancelSave();
  if (cfgAction === "discard") return discardDraft();
  if (cfgAction === "approved") return useApprovedProfile();
  // Strategies: evidence in a side drawer.
  const drawerOpen = event.target.closest("[data-strategy-drawer]");
  if (drawerOpen) return openStrategyDrawer(drawerOpen.dataset.strategyDrawer);
  if (event.target.closest("[data-drawer-close]")) return closeDrawer();
  // R-Phase 4/5: one explicit decision cycle per click (no polling, never an order).
  if (event.target.closest("[data-decision-run]")) return runDecisionCycle();
  const nav = event.target.closest("[data-page]");
  if (nav) {
    document.querySelector("#sidebar").classList.remove("open");
    document.querySelector("#mobile-scrim").classList.remove("visible");
    if (window.location.hash !== `#${nav.dataset.page}`) window.location.hash = nav.dataset.page;
    else showPage(nav.dataset.page);
    return;
  }
  // B7.2: the shadow scheduler is read-only in this application (no POST is ever sent).
  if (event.target.closest("[data-ops-refresh]")) {
    loadOps();
    if (state.page === "overview") loadOverview();
    return;
  }
  if (event.target.closest("#shadow-refresh")) { state.shadow.message = ""; return loadShadow(); }
  if (event.target.closest("[data-perf-load-trades]")) { await loadTrades(); return renderPerformanceManual(); }
  const intentRow = event.target.closest("[data-intent]");
  if (intentRow) return selectIntent(intentRow.dataset.intent);
  const tradeButton = event.target.closest("[data-trade-action]");
  if (tradeButton) return tradeAction(tradeButton);
  const tradeOpen = event.target.closest("[data-trade-open]");
  if (tradeOpen) {
    state.trades.selected = tradeOpen.dataset.tradeOpen;
    state.trades.detail = null;
    state.trades.message = "";
    renderTrades();
    return loadTrades();
  }
  if (event.target.closest("#trades-refresh")) { state.trades.message = ""; return loadTrades(); }
  // Decision Log: one decision's recorded detail (read-only).
  const decisionDetail = event.target.closest("[data-decision-detail]");
  if (decisionDetail) return openDecisionDetail(decisionDetail.dataset.decisionDetail);
  if (event.target.closest("[data-decision-detail-close]")) return closeDecisionDetail();
  const linkDecision = event.target.closest("[data-link-decision]");
  if (linkDecision) return openDecisionLink(linkDecision);
  if (event.target.closest("[data-link-confirm]")) return confirmDecisionLink();
  if (event.target.closest("[data-link-cancel]")) { state.trades.link = null; return renderDecisionLink(); }
  const selectSymbol = event.target.closest("[data-select-symbol]");
  if (selectSymbol) return savePreferences({ selected_currency_pair: selectSymbol.dataset.selectSymbol });
  if (event.target.closest("#go-live")) return goLive();
  if (event.target.closest("#retry")) return loadDashboard();
  if (event.target.closest("#monitor-toggle")) return savePreferences({ market_monitoring_enabled: !prefs().market_monitoring_enabled });
  // B7.2: the autonomous-execution preference is never written by the UI (no control exists).
  if (event.target.closest("#add-pair")) {
    const input = document.querySelector("#watchlist-input");
    const pair = input?.value.trim().toUpperCase();
    if (!pair) return;
    const current = prefs().currency_pair_watchlist ?? [];
    if (current.includes(pair)) input.value = "";
    else if (current.length >= MAX_WATCHLIST) showSaveMessage(`Could not add ${pair}: the watchlist is limited to ${MAX_WATCHLIST} pairs. Remove one first.`);
    else await savePreferences({ currency_pair_watchlist: [...current, pair] });
  }
  const removePair = event.target.closest("[data-remove-symbol]");
  if (removePair) {
    const current = prefs().currency_pair_watchlist ?? [];
    const watchlist = current.filter((symbol) => symbol !== removePair.dataset.removeSymbol);
    const update = { currency_pair_watchlist: watchlist };
    if (prefs().selected_currency_pair === removePair.dataset.removeSymbol && watchlist.length) {
      update.selected_currency_pair = watchlist[0];
    }
    await savePreferences(update);
  }
  if (event.target.closest("#mobile-menu")) {
    const open = document.querySelector("#sidebar").classList.toggle("open");
    document.querySelector("#mobile-menu").setAttribute("aria-expanded", String(open));
    document.querySelector("#mobile-scrim").classList.toggle("visible", open);
  }
  if (event.target.closest("#mobile-scrim")) {
    document.querySelector("#sidebar").classList.remove("open");
    document.querySelector("#mobile-scrim").classList.remove("visible");
  }
});

// The only keyboard shortcut: Escape closes the Annotations dropdown (one listener, never added
// again; the page's CSP forbids inline handlers).
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && state.drawer) return closeDrawer();
  if (event.key === "Tab" && state.drawer) {
    const drawer = document.querySelector("#strategy-drawer");
    const focusable = [...drawer.querySelectorAll('a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])')]
      .filter((element) => !element.hasAttribute("hidden") && element.getAttribute("aria-hidden") !== "true");
    if (!focusable.length) {
      event.preventDefault();
      drawer.focus();
      return;
    }
    const first = focusable[0];
    const last = focusable.at(-1);
    if (!drawer.contains(document.activeElement)) {
      event.preventDefault();
      first.focus();
    } else if (event.shiftKey && document.activeElement === first) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && document.activeElement === last) {
      event.preventDefault();
      first.focus();
    }
    return;
  }
  if (event.key === "Escape" && state.overlay.menuOpen) {
    setAnnotationMenu(false);
    document.querySelector("[data-annotation-menu]")?.focus();
  }
});

document.addEventListener("change", (event) => {
  if (event.target.closest?.("[data-cfg-field]")) return onConfigInput(event.target);
  const annotation = event.target.closest?.("[data-annotation-key]");
  if (annotation) return setAnnotations({ [annotation.dataset.annotationKey]: annotation.checked });
  // The strategy filter is separate: it never changes the annotation tickboxes.
  const strategy = event.target.closest?.("[data-strategy-filter]");
  if (strategy) return setStrategyFilter(strategy.value, () => { if (state.overlay.enabled) drawOverlay(); });
  if (event.target.id === "risk-strategy-select") return setRiskStrategy(event.target.value);
  const research = event.target.closest?.("[data-cycle-research]");
  if (research) { setResearchTimeframe(research.dataset.cycleResearch, research.checked); return renderDecisionCycle(); }
  const cyclePair = event.target.closest?.("[data-cycle-pair]");
  if (cyclePair) { setCyclePair(cyclePair.dataset.cyclePair, cyclePair.checked); return renderDecisionCycle(); }
  if (event.target.id === "pair-select") savePreferences({ selected_currency_pair: event.target.value });
  if (event.target.id === "timeframe-select" || event.target.id === "settings-timeframe") savePreferences({ selected_chart_timeframe: event.target.value });
  if (event.target.id === "theme-select") savePreferences({ theme: event.target.value });
  if (event.target.id === "timezone-select") savePreferences({ user_timezone: event.target.value });
  const intentFilter = event.target.closest?.("[data-intent-filter]");
  if (intentFilter) {
    state.shadow.intentFilters[intentFilter.dataset.intentFilter] = intentFilter.value;
    state.shadow.selectedIntent = null;
    state.shadow.intentDetail = null;
    loadShadowIntents();
  }
});

systemDark.addEventListener("change", () => { if (prefs().theme === "system") render(); });
// Saved links to removed or section-level ids land on their target page; the address shows it.
function canonicalPage() {
  const page = pageFromHash();
  const raw = window.location.hash.replace(/^#/, "");
  if (raw && raw !== page && ROUTE_ALIASES[raw]) window.history.replaceState(null, "", `#${page}`);
  return page;
}
let workspaceStarted = false;
function enterWorkspace() {
  // Remove the public page entirely (not only hide it): its <main> and sign-in form must not
  // remain in the document behind the workspace.
  const publicRoot = document.querySelector("#public-root");
  publicRoot.hidden = true;
  publicRoot.replaceChildren();
  document.querySelector("#app-shell").hidden = false;
  state.page = canonicalPage();
  if (workspaceStarted) {
    showPage(state.page);
    return;
  }
  workspaceStarted = true;
  applySidebarState();
  startSessionClock();
  loadDashboard().then(() => { startLivePolling(); loadPageData(state.page); });
}
function routeChanged() {
  const route = window.location.hash.slice(1);
  if (isPublicRoute(route)) {
    renderPublicRoute(route);
    return;
  }
  if (["features", "intelligence", "safeguards"].includes(route) && !document.querySelector("#public-root").hidden) return;
  if (!hasDemoSession()) {
    window.location.hash = "signin";
    return;
  }
  enterWorkspace();
}
window.addEventListener("hashchange", routeChanged);
window.addEventListener("resize", () => drawChart());
// Live data is requested only while this page is open and visible (see startLivePolling).
window.addEventListener("pageshow", (event) => { if (event.persisted) startLivePolling(); });

// Public landing and temporary demonstration authentication (kept in the allow-listed app bundle).
const SESSION_KEY = "johanna.demo.session.v1";
const USERNAME = "johanna@admin.com";
const PASSWORD = "@Thato2607#";

const isPublicRoute = (route = window.location.hash.slice(1)) =>
  !route || ["home", "signin", "signup"].includes(route);

function hasDemoSession() {
  try { return window.sessionStorage.getItem(SESSION_KEY) === "1"; } catch { return false; }
}

const PUBLIC_ICON_PATHS = {
  mark: '<path d="M5 18V11M10 18V7M15 18V4M20 18V9"/>',
  chart: '<path d="M4 19V5M4 19h16"/><path d="m7 15 3-4 3 2 5-7"/><path d="M16 6h2v2"/>',
  layers: '<path d="m12 3 9 5-9 5-9-5 9-5Z"/><path d="m3 12 9 5 9-5M3 16l9 5 9-5"/>',
  shield: '<path d="M12 3 20 6v5c0 5-3.4 8.2-8 10-4.6-1.8-8-5-8-10V6l8-3Z"/><path d="m8.5 12 2.2 2.2 4.8-5"/>',
  file: '<path d="M7 3h7l5 5v13H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Z"/><path d="M14 3v6h5M9 13h6M9 17h6"/>',
  database: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
  analysis: '<path d="M4 19V5M4 19h16"/><path d="m7 15 3-5 3 3 5-7"/><circle cx="18" cy="6" r="1"/>',
  strategy: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="4"/><path d="m12 12 6-6M15 6h3v3"/>',
  decision: '<circle cx="12" cy="12" r="9"/><path d="m8 12 2.5 2.5L16.5 9"/>',
  arrowRight: '<path d="M4 12h15M13 6l6 6-6 6"/>',
  arrowDown: '<path d="M12 4v15M6 13l6 6 6-6"/>',
  arrowLeft: '<path d="M20 12H5M11 6l-6 6 6 6"/>',
  user: '<circle cx="12" cy="8" r="3.5"/><path d="M5 20a7 7 0 0 1 14 0"/>',
  mail: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m4 7 8 6 8-6"/>',
  lock: '<rect x="4" y="10" width="16" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3M12 14v3"/>',
  eye: '<path d="M2.5 12s3.3-6 9.5-6 9.5 6 9.5 6-3.3 6-9.5 6-9.5-6-9.5-6Z"/><circle cx="12" cy="12" r="2.5"/>',
  eyeOff: '<path d="m3 3 18 18M10.6 6.2A10 10 0 0 1 12 6c6.2 0 9.5 6 9.5 6a15 15 0 0 1-3 3.7M6.2 6.3C3.8 7.8 2.5 12 2.5 12s3.3 6 9.5 6c.9 0 1.8-.1 2.6-.4"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/>',
};
function publicIcon(name, className = "") {
  return `<svg class="public-icon ${className}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">${PUBLIC_ICON_PATHS[name] ?? ""}</svg>`;
}
const brand = `<a class="public-brand" href="#home" aria-label="Johanna home"><span class="public-mark">${publicIcon("mark")}</span><span>Johanna</span></a>`;
const features = [
  ["01", "chart", "Market context", "Read the available M15, H1, H4 and D1 market direction with transparent freshness and data quality."],
  ["02", "layers", "Strategy analysis", "Review Trend Continuation, Breakout and Retest, Range Reversal, and Liquidity Sweep evaluations."],
  ["03", "shield", "Risk validation", "See candidate checks and safeguards before any decision is recorded. NO_TRADE is a valid outcome."],
  ["04", "file", "Decision records", "Follow analysis evidence, manual history and system health from one focused workspace."],
];

function landing() {
  return `<div class="public-page landing-page">
    <header class="public-nav">${brand}<nav aria-label="Public navigation"><a href="#features">Features</a><a href="#intelligence">Intelligence</a><a href="#safeguards">Safeguards</a></nav><div class="public-nav-actions"><a class="public-signin" href="#signin">Sign in</a><a class="lime-button" href="#signin">Open Johanna ${publicIcon("arrowRight")}</a></div></header>
    <main class="landing-main">
      <section class="hero" id="intelligence"><div class="hero-copy"><span class="eyebrow-pill"><i></i> TRADING INTELLIGENCE | RESEARCH WORKSPACE</span><h1>Trade with clarity.<br>Decide with <em>intelligence.</em></h1><p>Market context, multi-strategy analysis and disciplined risk evaluation, together in one focused trading workspace.</p><div class="hero-actions"><a class="lime-button large" href="#signin">Enter Johanna ${publicIcon("arrowRight")}</a><a class="quiet-button large" href="#features">Explore features ${publicIcon("arrowDown")}</a></div><small class="demo-note">Decision support for research. Execution is disabled.</small></div>
        <div class="preview-frame" aria-label="Illustrative dashboard preview"><div class="preview-top"><span class="preview-dot"></span><span>JOHANNA / WORKSPACE PREVIEW</span><span class="preview-label">ILLUSTRATIVE</span></div><div class="preview-content"><div class="preview-side"><b>J</b><i class="selected"></i><i></i><i></i><i></i><i></i></div><div class="preview-main"><div class="preview-title"><div><small>MARKET WORKSPACE</small><strong>Decision overview</strong></div><span class="status-outline">DEMO PREVIEW</span></div><div class="preview-metrics"><div><small>MARKET DATA</small><b>Not connected</b></div><div><small>OPPORTUNITY</small><b>Not evaluated</b></div><div><small>EXECUTION</small><b class="dim-value">Disabled</b></div></div><div class="preview-chart"><div class="chart-lines"><i></i><i></i><i></i><i></i></div><svg viewBox="0 0 560 150" preserveAspectRatio="none" aria-hidden="true"><path d="M0 115 C35 112 35 83 72 92 S110 117 145 78 S192 75 220 95 S270 120 301 71 S350 64 380 87 S420 91 448 47 S493 66 522 35 S545 50 560 20"/></svg><span>Preview only | no live data shown</span></div><div class="preview-bottom"><span>Analysis status</span><b><i></i> Awaiting connected data</b></div></div></div></div>
      </section>
      <section class="feature-section" id="features"><div class="section-kicker">THE WORKSPACE</div><div class="feature-heading"><h2>Everything you need<br>to <em>think clearly.</em></h2><p>One transparent view from market context through risk validation. Every status reflects available system data.</p></div><div class="feature-grid">${features.map(([n, symbol, title, copy]) => `<article class="feature-card"><span class="feature-number">${n}</span><div class="feature-icon">${publicIcon(symbol)}</div><h3>${title}</h3><p>${copy}</p></article>`).join("")}</div></section>
      <section class="workflow-section" id="safeguards"><div class="section-kicker">BUILT AROUND THE DECISION</div><h2>Evidence at every step.</h2><div class="workflow">${[["database", "Market data"], ["analysis", "Market analysis"], ["strategy", "Strategy review"], ["shield", "Risk validation"], ["decision", "Decision"]].map(([symbol, item], i) => `<div class="workflow-step"><span>0${i + 1}</span>${publicIcon(symbol)}<strong>${item}</strong></div>`).join("")}</div><p class="workflow-note">A candidate may be rejected or result in NO_TRADE. An evaluated opportunity does not automatically place an order. Execution is currently disabled.</p></section>
    </main><footer class="public-footer">${brand}<span>Research and decision support only. Trading involves risk; no outcome is guaranteed.</span><a href="#signin">Sign in ${publicIcon("arrowRight")}</a></footer></div>`;
}

function authPage(signup = false) {
  const title = signup ? "Create your account" : "Welcome back.";
  const passwordField = (name, autocomplete, label) => `<label>${label}<span class="password-wrap">${publicIcon("lock", "field-icon")}<input name="${name}" type="password" autocomplete="${autocomplete}" required><button class="password-toggle" type="button" data-toggle-password aria-label="Show ${label.toLowerCase()}">${publicIcon("eye")}<span class="visually-hidden">Show ${label.toLowerCase()}</span></button></span></label>`;
  return `<div class="public-page auth-page">
    <header class="auth-nav">${brand}<a class="auth-back" href="#home">${publicIcon("arrowLeft")}<span>Back to home</span></a></header>
    <main class="auth-main">
      <div class="auth-decoration"><span class="auth-orb"></span><div class="auth-deco-copy"><span class="section-kicker">JOHANNA | TRADING INTELLIGENCE</span><h2>See the market<br>with <em>more context.</em></h2><p>One workspace for market analysis, strategy evidence and risk-aware decisions.</p></div><span class="auth-deco-foot">LOCAL RESEARCH WORKSPACE | EXECUTION DISABLED</span></div>
      <section class="auth-panel"><div class="auth-form-wrap"><span class="auth-overline">${signup ? "GET STARTED" : "YOUR WORKSPACE"}</span><h1>${title}</h1><p class="auth-intro">${signup ? "Create a profile to get started with Johanna." : "Sign in to continue to your Johanna workspace."}</p>
        <form id="${signup ? "signup-form" : "signin-form"}" novalidate>
          ${signup ? `<label>Full name<span class="input-icon-wrap">${publicIcon("user", "field-icon")}<input name="name" autocomplete="name" required></span></label>` : ""}
          <label>${signup ? "Email address" : "Email or username"}<span class="input-icon-wrap">${publicIcon(signup ? "mail" : "user", "field-icon")}<input name="username" type="${signup ? "email" : "text"}" autocomplete="username" required></span></label>
          ${passwordField("password", signup ? "new-password" : "current-password", "Password")}
          ${signup ? passwordField("confirm", "new-password", "Confirm password") : ""}
          <p class="auth-message" id="auth-message" role="alert" aria-live="polite"></p>
          <button class="lime-button auth-submit" type="submit">${signup ? "Create account" : "Sign in"}${publicIcon("arrowRight")}</button>
        </form>
        <p class="auth-switch">${signup ? `Already have an account? <a href="#signin">Sign in</a>` : `New to Johanna? <a href="#signup">Create account</a>`}</p>
        ${signup ? `<p class="demo-disclaimer">Registration is not enabled in this demonstration. Use the provided demo credentials from your setup notes.</p>` : `<p class="demo-disclaimer">Demonstration access only. This browser check is temporary and is not production authentication.</p>`}
      </div></section>
    </main><footer class="auth-footer">(c) Johanna | Trading research and decision support</footer>
  </div>`;
}

function renderPublicRoute(route = window.location.hash.slice(1)) {
  const root = document.querySelector("#public-root");
  const shell = document.querySelector("#app-shell");
  if (!root || !shell || !isPublicRoute(route)) return false;
  shell.hidden = true;
  root.hidden = false;
  root.innerHTML = route === "signin" ? authPage(false) : route === "signup" ? authPage(true) : landing();
  window.scrollTo(0, 0);
  return true;
}

document.addEventListener("submit", (event) => {
  if (event.target.id !== "signin-form" && event.target.id !== "signup-form") return;
  event.preventDefault();
  const form = event.target;
  const message = form.querySelector("#auth-message");
  const data = new FormData(form);
  if (form.id === "signup-form") {
    const name = String(data.get("name") || "").trim();
    const email = String(data.get("username") || "").trim();
    const password = String(data.get("password") || "");
    const confirm = String(data.get("confirm") || "");
    if (!name || !email || !password || !confirm) message.textContent = "Complete every field to continue.";
    else if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) message.textContent = "Enter a valid email address.";
    else if (password !== confirm) message.textContent = "The passwords do not match.";
    else message.textContent = "Account registration is not enabled in this demonstration. Please use the demonstration sign-in.";
    return;
  }
  if (String(data.get("username") || "").trim().toLowerCase() === USERNAME && data.get("password") === PASSWORD) {
    try { window.sessionStorage.setItem(SESSION_KEY, "1"); } catch { /* this demo session lasts only while the page is open */ }
    window.location.hash = "overview";
  } else {
    message.textContent = "The email or password is incorrect. Please try again.";
    form.querySelector('[name="password"]').value = "";
  }
});

document.addEventListener("click", (event) => {
  const toggle = event.target.closest("[data-toggle-password]");
  if (toggle) {
    const input = toggle.parentElement.querySelector("input");
    const visible = input.type === "password";
    input.type = visible ? "text" : "password";
    toggle.innerHTML = `${publicIcon(visible ? "eyeOff" : "eye")}<span class="visually-hidden">${visible ? "Hide" : "Show"} password</span>`;
    toggle.setAttribute("aria-label", `${visible ? "Hide" : "Show"} password`);
    return;
  }
  if (event.target.closest("#logout-button")) {
    try { window.sessionStorage.removeItem(SESSION_KEY); } catch { /* continue to public home */ }
    window.location.hash = "home";
  }
});


if (!window.location.hash) {
  renderPublicRoute("");
} else {
  routeChanged();
}

