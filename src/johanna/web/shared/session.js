// Client side of the server-session authentication (backend/auth). The browser never decides
// who the user is or what they may do: the HttpOnly cookie is invisible to this code, the role
// shown here comes from GET /auth/session, and the backend re-checks every request. This
// module only (1) remembers the session's CSRF token in memory (never in storage), (2) adds it
// to state-changing same-origin requests and (3) reacts to the backend's 401/403 answers.

export const ROLE_ADMIN = "ADMINISTRATOR";
export const ROLE_TRADER = "TRADER";

export const session = {
  checked: false,
  authenticated: false,
  setupRequired: false,
  user: null,
  csrf: null,
  expiresAt: null,
  unreachable: false,
};

export const isAdmin = () => session.user?.role === ROLE_ADMIN;
export const currentUser = () => session.user;

const STATE_CHANGING = new Set(["POST", "PUT", "PATCH", "DELETE"]);
const nativeFetch = window.fetch.bind(window);
const listeners = new Set();

// Event names: "expired" (the backend answered 401 to a signed-in page), "password" (a temporary
// password must be changed first), "changed" (session state was refreshed).
export function onSession(listener) {
  listeners.add(listener);
  return () => listeners.delete(listener);
}
function emit(kind, detail) {
  for (const listener of listeners) {
    try { listener(kind, detail); } catch { /* one listener never breaks another */ }
  }
}

function sameOrigin(input) {
  try {
    const url = new URL(typeof input === "string" ? input : input.url, window.location.href);
    return url.origin === window.location.origin ? url : null;
  } catch {
    return null;
  }
}

// Every module keeps calling fetch() as before; the CSRF header is added here, once.
window.fetch = async (input, init = {}) => {
  const url = sameOrigin(input);
  const method = String(init.method || (typeof input === "object" && input.method) || "GET").toUpperCase();
  if (url && STATE_CHANGING.has(method) && session.csrf) {
    const headers = new Headers(init.headers || (typeof input === "object" ? input.headers : undefined));
    headers.set("X-CSRF-Token", session.csrf);
    init = { ...init, headers, credentials: "same-origin" };
  }
  const response = await nativeFetch(input, init);
  // Only the authentication gate's own answers change the session state; other 401/403 answers
  // (for example the cost workbench's per-session token) belong to the endpoint.
  // A request still in flight while the user signs out is answered 401 once the server has ended
  // the session: that is the sign-out itself, not an expired session.
  if (url && !url.pathname.startsWith("/auth/") && session.authenticated && !signingOut
      && (response.status === 401 || response.status === 403)) {
    let body = null;
    try { body = await response.clone().json(); } catch { body = null; }
    if (response.status === 401 && body?.error === "authentication_required") {
      markSignedOut();
      emit("expired");
    } else if (response.status === 403 && body?.error === "password_change_required") {
      emit("password");
    }
  }
  return response;
};

function markSignedOut() {
  Object.assign(session, { authenticated: false, user: null, csrf: null, expiresAt: null });
}

async function authJson(path, { method = "GET", body } = {}) {
  let response;
  try {
    response = await window.fetch(path, {
      method,
      cache: "no-store",
      credentials: "same-origin",
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    return { ok: false, status: 0, payload: { error: "backend_unreachable", message: "The Johanna backend did not answer." } };
  }
  let payload = {};
  try { payload = await response.json(); } catch { payload = {}; }
  return { ok: response.ok, status: response.status, payload, retryAfter: response.headers.get("Retry-After") };
}

function adopt(payload) {
  Object.assign(session, {
    checked: true,
    unreachable: false,
    authenticated: payload.authenticated === true,
    setupRequired: payload.setup_required === true,
    user: payload.authenticated ? payload.user : null,
    csrf: payload.authenticated ? payload.csrf_token : null,
    expiresAt: payload.authenticated ? payload.expires_at : null,
  });
  emit("changed");
  return session;
}

export async function refreshSession() {
  const result = await authJson("/auth/session");
  if (!result.ok) {
    markSignedOut();
    Object.assign(session, { checked: true, unreachable: result.status === 0 || result.status >= 500 });
    return session;
  }
  return adopt(result.payload);
}

export async function signIn(username, password) {
  const result = await authJson("/auth/login", { method: "POST", body: { username, password } });
  if (result.ok) adopt(result.payload);
  return result;
}

export async function completeSetup(fields) {
  const result = await authJson("/auth/setup", { method: "POST", body: fields });
  if (result.ok) adopt(result.payload);
  return result;
}

let signingOut = false;
export async function signOut() {
  signingOut = true;
  try {
    await authJson("/auth/logout", { method: "POST", body: {} });
    markSignedOut();
  } finally {
    signingOut = false;
  }
  emit("changed");
}

export async function changePassword(currentPassword, newPassword) {
  const result = await authJson("/api/me/password", {
    method: "POST",
    body: { current_password: currentPassword, new_password: newPassword },
  });
  if (result.ok && result.payload.user) {
    session.user = result.payload.user;
    emit("changed");
  }
  return result;
}

export async function updateProfile(displayName) {
  const result = await authJson("/api/me/profile", { method: "POST", body: { display_name: displayName } });
  if (result.ok && result.payload.user) {
    session.user = result.payload.user;
    emit("changed");
  }
  return result;
}

// Administrator requests (the backend refuses them for any other role).
export const adminApi = {
  users: () => authJson("/api/admin/users"),
  create: (fields) => authJson("/api/admin/users", { method: "POST", body: fields }),
  role: (id, role) => authJson(`/api/admin/users/${encodeURIComponent(id)}/role`, { method: "POST", body: { role } }),
  status: (id, status) => authJson(`/api/admin/users/${encodeURIComponent(id)}/status`, { method: "POST", body: { status } }),
  reset: (id) => authJson(`/api/admin/users/${encodeURIComponent(id)}/reset-password`, { method: "POST", body: {} }),
  revoke: (id) => authJson(`/api/admin/users/${encodeURIComponent(id)}/revoke-sessions`, { method: "POST", body: {} }),
  audit: (limit = 200, before = null) => authJson(`/api/admin/audit?limit=${limit}${before ? `&before=${before}` : ""}`),
};

// A message for a failed authentication request (the backend's own text when it sent one).
export function failureText(result, fallback = "The request failed.") {
  if (result.status === 0) return "The Johanna backend did not answer. Check that it is running.";
  if (result.status === 429) return result.payload?.message || "Too many attempts. Wait a minute and try again.";
  return result.payload?.message || fallback;
}
