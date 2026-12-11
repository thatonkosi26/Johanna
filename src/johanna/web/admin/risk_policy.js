// Admin -> Manual order risk policy and Orders & reconciliation (Risk Engine programme,
// 2026-12-10).
//
// The owner sets decisions M-1 (drawdown), M-2 (spread), M-3 (deviation), M-5 (confirmation
// expiry) and M-6 (account type and expected account) here. Each setting explains its purpose,
// units, what an empty value does and the evidence held, and every save first shows a
// consolidated review (what changes, what stays open) that the owner confirms. Nothing is pre-filled: an empty
// field is an open decision and the Risk Engine check that depends on it stays "unverified", so
// no manual order can be approved. Owner request 2026-12-10: a "Fill in suggested defaults"
// button fills the EMPTY M-1, M-2, M-3 and M-5 fields with conservative starting values; nothing
// is saved until the owner presses Save (an audited version), and every value stays editable.
// M-6 (account confirmation, D14) and M-7 (cost evidence, D15) are never suggested. Every save is a new, append-only,
// audited version with a reason (the backend validates and records it; this page decides
// nothing). Orders & reconciliation lists every manual order with its lifecycle status and lets
// the owner run an explicit reconciliation (read-only at the broker; never resends) or resolve an
// UNCERTAIN order as not executed with a written reason (the broker is checked again first).
import { esc } from "../shared/format.js";
import { closeDialog, openDialog, toast } from "../shared/ui.js";
import { failure, panel, refreshWorkspacePage, registerWorkspacePage, when, wsGet, wsPost } from "../shared/workspace.js";
import { ordersTable } from "../shared/discipline.js";

const SYMBOLS = ["EURUSDc", "GBPUSDc", "USDJPYc"];
const ACCOUNT = [["company", "Broker company"], ["server", "Server"], ["account_type", "Account type"], ["currency", "Account currency"]];
const policyState = { view: null, overview: null };
// Conservative starting values (owner request 2026-12-10), applied only to empty fields and only
// when the owner presses the button. Points: 10 points = 1 pip on these instruments.
export const SUGGESTED_DEFAULTS = {
  daily_drawdown_pct: 3,
  overall_drawdown_pct: 10,
  overall_reference: "high_water_mark",
  spread_EURUSDc: 20,
  spread_GBPUSDc: 25,
  spread_USDJPYc: 25,
  max_deviation_points: 10,
  confirmation_ttl_seconds: 60,
  reason: "Suggested starting defaults, to be reviewed and adjusted",
};

// Per-setting guidance (programme §3): purpose, units, what an empty value does and the evidence
// Johanna holds. Evidence is quoted with its standing: an observation or an owner statement is
// never presented as a decision, and nothing here is saved by being shown.
const GUIDE = {
  "M-1": {
    purpose: "Stops new manual orders once the loss for the day, or overall, reaches the limit.",
    units: "Percent of the reference: the trading day's starting balance (daily) and the fixed amount or highest equity reached (overall).",
    empty: "The drawdown check is unverified, so the Risk Engine approves no manual order.",
    evidence: "Your own risk tolerance. No broker evidence is needed.",
  },
  "M-2": {
    purpose: "Refuses an order when the live spread is wider than this when you confirm and again when it is sent.",
    units: "Broker points. On EURUSDc and GBPUSDc (5 digits) and USDJPYc (3 digits), 10 points = 1 pip.",
    empty: "The spread check is unverified for that instrument, so no order on it is approved.",
    evidence: "Dated spread observations (individual quotes and the 7 December session) are listed on Costs & Evidence. They describe what was seen; they are not limits.",
  },
  "M-3": {
    purpose: "The most the fill price may move from the confirmed price. Also required to close a position.",
    units: "Whole broker points (10 points = 1 pip).",
    empty: "No price movement is tolerated and no order is sent: the confirmation must match exactly.",
    evidence: "The 1.5-pip slippage figure is a provisional assumption, not a measurement.",
  },
  "M-5": {
    purpose: "How long a confirmed order stays valid before it must be checked again.",
    units: "Seconds, up to 120.",
    empty: "No confirmation can be issued, so no order is sent.",
    evidence: "None needed: shorter is safer, because prices move.",
  },
  "M-6": {
    purpose: "Orders are allowed only on the account you confirm here.",
    units: "Broker company, server, account type and currency, matched against the connected account.",
    empty: "The account check is unverified, so no order is approved.",
    evidence: "You have stated the account is an Exness Standard Cent account (USC). Johanna keeps that as your statement; it becomes the confirmation only when you tick the box and save.",
  },
};
const guideBlock = (id) => {
  const g = GUIDE[id];
  return `<details class="disclosure rp-guide" data-rp-guide="${id}"><summary>About this setting</summary><dl class="rp-guide-list">
    <dt>What it does</dt><dd>${esc(g.purpose)}</dd><dt>Units</dt><dd>${esc(g.units)}</dd>
    <dt>If left empty</dt><dd>${esc(g.empty)}</dd><dt>Evidence held</dt><dd>${esc(g.evidence)}</dd></dl></details>`;
};
const LABELS = [
  ["daily_drawdown_pct", "Daily drawdown limit (%)", "M-1"],
  ["overall_drawdown_pct", "Overall drawdown limit (%)", "M-1"],
  ["overall_reference", "Overall reference", "M-1"],
  ["overall_reference_amount", "Fixed reference amount", "M-1"],
  ...SYMBOLS.map((sym) => [`spread_${sym}`, `Maximum spread ${sym} (points)`, "M-2"]),
  ["max_deviation_points", "Maximum slippage (points)", "M-3"],
  ["confirmation_ttl_seconds", "Confirmation expiry (seconds)", "M-5"],
  ["account_type_confirmed", "Account type confirmed", "M-6"],
  ...ACCOUNT.map(([k, label]) => [`account_${k}`, `Expected account: ${label.toLowerCase()}`, "M-6"]),
];
const flat = (policy) => {
  const p = policy ?? {};
  const out = {
    daily_drawdown_pct: p.daily_drawdown_pct, overall_drawdown_pct: p.overall_drawdown_pct,
    overall_reference: p.overall_reference, overall_reference_amount: p.overall_reference_amount,
    max_deviation_points: p.max_deviation_points, confirmation_ttl_seconds: p.confirmation_ttl_seconds,
    account_type_confirmed: p.account_type_confirmed === true ? "yes" : null,
  };
  for (const sym of SYMBOLS) out[`spread_${sym}`] = p.max_spread_points?.[sym];
  for (const [k] of ACCOUNT) out[`account_${k}`] = p.expected_account?.[k] || null;
  return out;
};
const shown = (v) => (v == null || v === "" ? "not decided" : String(v).replaceAll("_", " "));

// The consolidated review shown before every save: what changes, what stays open and what that
// means. Nothing is sent until the owner presses "Save this version".
export function reviewMarkup(before, after, nextVersion) {
  const a = flat(after);
  const b = flat(before);
  const changed = LABELS.filter(([k]) => shown(a[k]) !== shown(b[k]));
  const open = [...new Set(LABELS.filter(([k]) => a[k] == null || a[k] === "").map(([, , id]) => id))];
  const rows = changed.map(([k, label, id]) => `<tr data-rp-change="${esc(k)}"><td>${esc(id)}</td><td>${esc(label)}</td><td>${esc(shown(b[k]))}</td><td><strong>${esc(shown(a[k]))}</strong></td></tr>`).join("");
  return `<div id="risk-policy-review">
    ${changed.length ? `<table class="data-table compact-table"><thead><tr><th></th><th>Setting</th><th>Now</th><th>After saving</th></tr></thead><tbody>${rows}</tbody></table>` : `<p class="tr-flag warn" id="risk-policy-review-nochange">Nothing changes. Saving still records a new version with your reason.</p>`}
    ${open.length ? `<p class="tr-flag warn" id="risk-policy-review-open">Still open after saving: ${esc(open.join(", "))}. Anything that depends on an open decision stays unverified, and the Risk Engine approves no manual order until every decision is made.</p>` : `<p class="small" id="risk-policy-review-open">Every decision on this page will be set. Trading costs (M-7) are decided on Costs & Evidence, and the Risk Engine still checks every order.</p>`}
    <p class="small">This is saved as version ${esc(nextVersion)}. Earlier versions are kept and every save is audited. Nothing is placed or sent.</p></div>`;
}

const value = (v) => (v == null ? "" : esc(v));
const input = (name, v, { step = "any", hint = "", label, inputmode = "decimal" } = {}) => `<label class="rp-field"><span class="field-label">${esc(label)}</span><input class="text-input" name="${esc(name)}" inputmode="${inputmode}" type="number" step="${step}" value="${value(v)}" placeholder="Not decided"><span class="field-help">${esc(hint)}</span></label>`;

// Decisions without a field on this page are reported from their own source and are never
// shown as decided here: M-4 is the unchanged v9 take-profit rule; M-7 (cost evidence) is open
// until the backend reports the cost source as verified.
function decisionState(d, open, overview) {
  if (d.field) return open.has(d.id) ? ["open", "warn"] : ["set", "ok"];
  if (d.id === "M-4") return ["v9 rule applies", ""];
  if (d.id === "M-7") return overview?.costs?.status === "verified" ? ["evidence verified", "ok"] : ["open — cost evidence", "warn"];
  return ["not set here", ""];
}

function decisionsBlock(view, overview) {
  const open = new Set(view.open_decisions ?? []);
  const rows = (view.decisions ?? []).map((d) => { const [word, tone] = decisionState(d, open, overview); return `<li><span class="tr-pill ${tone}">${esc(d.id)} ${esc(word)}</span> <strong>${esc(d.title ?? "")}</strong>${d.blocks ? `<small class="tr-sub">Blocks until decided: ${esc(d.blocks)}</small>` : ""}</li>`; }).join("");
  return `<ul class="rp-decisions">${rows}</ul>`;
}

function form(view, overview) {
  const p = view.policy ?? {};
  const spreads = p.max_spread_points ?? {};
  const account = p.expected_account ?? {};
  const live = overview?.account?.status === "LIVE" ? overview.account : null;
  return `<form id="risk-policy-form" class="rp-form" novalidate>
    <div class="rp-defaults" id="risk-policy-defaults"><button class="button" type="button" data-rp-defaults>Fill in suggested defaults</button>
      <p class="field-help">Fills only the empty fields below: daily loss limit 3%, overall 10% from the highest balance reached, maximum spread 2.0 pips (EUR/USD) or 2.5 pips (GBP/USD, USD/JPY), slippage up to 1 pip, confirmations valid 60 seconds. Nothing is saved until you press Save, and you can change every value later. The account confirmation (M-6) and trading costs (M-7) stay yours to decide.</p></div>
    <fieldset><legend>Drawdown (M-1)</legend>${guideBlock("M-1")}
      ${input("daily_drawdown_pct", p.daily_drawdown_pct, { label: "Daily drawdown limit (%)", hint: `Measured from the ${view.daily_reference_method ?? "trading day's starting balance"}. 0–50.` })}
      ${input("overall_drawdown_pct", p.overall_drawdown_pct, { label: "Overall drawdown limit (%)", hint: "0–90. Needs a reference below." })}
      <label class="rp-field"><span class="field-label">Overall reference</span><select class="select" name="overall_reference"><option value="">Not decided</option><option value="fixed_amount" ${p.overall_reference === "fixed_amount" ? "selected" : ""}>A fixed amount</option><option value="high_water_mark" ${p.overall_reference === "high_water_mark" ? "selected" : ""}>Highest equity observed (high-water mark)</option></select><span class="field-help">The high-water mark is kept across restarts.</span></label>
      ${input("overall_reference_amount", p.overall_reference_amount, { label: "Fixed reference amount (account currency)", hint: "Only for a fixed reference." })}
    </fieldset>
    <fieldset><legend>Spread (M-2) — maximum in points</legend>${guideBlock("M-2")}
      ${SYMBOLS.map((s) => input(`spread_${s}`, spreads[s], { label: s, hint: "Empty = not decided for this instrument." })).join("")}
    </fieldset>
    <fieldset><legend>Execution (M-3, M-5)</legend>${guideBlock("M-3")}${guideBlock("M-5")}
      ${input("max_deviation_points", p.max_deviation_points, { label: "Maximum slippage (points)", step: "1", inputmode: "numeric", hint: "Whole number 0–1000. Also required to close a position." })}
      ${input("confirmation_ttl_seconds", p.confirmation_ttl_seconds, { label: "Confirmation expiry (seconds)", hint: "How long a confirmed order stays valid. Up to 120." })}
    </fieldset>
    <fieldset><legend>Account (M-6)</legend>${guideBlock("M-6")}
      <label class="check-row"><input type="checkbox" name="account_type_confirmed" ${p.account_type_confirmed === true ? "checked" : ""}> I confirm the account type orders may be placed on</label>
      ${ACCOUNT.map(([k, label]) => `<label class="rp-field"><span class="field-label">${esc(label)}</span><input class="text-input" name="account_${k}" maxlength="120" value="${value(account[k])}" placeholder="Not decided"></label>`).join("")}
      ${live ? `<p class="field-help">Connected now: ${esc([live.broker, live.server, live.account_type, live.currency].filter(Boolean).join(" · "))}. <button class="text-link" type="button" data-rp-fill>Copy into the fields</button> (you still review and save it).</p>` : `<p class="field-help">MetaTrader 5 is not connected, so the connected account cannot be shown.</p>`}
    </fieldset>
    <label class="rp-field"><span class="field-label">Reason for this change (required)</span><textarea class="text-input" name="reason" rows="2" minlength="3" maxlength="500" required></textarea></label>
    <p class="form-error" id="risk-policy-error" role="alert"></p>
    <div class="row-actions"><button class="button primary" type="submit">Review and save…</button></div>
  </form>`;
}

function readForm(f) {
  const data = new FormData(f);
  const text = (k) => String(data.get(k) ?? "").trim();
  const number = (k) => (text(k) === "" ? null : Number(text(k)));
  const spreads = Object.fromEntries(SYMBOLS.filter((s) => text(`spread_${s}`) !== "").map((s) => [s, number(`spread_${s}`)]));
  const account = Object.fromEntries(ACCOUNT.map(([k]) => [k, text(`account_${k}`)]));
  const anyAccount = Object.values(account).some(Boolean);
  return {
    reason: text("reason"),
    policy: {
      daily_drawdown_pct: number("daily_drawdown_pct"),
      overall_drawdown_pct: number("overall_drawdown_pct"),
      overall_reference: text("overall_reference") || null,
      overall_reference_amount: number("overall_reference_amount"),
      max_spread_points: Object.keys(spreads).length ? spreads : null,
      max_deviation_points: number("max_deviation_points"),
      confirmation_ttl_seconds: number("confirmation_ttl_seconds"),
      account_type_confirmed: data.get("account_type_confirmed") === "on" ? true : null,
      expected_account: anyAccount ? account : null,
    },
  };
}

registerWorkspacePage("risk-policy", {
  title: "Manual Order Risk Policy",
  subtitle: "Your decisions for manual orders. Empty means not decided: the Risk Engine then approves nothing.",
  async load() {
    const [view, overview] = await Promise.all([wsGet("/risk/policy"), wsGet("/risk/overview")]);
    if (!view.ok) throw new Error(failure(view, "The risk policy could not be read."));
    policyState.view = view.payload;
    policyState.overview = overview.ok ? overview.payload : null;
    return policyState;
  },
  render(s) {
    const v = s.view;
    const version = v.version ? `Version ${esc(v.version.version)} · ${when(v.version.saved_at)} · ${esc(v.version.actor_username ?? "")}${v.version.reason ? ` · “${esc(v.version.reason)}”` : ""}` : "Nothing saved yet";
    return `${v.error ? `<p class="tr-flag bad">${esc(v.error)}. Every dependent check is treated as unverified.</p>` : ""}
      <div class="rp-layout">
        ${panel("Policy", version, form(v, s.overview))}
        ${panel("Owner decisions", `${(v.open_decisions ?? []).length} open on this page`, decisionsBlock(v, s.overview))}
      </div>`;
  },
  after(root, s) {
    root.querySelector("[data-rp-defaults]")?.addEventListener("click", () => {
      let filled = 0;
      for (const [name, v] of Object.entries(SUGGESTED_DEFAULTS)) {
        const el = root.querySelector(`#risk-policy-form [name="${name}"]`);
        if (el && String(el.value ?? "").trim() === "") { el.value = String(v); filled += 1; }
      }
      toast(filled ? `Filled ${filled} empty field${filled === 1 ? "" : "s"}. Review them, then press Save.` : "Every field already has a value.");
    });
    root.querySelector("[data-rp-fill]")?.addEventListener("click", () => {
      const live = s.overview?.account ?? {};
      const map = { company: live.broker, server: live.server, account_type: live.account_type, currency: live.currency };
      for (const [k, v] of Object.entries(map)) {
        const el = root.querySelector(`[name="account_${k}"]`);
        if (el && v) el.value = v;
      }
    });
    root.querySelector("#risk-policy-form")?.addEventListener("submit", async (event) => {
      event.preventDefault();
      const error = root.querySelector("#risk-policy-error");
      const body = readForm(event.target);
      if (body.reason.length < 3) { error.textContent = "Write a short reason for this change."; return; }
      error.textContent = "";
      const next = (s.view.version?.version ?? 0) + 1;
      openDialog({
        title: "Review before saving",
        wide: true,
        body: `${reviewMarkup(s.view.policy, body.policy, next)}<p class="small">Reason: “${esc(body.reason)}”</p><p class="form-error" id="risk-policy-review-error" role="alert"></p>`,
        actions: [["cancel", "Back to the form", "ghost-button"], ["save", "Save this version", "button primary"]],
        onAction: async (action, dialog) => {
          if (action !== "save") return closeDialog();
          const result = await wsPost("/risk/policy", body);
          if (!result.ok) { dialog.querySelector("#risk-policy-review-error").textContent = failure(result, "The policy was not saved."); return; }
          closeDialog();
          toast(`Saved as version ${result.payload?.saved?.version ?? ""}.`);
          refreshWorkspacePage("risk-policy");
        },
      });
    });
  },
});

// ================================================================== Orders & reconciliation
const ordersState = { orders: null, result: null };
registerWorkspacePage("order-exceptions", {
  title: "Orders & Reconciliation",
  subtitle: "Every manual order with its status. Reconciliation reads the broker and never resends.",
  headingExtra: () => '<button class="button" type="button" data-reconcile>Run reconciliation</button>',
  async load() {
    const orders = await wsGet("/manual/orders");
    if (!orders.ok) throw new Error(failure(orders, "Orders could not be read."));
    ordersState.orders = orders.payload;
    return ordersState;
  },
  render(s) {
    const r = s.result;
    const last = r ? panel("Last reconciliation", "", `<p class="small">Orders checked: <strong>${(r.orders ?? []).length}</strong> · position actions: <strong>${(r.position_actions ?? []).length}</strong> · positions: <strong>${esc(r.positions?.checked ?? (Array.isArray(r.positions) ? r.positions.length : "—"))}</strong></p>`) : "";
    const statuses = (s.orders.statuses ?? []).map((x) => `<li><strong>${esc(x.status.replaceAll("_", " ").toLowerCase())}</strong> — ${esc(x.meaning)}</li>`).join("");
    return `${last}${panel("Manual orders", `${s.orders.unresolved ?? 0} unresolved`, ordersTable(s.orders, { id: "admin-orders", admin: true }))}
      <details class="disclosure"><summary>What each status means</summary><ul class="ws-list">${statuses}</ul></details>`;
  },
  after(root) {
    root.addEventListener("click", (event) => {
      const id = event.target.closest("[data-order-resolve]")?.dataset.orderResolve;
      if (!id) return;
      openDialog({
        title: "Resolve as not executed",
        body: `<p class="dialog-copy">Johanna checks the broker again first. If the order is found, it is recorded as filled instead. Nothing is resent.</p><label class="field">Reason (at least 10 characters)<textarea class="text-input" id="resolve-reason" rows="3" maxlength="500"></textarea></label><p class="form-error" id="resolve-error" role="alert"></p>`,
        actions: [["cancel", "Cancel", "ghost-button"], ["resolve", "Check the broker and resolve", "button primary"]],
        onAction: async (action, dialog) => {
          if (action !== "resolve") return closeDialog();
          const reason = dialog.querySelector("#resolve-reason").value.trim();
          if (reason.length < 10) { dialog.querySelector("#resolve-error").textContent = "Write at least 10 characters."; return; }
          const result = await wsPost(`/manual/orders/${encodeURIComponent(id)}/resolve`, { reason });
          if (!result.ok) { dialog.querySelector("#resolve-error").textContent = failure(result, "Not resolved."); return; }
          closeDialog();
          toast("Order resolution recorded.");
          refreshWorkspacePage("order-exceptions");
        },
      });
    });
  },
});

document.addEventListener("click", async (event) => {
  if (!event.target.closest("[data-reconcile]")) return;
  const result = await wsPost("/manual/reconcile", {});
  if (!result.ok) { toast(failure(result, "Reconciliation failed."), { tone: "warn" }); return; }
  ordersState.result = result.payload;
  toast("Reconciliation finished. Nothing was resent.");
  refreshWorkspacePage("order-exceptions");
});
