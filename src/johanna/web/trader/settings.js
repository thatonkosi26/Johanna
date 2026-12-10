import { TIMEFRAMES, state } from "../shared/state.js";
import { esc, pageHeading, prefs } from "../shared/format.js";
import { collectorSummary } from "../shared/status.js";
import { healthMarkup } from "../shared/panels.js";
import { isAdmin } from "../shared/session.js";
import { integrationsPanel } from "../admin/integrations.js";

export function timezoneOptions(selected) {
  let zones = [];
  try { zones = Intl.supportedValuesOf("timeZone"); } catch { zones = []; }
  if (!zones.includes("UTC")) zones = ["UTC", ...zones];
  if (selected && !zones.includes(selected)) zones = [selected, ...zones];
  return zones.map((zone) => `<option value="${esc(zone)}" ${zone === selected ? "selected" : ""}>${esc(zone)}</option>`).join("");
}

export function settingsPage() {
  const theme = prefs().theme || "dark";
  const mode = prefs().operating_mode || "manual";
  const watchlist = (prefs().currency_pair_watchlist || []).join(", ");
  const status = state.data?.status;
  const collector = collectorSummary();
  const admin = isAdmin();
  const row = (name, description, control, id = "") => `<div class="settings-row"${id ? ` id="${id}"` : ""}><div><div class="settings-name">${name}</div><div class="settings-description">${description}</div></div>${control}</div>`;
  // Trader redesign (2026-12-10): plain trading language; the background collector and the
  // service health are technical and shown to administrators only (the backend enforces who may
  // change them either way). Nothing here can change the operating mode or order sending.
  const display = `<section class="panel"><div class="panel-head"><span class="panel-title">Display</span><span class="panel-meta">SAVED TO YOUR ACCOUNT</span></div><div class="settings-section">
        ${row("Appearance", "Johanna uses its dark theme. A light preference is kept for later.", `<select class="select" id="theme-select" aria-label="Theme">${["dark", "light", "system"].map((value) => `<option value="${value}" ${value === theme ? "selected" : ""}>${value[0].toUpperCase()}${value.slice(1)}</option>`).join("")}</select>`)}
        ${row("Time zone", "Times are shown in this zone.", `<select class="select" id="timezone-select" aria-label="User timezone">${timezoneOptions(prefs().user_timezone)}</select>`)}
        ${row("Chart timeframe", "The timeframe the chart opens on.", `<select class="select" id="settings-timeframe" aria-label="Chart timeframe">${TIMEFRAMES.map((tf) => `<option ${tf === prefs().selected_chart_timeframe ? "selected" : ""}>${tf}</option>`).join("")}</select>`)}
        ${row("Watchlist", esc(watchlist || "Empty"), `<button class="button" type="button" data-page="markets">Edit</button>`)}
      </div></section>`;
  const trading = `<section class="panel"><div class="panel-head"><span class="panel-title">How you trade</span><span class="panel-meta">READ ONLY</span></div><div class="settings-section">
        ${row("Trading mode", `Manual: Johanna analyses and checks risk, and you decide and place every trade. Your watchlist, chart, journal and manual tools all work in this mode.${mode !== "manual" ? ` A previously saved preference (${esc(mode)}) has no effect.` : ""}`, `<strong class="settings-readonly">Manual</strong>`, "settings-operating-mode")}
        ${row("Automatic trading", "Off. Autonomous execution is disabled: Johanna does not have authorisation to execute trades autonomously, and it never places an order by itself.", `<strong class="settings-readonly">Disabled</strong>`, "settings-autonomous-execution")}
        ${admin ? row(`Background collector (optional) · ${esc(collector.label)}`, esc(collector.detail), `<button class="toggle ${status?.market_monitoring_enabled ? "on" : ""}" id="monitor-toggle" role="switch" aria-checked="${Boolean(status?.market_monitoring_enabled)}" aria-label="Toggle background collector"></button>`) : ""}
      </div></section>`;
  const technical = admin
    ? `<details class="disclosure settings-technical" open><summary>Johanna's services (technical)</summary><section class="panel"><div class="panel-head"><span class="panel-title">Application services</span><span class="panel-meta">OPERATIONAL HEALTH</span></div>${healthMarkup()}<div class="settings-section"><div class="settings-note">Secrets are read from process environment variables and are never part of preferences. Every account signs in; administrator pages and changes are limited to administrators.</div></div></section></details>`
    : "";
  return `${pageHeading("Preferences", "Display, time zone and how you trade")}
    <div class="settings-grid">${display}${trading}${integrationsPanel()}${technical}</div><div id="save-message" class="save-message" aria-live="polite"></div>`;
}
