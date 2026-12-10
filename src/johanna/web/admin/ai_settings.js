// Admin -> AI & Intelligence: Gemini master switch, Trading Intelligence and Johanna Assistant
// switches, provider configuration and status, model, limits, usage and recent errors. The
// backend enforces every setting (a disabled master switch overrides both capabilities) and
// audits each change. The API key is never shown or entered here: it is read from the
// JOHANNA_GEMINI_API_KEY environment variable, and the deployment gate in johanna.toml
// (integrations.gemini_enabled) must also allow requests.
import { esc } from "../shared/format.js";
import { confirmDialog, toast } from "../shared/ui.js";
import { chip, failure, num, panel, refreshWorkspacePage, registerWorkspacePage, when, wsGet, wsPost } from "../shared/workspace.js";

const TONE = { ENABLED: "good", DISABLED: "", UNAVAILABLE: "warn", CONFIGURED: "good", NOT_CONFIGURED: "warn", DISABLED_BY_DEPLOYMENT: "warn" };

function toggle(key, label, checked, help, disabled = false) {
  return `<label class="switch-row"><span><strong>${esc(label)}</strong><small>${esc(help)}</small></span><input type="checkbox" role="switch" data-ai-toggle="${key}" ${checked ? "checked" : ""} ${disabled ? "disabled" : ""}></label>`;
}

registerWorkspacePage("ai-settings", {
  title: "AI & Intelligence",
  subtitle: "Gemini integration: Trading Intelligence and Johanna Assistant",
  load: async () => (await wsGet("/ai/status")).payload,
  render(v) {
    const s = v.settings || {};
    const p = v.provider || {};
    const usage = v.usage_30d || { groups: [], recent_errors: [] };
    const totals = usage.groups.reduce((acc, g) => ({ n: acc.n + (g.status === "OK" ? g.n : 0), cost: acc.cost + (g.cost || 0), tin: acc.tin + (g.tin || 0), tout: acc.tout + (g.tout || 0) }), { n: 0, cost: 0, tin: 0, tout: 0 });
    const priced = s.price_input_per_million != null && s.price_output_per_million != null;
    return `${panel("Switches", "", `<div class="switch-list">
        ${toggle("master_enabled", "Gemini integration", s.master_enabled, "Master switch. Off: no Gemini request is made anywhere; history is kept.")}
        ${toggle("trading_intelligence_enabled", "Trading Intelligence", s.trading_intelligence_enabled, "Contextual, shadow-only assessments of identified candidates. Never affects eligibility, ranking, sizing or execution.")}
        ${toggle("assistant_enabled", "Johanna Assistant", s.assistant_enabled, "Read-only conversational assistant for every signed-in account.")}</div>
        <div class="kpi-grid"><div class="kpi"><small>Trading Intelligence</small><strong>${chip(v.trading_intelligence.state, TONE[v.trading_intelligence.state])}</strong><span>${esc(v.trading_intelligence.reason)}</span></div>
        <div class="kpi"><small>Johanna Assistant</small><strong>${chip(v.assistant.state, TONE[v.assistant.state])}</strong><span>${esc(v.assistant.reason)}</span></div></div>
        <p class="small muted">These settings are independent of the operating mode. Strategies, the Risk Engine, market analysis and manual trading never depend on them.</p>`)}
      ${panel("Provider", chip(p.state || "—", TONE[p.state]), `<div class="info-list">
        <div class="info-row"><span>Provider</span><strong>Google Gemini</strong></div>
        <div class="info-row"><span>Deployment gate</span><strong>${p.deployment_enabled ? "Allowed (integrations.gemini_enabled = true)" : "Off (integrations.gemini_enabled = false)"}</strong></div>
        <div class="info-row"><span>API key</span><strong>${p.api_key_present ? "Present in the environment" : "Not set (JOHANNA_GEMINI_API_KEY)"}</strong></div>
        <div class="info-row"><span>Connection</span><strong>${esc(v.connection)}</strong></div>
        <div class="info-row"><span>Last successful request</span><strong>${usage.last_success ? `${when(usage.last_success.at)} · ${esc(usage.last_success.model)}` : "Never"}</strong></div></div>
        <p class="small muted">${esc(p.reason || "")}</p>`)}
      ${panel("Model and limits", `VERSION ${v.version}`, `<form id="ai-settings-form" class="form-grid" novalidate>
        <label class="field">Model<input class="text-input" name="model" value="${esc(s.model)}" pattern="[a-z0-9][a-z0-9.\\-]{2,63}"></label>
        <label class="field">Timeout (s)<input class="text-input" name="timeout_seconds" inputmode="numeric" value="${esc(s.timeout_seconds)}"></label>
        <label class="field">Retries (0-2)<input class="text-input" name="max_retries" inputmode="numeric" value="${esc(s.max_retries)}"></label>
        <label class="field">Requests per minute<input class="text-input" name="requests_per_minute" inputmode="numeric" value="${esc(s.requests_per_minute)}"></label>
        <label class="field">Requests per day<input class="text-input" name="requests_per_day" inputmode="numeric" value="${esc(s.requests_per_day)}"></label>
        <label class="field">Assistant requests per user per hour<input class="text-input" name="assistant_requests_per_user_per_hour" inputmode="numeric" value="${esc(s.assistant_requests_per_user_per_hour)}"></label>
        <label class="field">Conversation retention (days)<input class="text-input" name="conversation_retention_days" inputmode="numeric" value="${esc(s.conversation_retention_days)}"></label>
        <label class="field">Input price per 1M tokens (${esc(s.price_currency)})<input class="text-input" name="price_input_per_million" inputmode="decimal" value="${esc(s.price_input_per_million ?? "")}" placeholder="not set"></label>
        <label class="field">Output price per 1M tokens (${esc(s.price_currency)})<input class="text-input" name="price_output_per_million" inputmode="decimal" value="${esc(s.price_output_per_million ?? "")}" placeholder="not set"></label>
        <p class="small muted wide">Prices are entered by you from the provider's price list; Johanna assumes none. Without both prices no cost estimate is shown.</p>
        <p class="form-error wide" id="ai-settings-error" role="alert"></p>
        <div class="row-actions wide"><button class="button primary" type="submit">Save settings</button></div></form>`)}
      ${panel("Usage (30 days)", "", `<div class="kpi-grid"><div class="kpi"><small>Successful requests</small><strong>${totals.n}</strong><span>${totals.tin} in · ${totals.tout} out tokens</span></div><div class="kpi"><small>Estimated cost</small><strong>${priced ? `${num(totals.cost, 4)} ${esc(s.price_currency)}` : "—"}</strong><span>${priced ? "From your configured prices" : "Prices not configured"}</span></div></div>
        ${usage.groups.length ? `<div class="table-wrap"><table class="data-table"><thead><tr><th>Capability</th><th>Status</th><th class="num">Requests</th><th class="num">Avg latency</th></tr></thead><tbody>${usage.groups.map((g) => `<tr><td>${esc(g.capability)}</td><td>${esc(g.status)}</td><td class="num">${g.n}</td><td class="num">${g.latency == null ? "—" : `${Math.round(g.latency)} ms`}</td></tr>`).join("")}</tbody></table></div>` : '<p class="muted">No requests recorded.</p>'}`)}
      ${panel("Recent errors and blocked requests", "", usage.recent_errors.length ? `<ul class="ws-list">${usage.recent_errors.map((e) => `<li>${when(e.at)} · ${esc(e.capability)} · <strong>${esc(e.status)}</strong> ${esc(e.error || "")}</li>`).join("")}</ul>` : '<p class="muted">None.</p>')}
      ${panel("Change history", "AUDITED", (v.history || []).length ? `<ul class="timeline">${v.history.map((h) => `<li><span class="dot"></span><div><strong>${esc(h.actor_username)}</strong> <span class="small muted">${when(h.at)}</span><p class="small">${esc(Object.keys(h.current).map((k) => `${k}: ${JSON.stringify(h.previous[k])} → ${JSON.stringify(h.current[k])}`).join(" · ") || "no change")}</p></div></li>`).join("")}</ul>` : '<p class="muted">No changes yet.</p>')}`;
  },
});

async function save(changes, confirm = false) {
  const current = (await wsGet("/ai/status")).payload;
  const result = await wsPost("/ai/settings", { expected_version: current.version, settings: changes, confirm });
  if (result.status === 409 && result.payload?.error === "operation_in_progress") {
    const ok = await confirmDialog({ title: "A request is in progress", message: `${result.payload.message}`, confirm: "Disable anyway", tone: "danger" });
    if (ok) return save(changes, true);
    return null;
  }
  return result;
}

document.addEventListener("change", async (event) => {
  const toggleEl = event.target.closest("[data-ai-toggle]");
  if (!toggleEl) return;
  const result = await save({ [toggleEl.dataset.aiToggle]: toggleEl.checked });
  if (result && !result.ok) toast(failure(result), { tone: "bad" });
  else if (result) toast("AI settings saved.");
  refreshWorkspacePage("ai-settings");
});

document.addEventListener("submit", async (event) => {
  if (event.target.id !== "ai-settings-form") return;
  event.preventDefault();
  const f = new FormData(event.target);
  const ints = ["timeout_seconds", "max_retries", "requests_per_minute", "requests_per_day", "assistant_requests_per_user_per_hour", "conversation_retention_days"];
  const changes = { model: String(f.get("model")).trim() };
  for (const k of ints) changes[k] = Number.parseInt(String(f.get(k)), 10);
  for (const k of ["price_input_per_million", "price_output_per_million"]) {
    const raw = String(f.get(k) ?? "").trim();
    changes[k] = raw === "" ? null : Number(raw);
  }
  const result = await save(changes);
  if (result && !result.ok) { event.target.querySelector("#ai-settings-error").textContent = failure(result); return; }
  if (result) toast("AI settings saved.");
  refreshWorkspacePage("ai-settings");
});
