import { hooks } from "./shared/hooks.js";
import { ANALYSIS_EXPIRE_MS, MAX_WATCHLIST, POLL, ROUTE_ALIASES, pageFromHash, state } from "./shared/state.js";
import { prefs, price, setInner, stampSeconds } from "./shared/format.js";
import { CHART_PAD, candleAtX, candleEvidence, chartData, chartGeometry, chartKey, chartViewState, drawChart, goLive, mergeBars, renderChartArea } from "./shared/chart.js";
import { analysisInterval, analysisStatus, refreshAnalysis } from "./shared/analysis.js";
import { ANNOTATION_KEYS, annotationMenuMarkup, drawOverlay, overlayModel, overlayState, overlayToggleMarkup, setAnnotationMenu, setAnnotations, setOverlay } from "./shared/overlay.js";
import { ANNOTATION_STRATEGIES, setStrategyFilter, strategyFilter, strategyFilterMarkup } from "./admin/strategies.js";
import { confirmDecisionLink, decisionLinkMarkup, loadTrades, lots, openDecisionLink, renderDecisionLink, renderTrades, tradeAction } from "./trader/trades.js";
import { loadShadow, loadShadowIntents, renderPerformanceManual, selectIntent } from "./admin/shadow.js";
import { loadOps } from "./admin/control.js";
import { loadOverview, overviewCards } from "./admin/market_ops.js";
import { loadHome } from "./trader/home.js";
import { loadAdminHome } from "./admin/admin_home.js";
import { applyTheme, render, systemDark } from "./shared/pages.js";
import { loadDashboard, savePreferences, showSaveMessage } from "./shared/data.js";
import { checkExpiry, livePolling, livePollingState, loadBars, loadQuotes, startLivePolling, stopLivePolling } from "./shared/polling.js";
import { homePage, loadPageData, navigationKeys, renderNavigation, renderProfile, renderTopbar, setSheet, sheetOpen, showPage } from "./shared/navigation.js";
import { cancelSave, confirmSave, discardDraft, onConfigInput, requestSave, sessionClock, startSessionClock, useApprovedProfile } from "./admin/configuration.js";
import { closeDrawer, openStrategyDrawer } from "./admin/strategies.js";
import { closeDecisionDetail, openDecisionDetail } from "./trader/decisions.js";
import { setRiskStrategy } from "./admin/risk.js";
import { renderDecisionCycle, runDecisionCycle, setCyclePair, setResearchTimeframe } from "./admin/decision_cycle.js";
import { onSession, refreshSession, session, signOut } from "./shared/session.js";
import { refreshSetupGate, setupAllows, setupBlocking, setupGate, setupPage } from "./shared/setup_gate.js";
import { closeDialog, dialogOpen } from "./shared/ui.js";
import { activateLanding, landingPage } from "./public/landing.js";
import { changePasswordScreen, expiredScreen, setupScreen, signInScreen, unavailableScreen } from "./public/auth.js";

// Late-bound references keeping the module graph acyclic (shared/hooks.js).
Object.assign(hooks, { renderOverviewCards: () => { if (state.page === "market-ops") setInner(document.querySelector("#overview-cards"), overviewCards()); }, annotationMenuMarkup, decisionLinkMarkup, drawOverlay, livePolling, overlayToggleMarkup, renderChartArea, renderNavigation, renderTopbar, strategyFilterMarkup });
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
  // Desktop shell: navbar destinations, the More sheet, the profile menu and the workspace switch.
  const profileButton = event.target.closest("#profile-button");
  if (profileButton) return setProfileMenu(document.querySelector("#profile-menu").hidden);
  if (!event.target.closest("#profile-menu")) setProfileMenu(false);
  if (event.target.closest("[data-sheet-toggle]")) return setSheet(!sheetOpen());
  if (sheetOpen() && !event.target.closest("#workspace-sheet")) setSheet(false);
  const target = event.target.closest("[data-nav-target]");
  if (target) return navigate(target.dataset.navTarget);
  const swap = event.target.closest("[data-workspace-switch]");
  if (swap) { setProfileMenu(false); return navigate(swap.dataset.workspaceSwitch); }
  if (event.target.closest("#logout-button")) return logout();
  if (event.target.closest("[data-home-link]")) { event.preventDefault(); return navigate(homePage()); }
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
    setSheet(false);
    setProfileMenu(false);
    return navigate(nav.dataset.page);
  }
  // B7.2: the shadow scheduler is read-only unless the owner authorised activation (R-14;
  // admin/shadow.js owns that one switch).
  if (event.target.closest("[data-ops-refresh]")) {
    loadOps();
    if (state.page === "market-ops") loadOverview();
    if (state.page === "overview") loadHome();
    if (state.page === "admin") loadAdminHome();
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
});

// Keyboard: dialogs first, then the profile menu, the navbar shortcuts (Alt+1..6) and the
// More sheet, then the strategy drawer and the Annotations dropdown (one listener; the page's
// CSP forbids inline handlers).
document.addEventListener("keydown", (event) => {
  if (dialogOpen()) return; // shared/ui.js owns the keyboard while a dialog is open
  if (event.key === "Escape" && !document.querySelector("#profile-menu")?.hidden) {
    setProfileMenu(false);
    document.querySelector("#profile-button")?.focus();
    return;
  }
  if (navigationKeys(event)) return;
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

// ---------------------------------------------------------------- routing and authentication
// The session lives in an HttpOnly cookie the page cannot read; GET /auth/session says whether it
// is valid and which account (and role) it belongs to. Public routes need no session; every
// workspace route does. The role only decides what is shown: the backend enforces it.
const PUBLIC_ROUTES = new Set(["", "home", "signin", "setup", "expired", "change-password", "unavailable"]);
const routeName = () => window.location.hash.replace(/^#/, "").split("?")[0];

function setProfileMenu(open) {
  const menu = document.querySelector("#profile-menu");
  if (!menu) return;
  menu.hidden = !open;
  document.querySelector("#profile-button")?.setAttribute("aria-expanded", String(open));
  if (open) menu.querySelector(".menu-item")?.focus();
}

function navigate(page) {
  if (window.location.hash !== `#${page}`) window.location.hash = page;
  else if (session.authenticated) showPage(canonicalPage());
}

// Saved links to removed or section-level ids land on their target page; the address shows it.
function canonicalPage() {
  const page = pageFromHash();
  const raw = routeName();
  if (raw && raw !== page && ROUTE_ALIASES[raw]) window.history.replaceState(null, "", `#${page}`);
  return page;
}

function showPublic(markup, after) {
  stopWorkspace();
  document.querySelector("#boot-screen")?.remove();
  const root = document.querySelector("#public-root");
  document.querySelector("#app-shell").hidden = true;
  document.body.dataset.role = "";
  root.hidden = false;
  root.innerHTML = markup;
  after?.(root);
  window.scrollTo(0, 0);
  (root.querySelector("[autofocus]") || root.querySelector("h1"))?.focus?.({ preventScroll: true });
}

let workspaceStarted = false;
function stopWorkspace() {
  if (!workspaceStarted) return;
  workspaceStarted = false;
  stopLivePolling();
  closeDialog();
  closeDrawer();
  document.querySelector("#main-content").innerHTML = "";
}

function enterWorkspace() {
  // Remove the public page entirely (not only hide it): its <main> and forms must not remain in
  // the document behind the workspace.
  document.querySelector("#boot-screen")?.remove();
  const publicRoot = document.querySelector("#public-root");
  publicRoot.hidden = true;
  publicRoot.replaceChildren();
  document.querySelector("#app-shell").hidden = false;
  document.body.dataset.role = session.user.role;
  state.page = canonicalPage();
  renderProfile();
  // The navbar needs only the role and the page: draw it with the shell, not after the first
  // dashboard load, so the workspace never shows an empty navigation bar.
  renderNavigation();
  if (workspaceStarted) {
    showPage(state.page);
    return;
  }
  workspaceStarted = true;
  startSessionClock();
  loadDashboard().then(() => { if (workspaceStarted) { startLivePolling(); loadPageData(state.page); } });
}

let routing = Promise.resolve();
function routeChanged() {
  routing = routing.then(route, route);
  return routing;
}

async function route() {
  const name = routeName();
  if (!session.checked) await refreshSession();
  if (!session.checked || session.unreachable) return showPublic(unavailableScreen());
  if (session.setupRequired && !session.authenticated) {
    if (name !== "setup") { window.history.replaceState(null, "", "#setup"); }
    return showPublic(setupScreen(setupCodeFromHash()));
  }
  if (session.authenticated && session.user.must_change_password) {
    if (name !== "change-password") window.history.replaceState(null, "", "#change-password");
    return showPublic(changePasswordScreen());
  }
  if (PUBLIC_ROUTES.has(name)) {
    if (session.authenticated && name !== "home") {
      window.history.replaceState(null, "", `#${homePage()}`);
      return enterGatedWorkspace();
    }
    if (name === "signin") return showPublic(signInScreen());
    if (name === "expired") return showPublic(expiredScreen());
    if (name === "setup" || name === "change-password") { window.history.replaceState(null, "", "#signin"); return showPublic(signInScreen()); }
    return showPublic(landingPage(), activateLanding);
  }
  if (!session.authenticated) {
    window.history.replaceState(null, "", "#signin");
    return showPublic(signInScreen());
  }
  // A page outside this account's workspace renders "Access denied" (shared/pages.js); the
  // backend refuses its data anyway.
  return enterGatedWorkspace();
}

// Owner setup gate (2026-12-10): an administrator whose M-1 to M-7 are not all settled stays on
// the setup pages until they are (the backend decides; unknown = closed). Asked again on every
// route change, so a saved policy or an approval opens the platform at the next navigation and
// an expired approval closes it again. Traders are never gated.
// Known complete (or a trader): the page opens at once and the status is re-checked behind it;
// only the first entry and an entry while held wait for the answer.
async function enterGatedWorkspace() {
  if (setupGate.checked && !setupBlocking()) {
    enterWorkspace();
    refreshSetupGate().then(() => {
      if (session.authenticated && setupBlocking() && !setupAllows(state.page)) navigate(setupPage());
    });
    return;
  }
  await refreshSetupGate();
  if (!session.authenticated) return showPublic(signInScreen());
  if (setupBlocking() && !setupAllows(pageFromHash())) {
    window.history.replaceState(null, "", `#${setupPage()}`);
  }
  return enterWorkspace();
}

// The desktop launcher may pass the one-time setup code in the address fragment
// (#setup?code=...); it is read once and removed from the address and history.
function setupCodeFromHash() {
  const query = window.location.hash.split("?")[1] || "";
  const code = new URLSearchParams(query).get("code") || "";
  if (code) window.history.replaceState(null, "", "#setup");
  return code.slice(0, 64);
}

async function logout() {
  setProfileMenu(false);
  await signOut();
  window.location.hash = "signin";
}

// Signed in (sign-in form, first-run setup or the required password change): land on the home
// page of this account's workspace.
document.addEventListener("johanna:signed-in", () => {
  Object.assign(setupGate, { status: null, error: null, checked: false }); // fresh check per sign-in
  const target = session.user?.must_change_password ? "change-password" : homePage();
  if (window.location.hash === `#${target}`) routeChanged();
  else window.location.hash = target;
});
onSession((kind) => {
  if (kind === "expired") {
    stopWorkspace();
    window.location.hash = "expired";
  } else if (kind === "password") {
    session.checked = false;
    routeChanged();
  }
});

document.addEventListener("click", (event) => {
  if (event.target.closest("[data-auth-retry]")) {
    session.checked = false;
    routeChanged();
  }
});

window.addEventListener("hashchange", routeChanged);
window.addEventListener("resize", () => { drawChart(); if (session.authenticated) renderNavigation(); });
// Live data is requested only while this page is open and visible (see startLivePolling).
window.addEventListener("pageshow", (event) => { if (event.persisted && workspaceStarted) startLivePolling(); });

routeChanged();
