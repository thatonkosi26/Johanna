// Trader -> Guardrails: the protections that apply to every decision, read-only. Values come from
// GET /api/configuration ("active" = what the Risk Engine enforces from its fixed policy). Each
// rule is labelled by what it really is: ENFORCED (the backend applies it), LOCKED (a fixed
// safety boundary that cannot be changed from the application), PREFERENCE (saved, displayed,
// not enforced) or UNAVAILABLE (not implemented). Nothing here can be edited.
import { state } from "../shared/state.js";
import { emptyState, esc, pageHeading, setInner } from "../shared/format.js";
import { modeText } from "../shared/autonomy.js";
import { isAdmin } from "../shared/session.js";
import { discipline, disciplinePanel, drawdownBlock, loadDiscipline, verdictHero } from "../shared/discipline.js";

// Today's discipline and the drawdown meters (minimalist redesign, 2026-12-10): read once per
// page open from /guardrails/today and /risk/overview.
export async function loadGuardrailsLive() {
  await loadDiscipline();
  renderGuardrails();
}

function liveBlock() {
  const ov = discipline.overview;
  const dd = ov && !ov.__error ? `<section class="panel" id="guardrails-drawdown"><div class="panel-head"><h2 class="panel-title">Drawdown</h2><span class="panel-meta">${esc(ov.drawdown?.daily?.status === "not_decided" && ov.drawdown?.overall?.status === "not_decided" ? "Limits not set" : "Worst case if every stop-loss is hit")}</span></div>${drawdownBlock(ov)}</section>` : "";
  return `${verdictHero(ov, { id: "guardrails-verdict", compact: true })}${disciplinePanel(discipline.guardrails, { id: "guardrails-today" })}${dd}`;
}

const CATEGORY = {
  enforced: ["Enforced", "The Risk Engine applies this to every proposal."],
  locked: ["Locked", "A fixed safety boundary; it cannot be changed from the application."],
  preference: ["Preference", "Saved and displayed only; not enforced."],
  unavailable: ["Unavailable", "Not implemented in this version."],
};

const pct = (value) => (value == null ? "—" : `${Number(value)}%`);

// `value` is text (escaped here) unless `raw` is set, in which case it is caller-escaped markup.
function rule(category, title, value, copy, { raw = false } = {}) {
  const [label, help] = CATEGORY[category];
  return `<div class="rule-row" data-guardrail="${esc(title)}"><div><strong>${esc(title)}</strong><small>${esc(copy)}</small></div><span class="rule-value">${raw ? value : esc(value)}</span><span class="category-badge ${category}" title="${esc(help)}">${esc(label)}</span></div>`;
}

function content() {
  const payload = state.config.payload;
  if (!payload) {
    return state.config.error
      ? `<section class="panel">${emptyState("Risk protection unavailable", state.config.error.message || "The configuration could not be read.", "error-state")}</section>`
      : `<section class="panel">${emptyState("Loading", "Reading the active risk policy.")}</section>`;
  }
  const a = payload.active ?? {};
  const saved = payload.saved?.config?.risk ?? {};
  const status = state.data?.status;
  return `<div class="tr-live" id="guardrails-live">${liveBlock()}</div>
    <details class="disclosure" id="guardrails-rules"><summary>All protection rules</summary>
    <section class="panel"><div class="panel-head"><h2 class="panel-title">Always on</h2><span class="panel-meta">Fixed safety rules</span></div><div class="rule-grid">
      ${rule("locked", "Placing trades", status?.autonomous_execution_active === true ? "ACTIVE" : "Not available", "Johanna never places, modifies or closes orders in this version. You trade in MetaTrader 5 yourself.")}
      ${rule("enforced", "Operating mode", `<span data-mode-value>${esc(modeText())}</span>`, "Set from the mode control at the top of the screen. Placing trades stays unavailable in this version whatever the mode.", { raw: true })}
      ${rule("locked", "Refuse rather than guess", "On", "Missing, old or unverifiable data means “no trade”, never a guess.")}
      ${rule("locked", "Trading costs", "Required", "Until trading costs are confirmed, Johanna suggests no position size.")}
    </div></section>
    <section class="panel"><div class="panel-head"><h2 class="panel-title">Risk limits</h2><span class="panel-meta">${esc(a.source ? "Applied to every suggestion" : "")}</span></div><div class="rule-grid">
      ${rule("enforced", "Risk per trade", `${pct(a.risk_per_trade_pct)} of ${a.risk_capital_reference ?? "equity"}`, "The most a single trade may lose if its stop-loss is hit.")}
      ${rule("enforced", "Daily risk limit", pct(a.daily_risk_limit_pct), "No new suggestions once the day's risk allowance is used.")}
      ${rule("enforced", "Minimum reward-to-risk", a.min_reward_risk == null ? "—" : `${a.min_reward_risk} : 1`, "Targets closer than this are rejected.")}
      ${rule("enforced", "Open positions", a.max_open_positions ?? "—", "The most positions Johanna allows at the same time.")}
      ${rule("enforced", "Currency exposure", pct(a.currency_exposure_limit_pct), "The most risk allowed in any one currency.")}
      ${rule("enforced", "Correlated risk", pct(a.correlated_risk_limit_pct), `Risk across pairs correlated above ${a.correlation_limit ?? "—"}.`)}
      ${rule(saved.max_aggregate_open_risk_pct != null ? "preference" : "unavailable", "Aggregate open risk", saved.max_aggregate_open_risk_pct != null ? pct(saved.max_aggregate_open_risk_pct) : "Not set", "Your saved preference; not applied yet.")}
      ${consecutiveRule(payload)}
    </div></section></details>
    <p class="panel-note">${esc(isAdmin() ? payload.enforcement_note ?? "" : "Your saved preferences are kept for reference; only the limits marked Enforced are applied to trade suggestions.")}</p>`;
}

// Owner decision (2026-12-10): enforced by the guardrails from broker-verified MT5 outcomes.
function consecutiveRule(payload) {
  const on = payload?.consecutive_loss?.enforcement === "enforced_by_guardrails";
  return on
    ? rule("enforced", "Consecutive-loss protection", "On", "After a third consecutive broker-verified loss, new entries wait until 00:00 SAST.")
    : rule("preference", "Consecutive-loss protection", "Off", "Switched off in Configuration: not applied.");
}

export function guardrailsPage() {
  return `${pageHeading("Risk Protection", "The rules that protect your account on every trade suggestion")}<div id="guardrails-content">${content()}</div>`;
}

export function renderGuardrails() {
  if (state.page === "guardrails") setInner(document.querySelector("#guardrails-content"), content());
}

document.addEventListener("johanna:configuration-loaded", renderGuardrails);
