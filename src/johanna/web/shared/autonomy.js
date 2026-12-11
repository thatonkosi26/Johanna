// Operating-mode control in the topbar: the current mode, readiness and the emergency stop.
// The backend enforces everything (raising needs an administrator and, for AUTONOMOUS, a fresh
// passing readiness check; lowering and the emergency stop are open to every signed-in user).
// Execution stays disabled in this version whatever the mode.
import { esc } from "./format.js";
import { isAdmin } from "./session.js";
import { closeDialog, confirmDialog, openDialog, toast } from "./ui.js";
import { failure, refreshWorkspacePage, wsGet, wsPost } from "./workspace.js";

export const control = { state: null, error: null };
const MODE_COPY = {
  MANUAL: ["Manual", "The agent does nothing on its own. You analyse, decide and trade yourself."],
  ASSISTED: ["Assisted", "The agent monitors, ranks and prepares plans. Nothing is submitted without your explicit approval."],
  AUTONOMOUS: ["Autonomous", "The agent may act within every restriction after a fresh readiness check. Execution is still disabled in this version."],
};

// Human-readable mode for pages (Agent, Guardrails): kept current by renderAutonomy().
export function modeText() {
  const s = control.state;
  if (!s) return control.error ? "Unknown" : "Loading…";
  if (s.emergency_stop?.engaged) return `${MODE_COPY[s.mode]?.[0] ?? s.mode} · emergency stop engaged`;
  return MODE_COPY[s.mode]?.[0] ?? s.mode;
}

export async function loadControl() {
  const result = await wsGet("/control");
  if (result.ok) { control.state = result.payload; control.error = null; } else { control.error = failure(result); }
  renderAutonomy();
  document.dispatchEvent(new CustomEvent("johanna:control-loaded"));
  return control.state;
}

export function renderAutonomy() {
  const s = control.state;
  const label = document.querySelector("#mode-label");
  const button = document.querySelector("#autonomy-button");
  const stop = document.querySelector("#emergency-button");
  for (const element of document.querySelectorAll("[data-mode-value]")) element.textContent = modeText();
  if (!label || !button) return;
  const mode = s?.mode ?? "MANUAL";
  const stopped = s?.emergency_stop?.engaged === true;
  label.textContent = stopped ? "STOPPED" : mode;
  button.dataset.mode = stopped ? "STOPPED" : mode;
  button.title = s ? `${MODE_COPY[mode][1]}${stopped ? " The emergency stop is engaged." : ""}` : control.error || "Operating mode";
  if (stop) {
    stop.disabled = stopped;
    stop.title = stopped ? "The emergency stop is engaged" : "Emergency stop: stop the agent immediately";
  }
}

function attentionMarkup(attention) {
  if (!attention) return "";
  const rows = [...(attention.positions || []).map((p) => `Position ${p.symbol} ${p.type} ${p.volume} (SL ${p.sl ?? "none"}, TP ${p.tp ?? "none"})`),
    ...(attention.orders || []).map((o) => `Pending order ${o.symbol} ${o.type} ${o.volume_current}`)];
  return `<div class="notice" role="status"><strong>Needs your attention</strong><p>${esc(attention.note || attention.reason || "")}</p>${rows.length ? `<ul class="ws-list">${rows.map((r) => `<li>${esc(r)}</li>`).join("")}</ul>` : "<p class=\"small muted\">No open positions or pending orders were reported.</p>"}</div>`;
}

function dialogBody(s) {
  const readiness = s.readiness || {};
  const admin = isAdmin();
  const options = s.modes.map((mode) => {
    const [title, copy] = MODE_COPY[mode];
    const current = mode === s.mode;
    return `<label class="mode-option${current ? " current" : ""}"><input type="radio" name="mode" value="${mode}" ${current ? "checked" : ""}><span><strong>${esc(title)}</strong><small>${esc(copy)}</small></span></label>`;
  }).join("");
  const problems = (readiness.problems || []).map((p) => `<li>${esc(p)}</li>`).join("");
  const latest = readiness.latest;
  const checks = latest ? latest.checks.map((c) => `<li class="check-${c.status}"><strong>${esc(c.check.replaceAll("_", " "))}</strong> ${c.status === "pass" ? "passed" : "failed"}${c.blocking ? "" : " (informational)"}: ${esc(c.detail)}</li>`).join("") : "";
  return `<p class="dialog-copy">The mode controls only what the agent may do on its own. Every feature of Johanna stays available to you in every mode.</p>
    ${s.emergency_stop?.engaged ? `<div class="notice danger" role="alert"><strong>Emergency stop engaged</strong> by ${esc(s.emergency_stop.by)}: ${esc(s.emergency_stop.reason)}. ${admin ? "Release it to resume (the mode returns to Manual)." : "An administrator must release it."}</div>` : ""}
    <fieldset class="mode-options"><legend class="sr-only">Operating mode</legend>${options}</fieldset>
    ${admin ? "" : '<p class="small muted">You can lower the mode or stop the agent. Raising it needs an administrator.</p>'}
    <div class="readiness-box"><div class="readiness-head"><strong>Readiness for Autonomous</strong>${readiness.valid_for_autonomous ? '<span class="ws-chip good">Valid</span>' : '<span class="ws-chip warn">Not valid</span>'}</div>
      ${problems ? `<ul class="ws-list">${problems}</ul>` : ""}
      ${checks ? `<details><summary>Latest check ${esc(latest.checked_at)}</summary><ul class="check-list">${checks}</ul></details>` : ""}
      ${admin ? '<button class="button" type="button" data-autonomy-action="readiness">Run readiness check</button>' : ""}</div>
    <p class="small muted">${esc(s.execution?.note || "Execution is disabled in this version.")}</p>
    <div id="autonomy-message" class="form-error" role="alert"></div>`;
}

export async function openAutonomyDialog() {
  const s = (await loadControl()) || null;
  if (!s) { toast(control.error || "The operating mode could not be read.", { tone: "bad" }); return; }
  openDialog({
    title: "Operating mode",
    wide: true,
    body: dialogBody(s),
    actions: [
      ...(s.emergency_stop?.engaged && isAdmin() ? [["release", "Release emergency stop", "button"]] : []),
      ["cancel", "Close", "ghost-button"],
      ["apply", "Apply mode", "button primary"],
    ],
    onAction: async (action, dialog) => {
      const message = dialog.querySelector("#autonomy-message");
      if (action === "cancel") return closeDialog();
      if (action === "release") {
        const result = await wsPost("/control/emergency-release", {});
        if (!result.ok) { message.textContent = failure(result); return; }
        toast("Emergency stop released. Mode is Manual.");
        closeDialog(); await loadControl(); refreshWorkspacePage(); return;
      }
      if (action === "apply") {
        const requested = dialog.querySelector('input[name="mode"]:checked')?.value;
        if (!requested || requested === control.state.mode) return closeDialog();
        if (requested === "AUTONOMOUS") {
          const ok = await confirmDialog({ title: "Enable Autonomous mode?", message: "The agent may then prepare and submit its own plans within every restriction. Every submission is still re-checked by the Risk Engine and refused at the execution boundary in this version.", confirm: "Enable Autonomous" });
          if (!ok) return;
        }
        const result = await wsPost("/control/mode", { mode: requested, expected_version: control.state.version });
        if (!result.ok) {
          const reasons = result.payload?.detail?.reasons;
          const text = reasons?.length ? reasons.join("; ") : failure(result);
          if (message && document.contains(message)) message.textContent = text;
          else toast(`The mode was not changed: ${text}`, { tone: "bad", timeout: 8000 });
          return;
        }
        closeDialog();
        control.state = result.payload;
        renderAutonomy();
        toast(`Mode set to ${requested}.`);
        if (result.payload.attention) showAttention(result.payload.attention, `Mode lowered to ${requested}`);
        refreshWorkspacePage();
      }
    },
  });
}

function showAttention(attention, title) {
  openDialog({ title, body: `<p class="dialog-copy">Pending plans were withdrawn and the agent makes no new entries.</p>${attentionMarkup(attention)}`, actions: [["ok", "Understood", "button primary"]], onAction: () => closeDialog() });
}

export async function engageEmergencyStop() {
  const ok = await confirmDialog({ title: "Emergency stop", message: "Stop the agent immediately: pending plans are withdrawn and no new entries are made. Open positions and broker-side stop-loss and take-profit orders are left in place.", confirm: "Stop the agent", tone: "danger" });
  if (!ok) return;
  const result = await wsPost("/control/emergency-stop", { reason: "Engaged from the topbar" });
  if (!result.ok) { toast(failure(result), { tone: "bad" }); return; }
  control.state = result.payload;
  renderAutonomy();
  showAttention(result.payload.attention, "Emergency stop engaged");
  refreshWorkspacePage();
}

document.addEventListener("click", async (event) => {
  if (event.target.closest("#autonomy-button")) { event.preventDefault(); openAutonomyDialog(); return; }
  if (event.target.closest("#emergency-button")) { event.preventDefault(); engageEmergencyStop(); return; }
  const action = event.target.closest("[data-autonomy-action]")?.dataset.autonomyAction;
  if (action === "readiness") {
    const button = event.target.closest("button");
    button.disabled = true;
    const result = await wsPost("/control/readiness", {});
    button.disabled = false;
    if (!result.ok) { toast(failure(result), { tone: "bad" }); return; }
    toast(result.payload.passed ? "Readiness check passed." : "Readiness check failed: see the reasons.", { tone: result.payload.passed ? "info" : "bad" });
    closeDialog();
    openAutonomyDialog();
  }
});
