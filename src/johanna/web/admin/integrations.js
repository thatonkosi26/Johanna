// Integration switches (2026-12-10, owner decision): news, the economic calendar and the AI
// assistant can be switched on or off here by an administrator. The saved choice overrides
// johanna.toml and applies when Johanna next starts (the services are built at start-up); the
// panel shows what is running now and what the next start will use. Every change is audited.
import { esc } from "../shared/format.js";
import { failure, wsGet, wsPost } from "../shared/workspace.js";
import { isAdmin } from "../shared/session.js";

const cache = { data: null, error: null, at: 0, loading: false, busy: false };

export async function loadIntegrations(force = false) {
  if (!isAdmin() || cache.loading) return;
  if (!force && Date.now() - cache.at < 30000 && (cache.data || cache.error)) return;
  cache.loading = true;
  const result = await wsGet("/settings/integrations");
  cache.loading = false;
  cache.at = Date.now();
  if (result.ok) Object.assign(cache, { data: result.payload, error: null });
  else Object.assign(cache, { error: failure(result, "The switches could not be read.") });
  paint();
}

const word = (on) => (on == null ? "—" : on ? "On" : "Off");

function body() {
  if (cache.error) return `<p class="tr-flag bad" id="integrations-error">${esc(cache.error)}</p>`;
  if (!cache.data) return `<p class="muted small">Reading the switches…</p>`;
  const rows = cache.data.switches.map((s) => {
    const on = s.on_next_start;
    return `<div class="settings-row" data-integration-row="${esc(s.id)}"><div><div class="settings-name">${esc(s.label)}</div><div class="settings-description">Running now: <strong>${word(s.running)}</strong> · Next start: <strong data-integration-next>${word(on)}</strong>${s.saved == null ? " (from johanna.toml)" : " (your setting)"}</div></div><button class="toggle ${on ? "on" : ""}" type="button" role="switch" aria-checked="${Boolean(on)}" data-integration="${esc(s.id)}" data-integration-on="${on ? "1" : "0"}" aria-label="${esc(s.label)}"${cache.busy ? " disabled" : ""}></button></div>`;
  }).join("");
  const restart = cache.data.restart_needed
    ? `<p class="tr-flag warn" id="integrations-restart">Restart Johanna to apply these changes. Until then the running setting stays as shown.</p>`
    : "";
  return `${rows}${restart}<p class="settings-note">${esc(cache.data.note)} The AI assistant also needs your Gemini key in the environment.</p>`;
}

export function integrationsPanel() {
  if (!isAdmin()) return "";
  setTimeout(() => loadIntegrations(), 0);
  return `<section class="panel" id="integrations-panel"><div class="panel-head"><span class="panel-title">News, calendar and AI</span><span class="panel-meta">ADMINISTRATOR · OVERRIDES JOHANNA.TOML</span></div><div class="settings-section" id="integrations-body">${body()}</div></section>`;
}

function paint() {
  const el = document.querySelector("#integrations-body");
  if (el) el.innerHTML = body();
}

document.addEventListener("click", async (event) => {
  const button = event.target.closest?.("[data-integration]");
  if (!button || cache.busy) return;
  cache.busy = true;
  paint();
  const next = button.dataset.integrationOn !== "1";
  const result = await wsPost("/settings/integrations", { switches: { [button.dataset.integration]: next } });
  cache.busy = false;
  if (result.ok) Object.assign(cache, { data: result.payload, error: null, at: Date.now() });
  else cache.error = failure(result, "The switch could not be saved.");
  paint();
});
