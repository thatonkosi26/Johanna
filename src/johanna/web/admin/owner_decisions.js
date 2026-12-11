// Admin -> Owner decisions (programme §9, 2026-12-10). One place for every decision that only the
// owner can make, each with: the exact decision, the evidence held, a recommendation, what
// follows from each choice, and what stays unavailable until it is made. Every status comes from
// the backend (risk policy, cost registry, control state); this page decides nothing, saves
// nothing and never shows an open decision as made. Decisions are taken on their own pages
// (linked) where the backend validates and audits them.
import { esc } from "../shared/format.js";
import { failure, panel, registerWorkspacePage, wsGet } from "../shared/workspace.js";

const pill = (text, tone = "") => `<span class="tr-pill ${tone}">${esc(text)}</span>`;
const link = (page, label) => `<button class="text-link" type="button" data-page="${esc(page)}">${esc(label)}</button>`;

function policyRow(id, title, open, extra) {
  return { id, title, status: open ? ["Open", "warn"] : ["Set", "ok"], where: link("risk-policy", "Manual Order Risk Policy"), ...extra };
}

export function decisions({ policy, costs, control }) {
  const open = new Set(policy?.open_decisions ?? (policy ? [] : ["M-1", "M-2", "M-3", "M-5", "M-6"]));
  const approved = new Set((costs?.records ?? []).filter((r) => r.effective_state === "APPROVED").map((r) => r.kind));
  const unknown = !policy;
  const rows = [
    policyRow("M-1", "Daily and overall drawdown limits", open.has("M-1"), {
      evidence: "Your risk tolerance; no broker evidence is needed.",
      recommend: "Start with the suggested 3% daily and 10% overall from the highest balance, then adjust.",
      consequence: "Set: orders are refused once the limit is reached. Open: no manual order is approved.",
    }),
    policyRow("M-2", "Maximum spread per instrument", open.has("M-2"), {
      evidence: "Dated spread observations (single quotes and the 7 December session) on Costs & Evidence. They are observations, not limits.",
      recommend: "Suggested 2.0 pips EUR/USD, 2.5 pips GBP/USD and USD/JPY, above the observed typical spreads.",
      consequence: "Set: an order is refused when the spread is wider. Open: no order on that instrument is approved.",
    }),
    policyRow("M-3", "Maximum slippage (deviation)", open.has("M-3"), {
      evidence: "The 1.5-pip slippage figure is a provisional assumption, not a measurement.",
      recommend: "Suggested 1 pip (10 points).",
      consequence: "Set: fills outside the tolerance are refused. Open: no order is sent and positions cannot be closed through Johanna.",
    }),
    { id: "M-4", title: "Take-profit rule", status: ["v9 rule applies", ""], where: "—", evidence: "The unchanged v9 take-profit rule.", recommend: "No change.", consequence: "Nothing to decide." },
    policyRow("M-5", "Confirmation expiry", open.has("M-5"), {
      evidence: "None needed: shorter is safer.",
      recommend: "Suggested 60 seconds.",
      consequence: "Set: a confirmation lapses after this time. Open: no confirmation can be issued.",
    }),
    policyRow("M-6", "Account confirmation (D14)", open.has("M-6"), {
      evidence: "You have stated the account is an Exness Standard Cent account (USC). Kept as your statement; not a confirmation until you tick it and save.",
      recommend: "Confirm it on the policy page while MT5 is connected, so the account details can be copied and checked.",
      consequence: "Set: orders are allowed only on that account. Open: no order is approved.",
    }),
    {
      id: "M-7a", title: "Commission (D15)", status: approved.has("commission") ? ["Approved", "ok"] : ["Open", "warn"], where: link("evidence", "Costs & Evidence"),
      evidence: "A reported 0 USC per lot (documented claim, 9 December). Not an official dated broker statement.",
      recommend: "Approve only if you accept the claim; it lasts 30 days.",
      consequence: "Approved: commission is counted at that value. Open: every proposal stays unverified on costs and carries no trade size.",
    },
    {
      id: "M-7b", title: "Slippage (D15)", status: approved.has("slippage") ? ["Approved", "ok"] : ["Open", "warn"], where: link("evidence", "Costs & Evidence"),
      evidence: "1.5 pips per side (provisional assumption, 7 December). No measured fills.",
      recommend: "Approve the 1.5-pip assumption only knowingly, or wait for measured fills.",
      consequence: "Approved: slippage is counted at that value. Open: every proposal stays unverified on costs.",
    },
    {
      id: "M15", title: "Holding period for swap on M15 trades", status: ["Decided: option A", "ok"], where: "Decided 10 December",
      evidence: "Live swap rates are read from MT5. Swap-earning directions are already established (a credit is never counted). For swap-paying directions nothing in the trade bounds how long it stays open, and there is no M15 history to measure it.",
      recommend: "You chose option A: no holding period is invented and no maximum holding rule is introduced. Revisit when M15 history exists (option B would need a journal change you authorise separately).",
      consequence: "Swap-paying M15 directions stay unverified and cannot be approved; swap-earning directions are unaffected. No journal migration. Nothing is a time stop.",
    },
  ];
  if (unknown) rows.forEach((r) => { if (r.id.startsWith("M-") && r.where !== "—" && !r.id.startsWith("M-7")) r.status = ["Unknown", "bad"]; });
  const activation = [
    ["Broker order sending", "Not implemented in this version: every submission is refused at the execution boundary.", control?.execution?.note ?? "Not reported."],
    ["Automatic scanning and scheduler", "Not running. Starting it needs your separate authorisation.", control?.background_monitoring ?? "Not reported."],
    ["Autonomous mode", control?.readiness?.valid_for_autonomous ? "Readiness checks pass, but autonomous execution is still unavailable." : "Not ready.", (control?.readiness?.problems ?? []).slice(0, 4).join("; ") || "—"],
    ["Decision-cycle journal (v7)", "Staged, not applied to your journal. Applying it needs a reviewed plan and your authorisation.", "Your records are untouched."],
    ["Independent reviews", "Not completed. Review packages are prepared; Johanna never marks its own changes as reviewed.", "—"],
  ];
  return { rows, activation, openCount: rows.filter((r) => r.status[0] === "Open" || r.status[0] === "Unknown").length };
}

function table(rows) {
  return `<div class="table-scroll"><table class="data-table compact-table" id="owner-decisions-table"><thead><tr><th>Decision</th><th>Status</th><th>Evidence held</th><th>Recommendation</th><th>What follows</th><th>Where</th></tr></thead><tbody>
    ${rows.map((r) => `<tr data-decision="${esc(r.id)}" data-decision-status="${esc(r.status[0])}"><td><strong>${esc(r.id)}</strong><br>${esc(r.title)}</td><td>${pill(r.status[0], r.status[1])}</td><td><small>${esc(r.evidence)}</small></td><td><small>${esc(r.recommend)}</small></td><td><small>${esc(r.consequence)}</small></td><td>${r.where}</td></tr>`).join("")}
  </tbody></table></div>`;
}

registerWorkspacePage("owner-decisions", {
  title: "Owner Decisions",
  subtitle: "Everything only you can decide, with the evidence and what follows. Nothing here is saved or approved for you.",
  async load() {
    const [policy, costs, control] = await Promise.all([wsGet("/risk/policy"), wsGet("/costs/evidence"), wsGet("/control")]);
    return {
      policy: policy.ok ? policy.payload : null,
      costs: costs.ok ? costs.payload : null,
      control: control.ok ? control.payload : null,
      errors: [policy, costs, control].filter((r) => !r.ok).map((r) => failure(r, "A source could not be read.")),
    };
  },
  render(s) {
    const d = decisions(s);
    const summary = d.openCount
      ? `<p class="tr-flag warn" id="owner-decisions-summary">${d.openCount} decision${d.openCount === 1 ? " is" : "s are"} open. While any of M-1 to M-7 is open, the Risk Engine approves no manual order.</p>`
      : `<p class="small" id="owner-decisions-summary">Every decision listed is made. The Risk Engine still checks every order, and order sending stays unavailable in this version.</p>`;
    const errors = s.errors.length ? `<p class="tr-flag bad">${esc(s.errors.join(" "))} Anything that could not be read is shown as unknown, never as decided.</p>` : "";
    const activation = `<ul class="ws-list" id="owner-activation">${d.activation.map(([k, v, detail]) => `<li><strong>${esc(k)}</strong> — ${esc(v)}<small class="tr-sub">${esc(detail)}</small></li>`).join("")}</ul>`;
    return `${errors}${summary}${panel("Decisions", "M-1 to M-7 and M15", table(d.rows))}${panel("Not available in this version", "Needs separate authorisation", activation)}`;
  },
});
