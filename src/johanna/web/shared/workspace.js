// Workspace pages backed by /api/workspace/* (operating mode, account configuration, Trading,
// Edge, News, Notebook, Intelligence, Sanctuary, Academy, AI settings). A page registers a loader
// and a renderer; the shell calls loadWorkspacePage(id) when the page opens. Every request is
// authorised by the backend (role and CSRF); nothing here decides permissions.
import { state } from "./state.js";
import { emptyState, esc, pageHeading, setInner } from "./format.js";

export async function wsRequest(path, { method = "GET", body } = {}) {
  try {
    const response = await fetch(`/api/workspace${path}`, {
      method,
      headers: body === undefined ? {} : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
      credentials: "same-origin",
    });
    let payload = {};
    try { payload = await response.json(); } catch { payload = {}; }
    return { ok: response.ok, status: response.status, payload };
  } catch {
    return { ok: false, status: 0, payload: { message: "The Johanna backend did not answer." } };
  }
}
export const wsGet = (path) => wsRequest(path);
export const wsPost = (path, body = {}) => wsRequest(path, { method: "POST", body });
export const failure = (result, fallback = "The request failed.") =>
  result.status === 403 && result.payload?.error === "forbidden"
    ? "This action needs an administrator."
    : result.payload?.message || fallback;

const PAGES = new Map();
export const workspaceCache = {};

// spec: { title, subtitle, load: async () => data, render: (data) => markup, after?: (root, data) => void }
export function registerWorkspacePage(id, spec) { PAGES.set(id, spec); }
export const isWorkspacePage = (id) => PAGES.has(id);

export function workspacePage(id) {
  const spec = PAGES.get(id);
  const cached = workspaceCache[id];
  const body = cached?.data !== undefined ? spec.render(cached.data) : emptyState("Loading", "Reading the latest records.");
  return `${pageHeading(spec.title, spec.subtitle, spec.headingExtra ? spec.headingExtra() : "")}<div class="ws-root" id="ws-root" data-ws-page="${esc(id)}" aria-busy="${cached?.data === undefined}">${body}</div>`;
}

// Loads of one page can overlap (a page open and the refresh after an action); only the newest
// answer is shown, so an older, slower read can never overwrite what an action just changed.
const loadSequence = {};

export async function loadWorkspacePage(id) {
  const spec = PAGES.get(id);
  if (!spec) return;
  const mine = (loadSequence[id] = (loadSequence[id] ?? 0) + 1);
  let data;
  try {
    data = await spec.load();
  } catch (error) {
    data = { __error: error?.message || "The page could not be loaded." };
  }
  if (mine !== loadSequence[id]) return;
  workspaceCache[id] = { data, at: Date.now() };
  renderWorkspacePage(id);
}

export function renderWorkspacePage(id) {
  if (state.page !== id) return;
  let root = document.querySelector(`#ws-root[data-ws-page="${id}"]`);
  const spec = PAGES.get(id);
  if (!root || !spec) return;
  const data = workspaceCache[id]?.data;
  // A fresh container on every render: listeners a page's after() attached to the previous
  // render are dropped with it, so a refresh never stacks a second handler (one click, one
  // request).
  const fresh = root.cloneNode(false);
  root.replaceWith(fresh);
  root = fresh;
  root.setAttribute("aria-busy", "false");
  if (data?.__error) {
    setInner(root, `<section class="panel">${emptyState("Unavailable", data.__error, "error-state")}</section>`);
    return;
  }
  setInner(root, spec.render(data));
  spec.after?.(root, data);
}

// render() rebuilds the open page's markup from the cache (every full dashboard render); the
// page's handlers (after()) must be attached to that new markup too, or its forms and buttons
// silently stop working (a form would then submit as a plain page reload).
export function reattachWorkspacePage(id) {
  if (workspaceCache[id]?.data !== undefined) renderWorkspacePage(id);
}

export const refreshWorkspacePage = (id = state.page) => (PAGES.has(id) ? loadWorkspacePage(id) : null);

// ------------------------------------------------------------------ small shared markup
export function chip(text, tone = "") {
  return `<span class="ws-chip ${esc(tone)}">${esc(text)}</span>`;
}
export function panel(title, meta, inner, extraClass = "") {
  return `<section class="panel ${extraClass}"><div class="panel-head"><span class="panel-title">${esc(title)}</span><span class="panel-meta">${meta ?? ""}</span></div>${inner}</section>`;
}
export function list(items, empty = "None recorded.") {
  return items?.length ? `<ul class="ws-list">${items.map((item) => `<li>${esc(item)}</li>`).join("")}</ul>` : `<p class="muted small">${esc(empty)}</p>`;
}
export const when = (iso) => {
  if (!iso) return "—";
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? esc(iso) : date.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
};
export const num = (value, digits = 2) => (value == null || !Number.isFinite(Number(value)) ? "—" : Number(value).toFixed(digits));
