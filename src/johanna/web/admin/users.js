// Admin -> Users -> User Management. Every action is an explicit administrator request; the
// backend re-checks the actor's role, protects the last active administrator, revokes sessions
// on suspension/role change/reset and writes the audit record. Temporary passwords are shown
// once in a dialog and never kept in page state.
import { esc, pageHeading, stampSeconds } from "../shared/format.js";
import { ROLE_ADMIN, ROLE_TRADER, adminApi, failureText, session } from "../shared/session.js";
import { closeDialog, confirmDialog, openDialog, svgIcon, toast } from "../shared/ui.js";

export const usersState = { list: null, error: null, busy: false, filter: "", seq: 0 };

const roleLabel = (role) => (role === ROLE_ADMIN ? "Administrator" : "Trader");
const when = (iso) => (iso ? stampSeconds(iso) : "Never");

export async function loadUsers() {
  const seq = ++usersState.seq;
  const result = await adminApi.users();
  if (seq !== usersState.seq) return;
  if (result.ok) {
    usersState.list = result.payload.users;
    usersState.error = null;
  } else {
    usersState.error = failureText(result, "The user list could not be loaded.");
  }
  renderUsers();
}

export function renderUsers() {
  const root = document.querySelector("#users-root");
  if (root) root.innerHTML = usersContent();
  const summary = document.querySelector("#admin-users-summary");
  if (summary) summary.innerHTML = usersSummary();
  document.dispatchEvent(new CustomEvent("johanna:users-loaded"));
}

export function usersSummary() {
  const list = usersState.list;
  if (!list) return `<div class="kpi"><small>Accounts</small><strong>${usersState.error ? "Unavailable" : "Loading"}</strong></div>`;
  const active = list.filter((u) => u.status === "ACTIVE");
  const admins = active.filter((u) => u.role === ROLE_ADMIN).length;
  const suspended = list.length - active.length;
  const sessions = list.reduce((total, u) => total + (u.active_sessions || 0), 0);
  return `<div class="kpi"><small>Accounts</small><strong>${list.length}</strong><span>${active.length} active</span></div>
    <div class="kpi"><small>Administrators</small><strong>${admins}</strong><span>active</span></div>
    <div class="kpi"><small>Suspended</small><strong>${suspended}</strong><span>cannot sign in</span></div>
    <div class="kpi"><small>Signed-in sessions</small><strong>${sessions}</strong><span>across all users</span></div>`;
}

export function usersPage() {
  return `${pageHeading("User Management", "Accounts, roles and sessions for this Johanna installation", `<button class="button primary" type="button" data-user-create>${svgIcon("users")}<span>Create account</span></button>`)}
    <div class="kpi-grid" id="admin-users-summary">${usersSummary()}</div>
    <section class="panel"><div class="panel-head"><span class="panel-title">Accounts</span><span class="panel-meta">NO PUBLIC REGISTRATION · ADMINISTRATORS CREATE ACCOUNTS</span></div>
      <div class="panel-tools"><label class="visually-hidden" for="user-filter">Filter accounts</label><input class="form-control" id="user-filter" type="search" placeholder="Filter by name, username or role" value="${esc(usersState.filter)}" autocomplete="off"></div>
      <div id="users-root">${usersContent()}</div>
    </section>
    <section class="notice"><strong>Invitations without email.</strong> Johanna does not send email. Creating an account or resetting a password produces a one-time temporary password that you pass to the person through a channel you trust. They must choose their own password at first sign-in.</section>`;
}

function usersContent() {
  if (usersState.error) return `<div class="empty-state error-state"><strong>Accounts unavailable</strong>${esc(usersState.error)}</div>`;
  if (!usersState.list) return `<div class="empty-state"><span class="loader"></span><strong>Loading accounts</strong></div>`;
  const needle = usersState.filter.trim().toLowerCase();
  const rows = usersState.list.filter((u) => !needle || [u.username, u.display_name, roleLabel(u.role), u.status].join(" ").toLowerCase().includes(needle));
  if (!rows.length) return `<div class="empty-state"><strong>No matching accounts</strong>Change the filter to see more.</div>`;
  const me = session.user?.id;
  return `<div class="table-wrap"><table class="data-table users-table"><thead><tr><th scope="col">Account</th><th scope="col">Role</th><th scope="col">Status</th><th scope="col">Last sign-in</th><th scope="col">Sessions</th><th scope="col"><span class="visually-hidden">Actions</span></th></tr></thead><tbody>
    ${rows.map((u) => `<tr data-user-row="${esc(u.id)}">
      <td><div class="user-cell"><span class="avatar small">${esc((u.display_name || u.username).slice(0, 1).toUpperCase())}</span><div><strong>${esc(u.display_name)}</strong><small>${esc(u.username)}${u.id === me ? " · you" : ""}</small></div></div></td>
      <td><span class="badge ${u.role === ROLE_ADMIN ? "live" : ""}">${roleLabel(u.role)}</span></td>
      <td><span class="status-pill ${u.status === "ACTIVE" ? "ok" : "bad"}">${u.status === "ACTIVE" ? "Active" : "Suspended"}</span>${u.must_change_password ? '<small class="cell-note">Temporary password</small>' : ""}</td>
      <td>${esc(when(u.last_login_at))}</td>
      <td>${u.active_sessions || 0}</td>
      <td class="row-actions">
        <button class="button small" type="button" data-user-action="role" data-user-id="${esc(u.id)}">${u.role === ROLE_ADMIN ? "Make trader" : "Make administrator"}</button>
        <button class="button small" type="button" data-user-action="status" data-user-id="${esc(u.id)}">${u.status === "ACTIVE" ? "Suspend" : "Reactivate"}</button>
        <button class="button small" type="button" data-user-action="reset" data-user-id="${esc(u.id)}">Reset password</button>
        <button class="button small ghost-button" type="button" data-user-action="revoke" data-user-id="${esc(u.id)}"${u.active_sessions ? "" : " disabled"}>Sign out everywhere</button>
      </td></tr>`).join("")}
  </tbody></table></div>`;
}

function showSecret(title, user, password, note) {
  openDialog({
    title,
    body: `<p class="dialog-copy">Temporary password for <strong>${esc(user.username)}</strong>. It is shown <strong>only now</strong>; copy it and pass it on through a channel you trust.</p>
      <div class="secret-box"><code id="secret-value">${esc(password)}</code><button class="button small" type="button" data-dialog-action="copy">${svgIcon("copy")}<span>Copy</span></button></div>
      <p class="form-help">${esc(note || "The user must choose a new password at first sign-in.")}</p>`,
    actions: [["done", "I have recorded it", "button primary"]],
    onAction: (action, dialog) => {
      if (action === "done") closeDialog();
      else if (action === "copy") copySecret(dialog);
    },
  });
}

async function copySecret(dialog) {
  const value = dialog.querySelector("#secret-value")?.textContent || "";
  try {
    await navigator.clipboard.writeText(value);
    toast("Copied to the clipboard.", { tone: "ok" });
  } catch {
    toast("Copy is not available here; select the text instead.", { tone: "bad" });
  }
}

function openCreate() {
  const dialog = openDialog({
    title: "Create account",
    body: `<form id="user-create-form" class="form-grid" novalidate>
      <label class="form-label" for="new-username">Username</label>
      <input class="form-control" id="new-username" name="username" autocomplete="off" required minlength="3" maxlength="64" autofocus>
      <p class="form-help">The name used to sign in: 3–64 characters, no spaces. Letters, digits and . _ @ + - (for example thato.nkosi, @thato_nkosi or thato@example.com).</p>
      <label class="form-label" for="new-display">Display name <span class="muted">(optional; the full name, spaces allowed)</span></label>
      <input class="form-control" id="new-display" name="display_name" autocomplete="off" maxlength="80">
      <label class="form-label" for="new-role">Role</label>
      <select class="form-control" id="new-role" name="role"><option value="${ROLE_TRADER}">Trader: trading workspace only</option><option value="${ROLE_ADMIN}">Administrator: full access, including users</option></select>
      <p class="form-error" id="user-create-error" role="alert"></p>
    </form>`,
    actions: [["cancel", "Cancel", "button ghost-button"], ["create", "Create account", "button primary"]],
    onAction: (action) => (action === "create" ? submitCreate() : closeDialog()),
  });
  dialog.querySelector("form").addEventListener("submit", (event) => { event.preventDefault(); submitCreate(); });
}

// Mirrors the backend rule (backend/auth/service.py USERNAME) so the problem is explained before
// any request; the backend still validates and remains authoritative.
const USERNAME_RULE = /^(?=.{3,64}$)@?[A-Za-z0-9][A-Za-z0-9._@+-]*$/;

export function usernameProblem(value) {
  if (value.length < 3) return "Enter a username of at least 3 characters.";
  if (value.length > 64) return "A username can be at most 64 characters.";
  if (/\s/.test(value)) return "A username can't contain spaces. Use a dot or underscore instead (for example thato.nkosi), and put the full name in Display name.";
  if (!/^@?[A-Za-z0-9]/.test(value)) return "A username must start with a letter or a digit (or @ followed by a letter or digit).";
  if (!USERNAME_RULE.test(value)) {
    const bad = [...new Set([...value].filter((ch) => !/[A-Za-z0-9._@+-]/.test(ch)))].join(" ");
    return `A username can only use letters, digits and . _ @ + - (not allowed: ${bad}).`;
  }
  return null;
}

async function submitCreate() {
  const form = document.querySelector("#user-create-form");
  if (!form || usersState.busy) return;
  const data = new FormData(form);
  const fields = { username: String(data.get("username") || "").trim(), display_name: String(data.get("display_name") || "").trim() || null, role: data.get("role") };
  const error = form.querySelector("#user-create-error");
  const problem = usernameProblem(fields.username);
  if (problem) {
    error.textContent = problem;
    form.querySelector("#new-username")?.focus();
    return;
  }
  error.textContent = "";
  usersState.busy = true;
  const result = await adminApi.create(fields);
  usersState.busy = false;
  if (!result.ok) {
    error.textContent = failureText(result, "The account could not be created.");
    return;
  }
  closeDialog();
  showSecret("Account created", result.payload.user, result.payload.temporary_password, result.payload.note);
  loadUsers();
}

async function userAction(action, id) {
  const user = usersState.list?.find((u) => u.id === id);
  if (!user || usersState.busy) return;
  const name = user.username;
  let result;
  if (action === "role") {
    const role = user.role === ROLE_ADMIN ? ROLE_TRADER : ROLE_ADMIN;
    const ok = await confirmDialog({ title: "Change role", message: `Make ${name} ${role === ROLE_ADMIN ? "an administrator (full access, including user management)" : "a trader (trading workspace only)"}? Their current sessions are signed out.`, confirm: "Change role" });
    if (!ok) return;
    usersState.busy = true;
    result = await adminApi.role(id, role);
  } else if (action === "status") {
    const suspend = user.status === "ACTIVE";
    const ok = await confirmDialog({ title: suspend ? "Suspend account" : "Reactivate account", message: suspend ? `Suspend ${name}? They are signed out everywhere and cannot sign in until reactivated.` : `Reactivate ${name}? They can sign in again with their existing password.`, confirm: suspend ? "Suspend" : "Reactivate", tone: suspend ? "danger" : "primary" });
    if (!ok) return;
    usersState.busy = true;
    result = await adminApi.status(id, suspend ? "SUSPENDED" : "ACTIVE");
  } else if (action === "reset") {
    const ok = await confirmDialog({ title: "Reset password", message: `Issue a new temporary password for ${name}? Their current password stops working and all their sessions are signed out.`, confirm: "Reset password", tone: "danger" });
    if (!ok) return;
    usersState.busy = true;
    result = await adminApi.reset(id);
    usersState.busy = false;
    if (result.ok) {
      showSecret("Password reset", result.payload.user, result.payload.temporary_password, result.payload.note);
      return loadUsers();
    }
  } else if (action === "revoke") {
    const ok = await confirmDialog({ title: "Sign out everywhere", message: `End every signed-in session of ${name}?`, confirm: "Sign out sessions" });
    if (!ok) return;
    usersState.busy = true;
    result = await adminApi.revoke(id);
  }
  usersState.busy = false;
  if (!result) return;
  if (result.ok) toast(action === "revoke" ? `${result.payload.sessions_revoked} session(s) signed out.` : "Account updated.", { tone: "ok" });
  else toast(failureText(result, "The change was refused."), { tone: "bad", timeout: 6500 });
  loadUsers();
}

document.addEventListener("click", (event) => {
  if (event.target.closest("[data-user-create]")) return openCreate();
  const button = event.target.closest("[data-user-action]");
  if (button) userAction(button.dataset.userAction, button.dataset.userId);
});
document.addEventListener("input", (event) => {
  if (event.target.id !== "user-filter") return;
  usersState.filter = event.target.value;
  const root = document.querySelector("#users-root");
  if (root) root.innerHTML = usersContent();
});
