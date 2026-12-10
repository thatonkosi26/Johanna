// Shared interface primitives: toasts, modal dialogs (focus-trapped, Escape closes, the rest of
// the page inert while open) and the icon set used by the shell and the public pages.
import { esc } from "./format.js";

export const ICON_PATHS = {
  dashboard: '<rect x="3" y="3" width="7" height="9" rx="2"/><rect x="14" y="3" width="7" height="5" rx="2"/><rect x="14" y="12" width="7" height="9" rx="2"/><rect x="3" y="16" width="7" height="5" rx="2"/>',
  markets: '<path d="M3 3v18h18"/><path d="m7 15 4-4 3 3 6-7"/>',
  agent: '<rect x="4" y="7" width="16" height="12" rx="3"/><path d="M12 3v4M9 12h.01M15 12h.01M9 16h6"/>',
  positions: '<path d="M4 6h16M4 12h10M4 18h7"/>',
  journal: '<path d="M6 3h11a2 2 0 0 1 2 2v16l-3-2-3 2-3-2-3 2V5a2 2 0 0 1 2-2Z"/><path d="M9 8h6M9 12h6"/>',
  more: '<circle cx="5" cy="12" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="19" cy="12" r="1.6"/>',
  admin: '<path d="M12 3 20 6v5c0 5-3.4 8.2-8 10-4.6-1.8-8-5-8-10V6l8-3Z"/><path d="M9.5 12h5M12 9.5v5"/>',
  users: '<circle cx="9" cy="8" r="3.5"/><path d="M2.5 20a6.5 6.5 0 0 1 13 0"/><path d="M16 4.5a3.5 3.5 0 0 1 0 7M18 14a6.5 6.5 0 0 1 3.5 6"/>',
  research: '<path d="M10 3v6L4.5 18.5A1.7 1.7 0 0 0 6 21h12a1.7 1.7 0 0 0 1.5-2.5L14 9V3"/><path d="M8.5 3h7M7 15h10"/>',
  configuration: '<path d="M4 6h16M4 12h16M4 18h16"/><circle cx="8" cy="6" r="2"/><circle cx="16" cy="12" r="2"/><circle cx="11" cy="18" r="2"/>',
  operations: '<path d="M12 2v4M12 18v4M4.9 4.9l2.8 2.8M16.3 16.3l2.8 2.8M2 12h4M18 12h4M4.9 19.1l2.8-2.8M16.3 7.7l2.8-2.8"/><circle cx="12" cy="12" r="3"/>',
  performance: '<path d="M4 20V10M10 20V4M16 20v-7M2 20h20"/>',
  guardrails: '<path d="M12 3 20 6v5c0 5-3.4 8.2-8 10-4.6-1.8-8-5-8-10V6l8-3Z"/><path d="m8.5 12 2.2 2.2 4.8-5"/>',
  settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.9-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.9.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.9 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.9l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.9.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.9-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.9V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1Z"/>',
  bell: '<path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.9 1.9 0 0 0 3.4 0"/>',
  user: '<circle cx="12" cy="8" r="3.5"/><path d="M5 20a7 7 0 0 1 14 0"/>',
  logout: '<path d="M15 4h3a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2h-3M10 17l5-5-5-5M15 12H3"/>',
  swap: '<path d="M7 4 3 8l4 4M3 8h14M17 20l4-4-4-4M21 16H7"/>',
  close: '<path d="M6 6l12 12M18 6 6 18"/>',
  lock: '<rect x="4" y="10" width="16" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3"/>',
  key: '<circle cx="8" cy="15" r="4"/><path d="m10.8 12.2 9.2-9.2M17 6l3 3M14 9l2 2"/>',
  eye: '<path d="M2.5 12s3.3-6 9.5-6 9.5 6 9.5 6-3.3 6-9.5 6-9.5-6-9.5-6Z"/><circle cx="12" cy="12" r="2.5"/>',
  eyeOff: '<path d="m3 3 18 18M10.6 6.2A10 10 0 0 1 12 6c6.2 0 9.5 6 9.5 6a15 15 0 0 1-3 3.7M6.2 6.3C3.8 7.8 2.5 12 2.5 12s3.3 6 9.5 6c.9 0 1.8-.1 2.6-.4"/><path d="M9.9 9.9a3 3 0 0 0 4.2 4.2"/>',
  arrowRight: '<path d="M4 12h15M13 6l6 6-6 6"/>',
  arrowLeft: '<path d="M20 12H5M11 6l-6 6 6 6"/>',
  check: '<path d="m5 12 4.5 4.5L19 7"/>',
  alert: '<path d="M12 3 2 20h20L12 3Z"/><path d="M12 10v4M12 17h.01"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  chart: '<path d="M4 19V5M4 19h16"/><path d="m7 15 3-4 3 2 5-7"/>',
  layers: '<path d="m12 3 9 5-9 5-9-5 9-5Z"/><path d="m3 12 9 5 9-5M3 16l9 5 9-5"/>',
  file: '<path d="M7 3h7l5 5v13H7a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2Z"/><path d="M14 3v6h5M9 13h6M9 17h6"/>',
  database: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v14c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3"/>',
  target: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="4"/><circle cx="12" cy="12" r=".8"/>',
  pause: '<rect x="6" y="5" width="4" height="14" rx="1"/><rect x="14" y="5" width="4" height="14" rx="1"/>',
  copy: '<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15V5a2 2 0 0 1 2-2h10"/>',
};

export function svgIcon(name, className = "") {
  return `<svg class="j-icon ${className}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">${ICON_PATHS[name] ?? ""}</svg>`;
}

// ---------------------------------------------------------------- toasts
export function toast(message, { tone = "info", timeout = 4200 } = {}) {
  let host = document.querySelector("#j-toasts");
  if (!host) {
    host = document.createElement("div");
    host.id = "j-toasts";
    host.className = "j-toasts";
    host.setAttribute("role", "status");
    host.setAttribute("aria-live", "polite");
    document.body.append(host);
  }
  const item = document.createElement("div");
  item.className = `j-toast ${tone}`;
  item.innerHTML = `${svgIcon(tone === "bad" ? "alert" : "check")}<span>${esc(message)}</span>`;
  host.append(item);
  setTimeout(() => item.remove(), timeout);
}

// ---------------------------------------------------------------- dialogs
const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';
let active = null;

export const dialogOpen = () => Boolean(active);

function setBackgroundInert(inert) {
  for (const id of ["#app-shell", "#public-root"]) {
    const element = document.querySelector(id);
    if (!element) continue;
    if (inert) element.setAttribute("inert", "");
    else element.removeAttribute("inert");
  }
}

// Opens a modal dialog. `body` is trusted markup built by the caller (values escaped there).
// Returns the dialog element; `onAction(action, dialog)` receives clicks on [data-dialog-action].
export function openDialog({ title, body, actions = [], onAction = null, labelledBy = "j-dialog-title", wide = false }) {
  closeDialog();
  const previous = document.activeElement;
  const scrim = document.createElement("div");
  scrim.className = "j-scrim";
  scrim.innerHTML = `<div class="j-dialog${wide ? " wide" : ""}" role="dialog" aria-modal="true" aria-labelledby="${labelledBy}" tabindex="-1">
      <div class="j-dialog-head"><h2 id="j-dialog-title">${esc(title)}</h2><button class="icon-button" type="button" data-dialog-close aria-label="Close dialog">${svgIcon("close")}</button></div>
      <div class="j-dialog-body">${body}</div>
      ${actions.length ? `<div class="j-dialog-actions">${actions.map(([action, label, cls = "button"]) => `<button class="${cls}" type="button" data-dialog-action="${esc(action)}">${esc(label)}</button>`).join("")}</div>` : ""}
    </div>`;
  document.body.append(scrim);
  setBackgroundInert(true);
  const dialog = scrim.querySelector(".j-dialog");
  active = { scrim, dialog, previous, onAction };
  scrim.addEventListener("click", (event) => {
    if (event.target === scrim || event.target.closest("[data-dialog-close]")) return closeDialog();
    const button = event.target.closest("[data-dialog-action]");
    if (button && active?.onAction) active.onAction(button.dataset.dialogAction, dialog, button);
  });
  (dialog.querySelector("[autofocus]") || dialog.querySelector(FOCUSABLE) || dialog).focus();
  return dialog;
}

export function closeDialog() {
  if (!active) return;
  const { scrim, previous } = active;
  active = null;
  scrim.remove();
  setBackgroundInert(false);
  if (previous && document.contains(previous)) previous.focus();
}

document.addEventListener("keydown", (event) => {
  if (!active) return;
  if (event.key === "Escape") {
    event.preventDefault();
    closeDialog();
    return;
  }
  if (event.key !== "Tab") return;
  const items = [...active.dialog.querySelectorAll(FOCUSABLE)].filter((element) => element.offsetParent !== null);
  if (!items.length) {
    event.preventDefault();
    active.dialog.focus();
    return;
  }
  const first = items[0];
  const last = items.at(-1);
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  } else if (!active.dialog.contains(document.activeElement)) {
    event.preventDefault();
    first.focus();
  }
});

// Ask for confirmation; resolves true only on the explicit confirm button.
export function confirmDialog({ title, message, confirm = "Confirm", tone = "primary" }) {
  return new Promise((resolve) => {
    let settled = false;
    const done = (value) => {
      if (settled) return;
      settled = true;
      observer.disconnect();
      closeDialog();
      resolve(value);
    };
    openDialog({
      title,
      body: `<p class="dialog-copy">${esc(message)}</p>`,
      actions: [["cancel", "Cancel", "button ghost-button"], ["confirm", confirm, `button ${tone}`]],
      onAction: (action) => done(action === "confirm"),
    });
    // Closing by Escape, the close button or the scrim counts as cancel.
    const observer = new MutationObserver(() => { if (!active) done(false); });
    observer.observe(document.body, { childList: true });
  });
}
