// Owner setup gate (2026-12-10). After sign-in, an administrator whose M-1 to M-7 are not all
// settled is held on the setup pages (Owner Decisions, Manual order policy, Costs & Evidence)
// until they are. The backend decides (GET /api/workspace/setup/status); this module only
// follows its answer. If the answer cannot be read, the gate stays closed (fail closed).
// Traders are never gated: the endpoint is administrator only and is not requested for them.
import { failure, wsGet, wsPost } from "./workspace.js";
import { isAdmin } from "./session.js";
import { closeDialog, openDialog, toast } from "./ui.js";
import { esc as escape } from "./format.js";

const FALLBACK_ALLOWED = ["owner-decisions", "risk-policy", "evidence"];
export const setupGate = { status: null, error: null, checked: false };

// Ask the backend again (every route change: an approval or a saved policy opens the platform at
// the next navigation, and an expired approval closes it again).
export async function refreshSetupGate() {
  if (!isAdmin()) {
    Object.assign(setupGate, { status: null, error: null, checked: true });
    return setupGate;
  }
  const result = await wsGet("/setup/status");
  if (result.ok && result.payload && typeof result.payload.blocking === "boolean") {
    Object.assign(setupGate, { status: result.payload, error: null, checked: true });
  } else {
    Object.assign(setupGate, { status: null, error: "Setup status could not be checked.", checked: true });
  }
  return setupGate;
}

// True when this administrator must stay on the setup pages.
export function setupBlocking() {
  if (!isAdmin()) return false;
  if (setupGate.error) return true; // unknown: fail closed
  return Boolean(setupGate.status?.blocking);
}

export const setupPage = () => setupGate.status?.setup_page || "owner-decisions";
export const setupAllows = (page) => (setupGate.status?.allowed_pages || FALLBACK_ALLOWED).includes(page);

// The banner shown on the setup pages while the gate is closed.
export function setupBannerMarkup(esc) {
  if (!setupBlocking()) return "";
  if (setupGate.error) {
    return `<section class="setup-gate" id="setup-gate" data-setup-state="unknown" role="status"><h2>Finish setup to continue</h2><p>${esc(setupGate.error)} Johanna stays on these setup pages until it can confirm M-1 to M-7 are settled. Try again in a moment.</p></section>`;
  }
  const items = setupGate.status.items || [];
  const left = items.filter((i) => !i.done);
  const where = { "risk-policy": "Manual order policy", evidence: "Costs & Evidence" };
  const rows = items
    .map((i) => `<li data-setup-item="${esc(i.id)}" data-setup-done="${i.done ? "yes" : "no"}"><span class="setup-mark ${i.done ? "ok" : "warn"}">${i.done ? "Done" : "To do"}</span> <strong>${esc(i.id)}</strong> ${esc(i.title)}${i.done ? "" : ` — <a href="#${esc(i.page)}">${esc(where[i.page] || i.page)}</a>`}</li>`)
    .join("");
  const policyOpen = left.some((i) => ["M-1", "M-2", "M-3", "M-5", "M-6"].includes(i.id));
  const quick = policyOpen
    ? `<div class="setup-quick"><button class="button primary" type="button" data-setup-suggested>Use suggested settings…</button><span class="small">Fills every empty policy setting with a suggested starting value in one step, and can confirm your MT5 account. You review them first and can change any of them later.</span></div>`
    : "";
  const costsOpen = left.some((i) => i.id.startsWith("M-7"));
  const costs = costsOpen ? `<p class="small" id="setup-costs-note">Commission and slippage need your own approval on <a href="#evidence">Costs &amp; Evidence</a>. At the top of that page, under Trading costs (M-7), each one has a button: first <strong>Fill in</strong> then <strong>Record</strong>, then <strong>Approve</strong> (you type the value back to confirm).</p>` : "";
  const problems = (setupGate.status.problems || []).length ? `<p class="tr-flag bad">${esc(setupGate.status.problems.join(" "))}</p>` : "";
  return `<section class="setup-gate" id="setup-gate" data-setup-state="blocking" role="status"><h2>Finish setup to continue</h2><p>${left.length} of ${items.length} owner decisions still need you. The rest of Johanna opens once all of them are settled. You can sign out or use the emergency stop at any time.</p>${problems}${quick}<ul class="setup-list" id="setup-gate-items">${rows}</ul>${costs}<p class="small">Nothing is set or approved for you. A cost approval lasts 30 days; when one lapses, this step comes back.</p></section>`;
}

// While held, every way to another page is shown as locked (dimmed, not clickable), so only the
// setup pages look reachable. Display only: the router sends any other page back anyway.
const NAV_CONTROLS = "[data-nav-target], [data-page], [data-tab-page], [data-workspace-switch]";
export function applySetupLock(root = document) {
  const blocking = setupBlocking();
  document.body.dataset.setupGate = blocking ? "on" : "";
  root.querySelectorAll(NAV_CONTROLS).forEach((el) => {
    const target = el.dataset.navTarget || el.dataset.page || el.dataset.tabPage || el.dataset.workspaceSwitch;
    // The highlighted current item stays as it is (it already leads to this setup step).
    const locked = blocking && !setupAllows(target) && el.getAttribute("aria-current") !== "page";
    if (locked) {
      if (!el.classList.contains("setup-locked")) el.dataset.setupTitle = el.title || "";
      el.classList.add("setup-locked");
      el.setAttribute("aria-disabled", "true");
      el.setAttribute("tabindex", "-1");
      el.title = "Finish setup first: M-1 to M-7";
      if (el.tagName === "BUTTON") el.disabled = true;
    } else if (el.classList.contains("setup-locked")) {
      el.classList.remove("setup-locked");
      el.removeAttribute("aria-disabled");
      el.removeAttribute("tabindex");
      el.title = el.dataset.setupTitle || "";
      delete el.dataset.setupTitle;
      if (el.tagName === "BUTTON") el.disabled = false;
    }
  });
}

// "Use suggested settings": review, then one audited policy version (empty values only).
const SUGGESTED_ROWS = [
  ["M-1", "Drawdown limits", "3% a day and 10% overall, from your highest balance"],
  ["M-2", "Maximum spread", "EUR/USD 2.0 pips, GBP/USD 2.5 pips, USD/JPY 2.5 pips"],
  ["M-3", "Maximum slippage", "1.0 pip (10 points)"],
  ["M-5", "Confirmation time limit", "60 seconds"],
];
document.addEventListener("click", (event) => {
  if (!event.target.closest?.("[data-setup-suggested]")) return;
  const open = new Set((setupGate.status?.items || []).filter((i) => !i.done).map((i) => i.id));
  const rows = SUGGESTED_ROWS.map(([id, name, value]) => `<li data-suggested="${id}"><strong>${id}</strong> ${escape(name)}: ${escape(value)}${open.has(id) ? "" : " <span class=\"small\">(already set: kept as you set it)</span>"}</li>`).join("");
  openDialog({
    title: "Use suggested settings",
    body: `<p>These starting values fill only the settings you have not set. Nothing you already set changes, and you can edit every value later on the Manual order policy page.</p><ul class="setup-list" id="setup-suggested-list">${rows}</ul>
      <label class="check-row"><input type="checkbox" id="setup-confirm-account" ${open.has("M-6") ? "checked" : "disabled"}> <span><strong>M-6</strong> Also confirm the account MT5 is connected to now (broker, server, account type and currency are copied from MT5)${open.has("M-6") ? "" : " — already confirmed"}</span></label>
      <p class="form-error" id="setup-suggested-error" role="alert"></p>`,
    actions: [["cancel", "Cancel", "ghost-button"], ["apply", "Apply these settings", "button primary"]],
    onAction: async (action, dialog, button) => {
      if (action === "cancel") return closeDialog();
      button.disabled = true;
      const confirm = dialog.querySelector("#setup-confirm-account");
      const result = await wsPost("/setup/suggested", { confirm_account: Boolean(confirm?.checked && !confirm.disabled) });
      if (!result.ok) {
        button.disabled = false;
        dialog.querySelector("#setup-suggested-error").textContent = failure(result, "The settings could not be saved.");
        return;
      }
      closeDialog();
      toast("Suggested settings saved as a new policy version. You can change them at any time.");
      await refreshSetupGate();
      window.dispatchEvent(new HashChangeEvent("hashchange"));
    },
  });
});
