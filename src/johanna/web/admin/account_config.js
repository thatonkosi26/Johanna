// Settings -> Account Configuration: the active account profile reconciled with the broker.
// Every value shows its source (broker / user), status and time; discrepancies are explained.
// Administrators set up and change the profile; material changes are refused by the backend
// while Autonomous mode is active and require fresh readiness afterwards. The account
// identifier is sent once and stored only as a keyed digest (a masked hint is shown).
import { decimal, esc } from "../shared/format.js";
import { isAdmin } from "../shared/session.js";
import { closeDialog, openDialog, toast } from "../shared/ui.js";
import { chip, failure, list, panel, refreshWorkspacePage, registerWorkspacePage, when, wsGet, wsPost } from "../shared/workspace.js";

const STATUS_TONE = { verified: "good", user_provided: "", conflict: "bad", stale: "warn", unverified: "warn", missing: "warn" };

function fieldRow(f) {
  const value = Array.isArray(f.value) ? f.value.join(", ") : f.value;
  return `<tr data-account-field="${esc(f.key)}"><th scope="row">${esc(f.label)}${f.critical ? ' <span class="small muted">critical</span>' : ""}</th><td>${value == null ? "—" : esc(value)}${f.unit && value != null ? ` <span class="small muted">${esc(f.unit)}</span>` : ""}</td><td>${f.source ? chip(f.source === "broker" ? "Broker (MT5)" : "You") : "—"}</td><td>${chip(String(f.status).replaceAll("_", " "), STATUS_TONE[f.status] ?? "")}</td><td class="small muted">${f.observed_at ? when(f.observed_at) : ""}${f.user_value != null && f.source === "broker" && f.status === "conflict" ? `You entered ${esc(Array.isArray(f.user_value) ? f.user_value.join(", ") : f.user_value)}` : ""}</td></tr>`;
}

function balances(b) {
  if (!b || b.status === "UNAVAILABLE") return '<p class="muted">Broker account values are unavailable (MT5 not connected).</p>';
  const cell = (label, item) => `<div class="kpi"><small>${esc(label)}</small><strong>${item?.value == null ? "—" : esc(decimal(item.value, null) ?? "—")}</strong><span>${esc(item?.unit || "")} ${item?.status ? `· ${esc(item.status)}` : ""}</span></div>`;
  return `<div class="kpi-grid">${cell("Balance", b.balance)}${cell("Equity", b.equity)}${cell("Free margin", b.margin_free)}${cell("Margin level %", b.margin_level)}</div><p class="small muted">Read ${when(b.retrieved_at_utc)} · ${esc(b.status)}</p>`;
}

registerWorkspacePage("account-config", {
  title: "Account Configuration",
  subtitle: "Your trading account, verified against the broker",
  async load() {
    const [effective, specs, history] = await Promise.all([wsGet("/account"), wsGet("/account/fields"), wsGet("/account/history")]);
    return { effective: effective.payload, specs: specs.payload?.fields || [], history: history.payload || {} };
  },
  render({ effective, specs, history }) {
    const admin = isAdmin();
    if (effective.setup_required) {
      const d = effective.broker_detected || {};
      return panel("Set up your account", "REQUIRED", `<p>Tell Johanna which account it should work with. Values the broker reports are filled in from MT5 and always take precedence; you supply what the broker does not expose.</p>
        ${Object.keys(d).length ? `<p class="small">Detected from MT5: ${esc([d.broker, d.server, d.account_currency, d.leverage ? `1:${d.leverage}` : null].filter(Boolean).join(" · "))}</p>` : '<p class="small muted">MT5 is not connected: values you enter stay unverified until the broker confirms them.</p>'}
        ${admin ? '<button class="button primary" type="button" data-account-setup>Start account setup</button>' : '<p class="muted">An administrator sets up the account configuration.</p>'}`);
    }
    const fields = Object.values(effective.fields || {});
    const discrepancies = effective.discrepancies || [];
    const profile = effective.profile;
    return `<div class="notice ${effective.status === "verified" ? "" : "danger"}" role="status"><strong>${effective.status === "verified" ? "Verified against the broker" : "Not verified"}</strong>${effective.blocking?.length ? list(effective.blocking) : "<p>Every critical value is confirmed by MT5.</p>"}</div>
      ${panel("Account", `${esc(effective.account_currency || "—")} · ${esc(effective.currency_kind || "")}`, balances(effective.balances))}
      ${discrepancies.length ? panel("Discrepancies", `${discrepancies.length}`, discrepancies.map((d) => `<div class="notice ${d.severity === "critical" ? "danger" : ""}"><strong>${esc(d.label)}</strong>: you entered <code>${esc(d.user_value)}</code>, the broker reports <code>${esc(d.broker_value ?? "nothing")}</code>.<p class="small">${esc(d.impact)}</p></div>`).join("")) : ""}
      ${panel(`Profile: ${profile.label}`, `VERSION ${profile.version}${profile.identifier_hint ? ` · ACCOUNT ${esc(profile.identifier_hint)}` : ""}`, `<div class="table-wrap"><table class="data-table"><thead><tr><th>Field</th><th>Value</th><th>Source</th><th>Status</th><th>Detail</th></tr></thead><tbody>${fields.map(fieldRow).join("")}</tbody></table></div>
        <div class="row-actions"><button class="ghost-button" type="button" data-account-refresh>Refresh from broker</button>${admin ? '<button class="button" type="button" data-account-edit>Edit configuration</button><button class="ghost-button" type="button" data-account-setup>Add another account</button>' : ""}</div>`)}
      ${panel("Configuration history", "APPEND-ONLY", (history.events || []).length ? `<ul class="timeline">${history.events.map((e) => `<li><span class="dot"></span><div><strong>${esc(e.action.replaceAll("_", " ").toLowerCase())}</strong> by ${esc(e.actor_username)} <span class="small muted">${when(e.at)}</span>${e.changes?.material?.length ? `<p class="small">Material: ${esc(e.changes.material.join(", "))}</p>` : ""}${e.changes?.diff ? `<p class="small muted">${esc(Object.entries(e.changes.diff).map(([k, v]) => `${k}: ${JSON.stringify(v.from)} → ${JSON.stringify(v.to)}`).join(" · "))}</p>` : ""}</div></li>`).join("")}</ul>` : '<p class="muted">No changes recorded.</p>')}
      ${(history.profiles || []).length > 1 ? panel("Accounts", "", `<ul class="ws-list">${history.profiles.map((p) => `<li>${esc(p.label)} · ${esc(p.fields.account_currency || "—")} ${p.active ? chip("active", "good") : admin ? `<button class="ghost-button small" type="button" data-account-activate="${esc(p.id)}">Make active</button>` : ""}</li>`).join("")}</ul><p class="small muted">Historical trades and decisions keep the account and currency they were recorded under.</p>`) : ""}
      <p class="panel-note">Field specifications: ${specs.filter((s) => s.material).length} material fields require Autonomous mode to be off and trigger a fresh readiness check when changed.</p>`;
  },
});

function form(specs, values = {}, detected = {}) {
  const v = (k) => values[k] ?? detected[k] ?? "";
  const input = (s) => {
    if (s.key === "instruments") return `<input class="text-input" name="instruments" value="${esc((values.instruments || []).join(", "))}" placeholder="EURUSDc, GBPUSDc, USDJPYc">`;
    if (s.choices?.length) return `<select class="select" name="${s.key}"><option value="">—</option>${s.choices.map((c) => `<option ${v(s.key) === c ? "selected" : ""}>${esc(c)}</option>`).join("")}</select>`;
    if (s.key === "trade_mode") return `<select class="select" name="trade_mode"><option value="">—</option>${["demo", "real", "contest"].map((c) => `<option ${v(s.key) === c ? "selected" : ""}>${c}</option>`).join("")}</select>`;
    return `<input class="text-input" name="${s.key}" value="${esc(v(s.key))}">`;
  };
  return `<form id="account-form" class="form-grid" novalidate>
    <label class="field wide">Label<input class="text-input" name="label" maxlength="80" value="${esc(values.__label || "")}" required></label>
    ${specs.filter((s) => s.editable).map((s) => `<label class="field">${esc(s.label)}${s.broker_reported ? ' <span class="small muted">(broker reports this)</span>' : ""}${input(s)}</label>`).join("")}
    <label class="field wide">Account number (optional; stored only as a keyed digest)<input class="text-input" name="account_identifier" autocomplete="off" maxlength="40"></label>
    <p class="form-error wide" id="account-error" role="alert"></p></form>`;
}

function readForm(formEl, specs) {
  const f = new FormData(formEl);
  const fields = {};
  for (const s of specs.filter((x) => x.editable)) {
    const raw = String(f.get(s.key) ?? "").trim();
    if (raw === "") continue;
    if (s.key === "instruments") fields.instruments = raw.split(",").map((x) => x.trim()).filter(Boolean);
    else if (["leverage"].includes(s.key)) fields[s.key] = Number.parseInt(raw, 10);
    else if (["commission_per_lot_side", "max_risk_per_trade_pct", "stop_out_level"].includes(s.key)) fields[s.key] = Number(raw);
    else fields[s.key] = raw;
  }
  return { label: String(f.get("label") ?? "").trim(), fields, account_identifier: String(f.get("account_identifier") ?? "").trim() || undefined };
}

async function openAccountForm(mode) {
  const [effective, specsRes] = await Promise.all([wsGet("/account"), wsGet("/account/fields")]);
  const specs = specsRes.payload?.fields || [];
  const e = effective.payload || {};
  const profile = mode === "edit" ? e.profile : null;
  const values = profile ? { ...profile.fields, __label: profile.label } : {};
  openDialog({
    title: profile ? "Edit account configuration" : "Account setup", wide: true,
    body: `${profile ? '<p class="dialog-copy">Material changes (currency, leverage, server, instruments…) are refused while Autonomous mode is on, invalidate readiness and force a fresh broker read.</p>' : '<p class="dialog-copy">Broker-reported values are pre-filled from MT5 where available. The broker remains authoritative.</p>'}${form(specs, values, profile ? {} : e.broker_detected || {})}`,
    actions: [["cancel", "Cancel", "ghost-button"], ["save", profile ? "Save changes" : "Create configuration", "button primary"]],
    onAction: async (action, dialog) => {
      if (action === "cancel") return closeDialog();
      const body = readForm(dialog.querySelector("#account-form"), specs);
      const result = profile
        ? await wsPost(`/account/profiles/${profile.id}`, { ...body, expected_version: profile.version })
        : await wsPost("/account/profiles", body);
      if (!result.ok) { dialog.querySelector("#account-error").textContent = failure(result); return; }
      closeDialog();
      const steps = result.payload.recalibration_required || [];
      if (steps.length) openDialog({ title: "Recalibration required", body: `<p class="dialog-copy">Material change: ${esc((result.payload.material_changes || []).join(", "))}. Before the agent may act autonomously again:</p>${list(steps)}`, actions: [["ok", "Understood", "button primary"]], onAction: () => closeDialog() });
      else toast("Account configuration saved.");
      refreshWorkspacePage("account-config");
    },
  });
}

document.addEventListener("click", async (event) => {
  if (event.target.closest("[data-account-setup]")) return openAccountForm("create");
  if (event.target.closest("[data-account-edit]")) return openAccountForm("edit");
  if (event.target.closest("[data-account-refresh]")) {
    const result = await wsPost("/account/refresh", {});
    if (!result.ok) toast(failure(result), { tone: "bad" }); else toast("Broker values refreshed.");
    return refreshWorkspacePage("account-config");
  }
  const activate = event.target.closest("[data-account-activate]");
  if (activate) {
    const result = await wsPost(`/account/profiles/${activate.dataset.accountActivate}/activate`, {});
    if (!result.ok) toast(failure(result), { tone: "bad" }); else toast("Active account changed. Run a fresh readiness check before Autonomous mode.");
    refreshWorkspacePage("account-config");
  }
});
