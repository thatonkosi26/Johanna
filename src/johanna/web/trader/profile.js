// Settings -> Profile & Security: the signed-in user's own account (display name and password).
// Only the user's own record is reachable (/api/me*); a password change signs out every other
// session of this account.
import { esc, pageHeading, stampSeconds } from "../shared/format.js";
import { changePassword, failureText, session, updateProfile } from "../shared/session.js";
import { toast } from "../shared/ui.js";
import { failure, wsGet, wsPost } from "../shared/workspace.js";
import { passwordProblems, strengthLevel } from "../public/auth.js";

// WhatsApp notifications (2026-12-11, CallMeBot): the user's own phone, API key and switches.
const wa = { data: null, error: null };

function whatsappBody() {
  if (wa.error) return `<p class="form-error">${esc(wa.error)}</p>`;
  const d = wa.data;
  if (!d) return `<p class="muted">Loading your WhatsApp settings…</p>`;
  return `<form id="whatsapp-form" class="form-grid" novalidate>
      <label class="form-label" for="wa-phone">WhatsApp phone number</label>
      <input class="form-control" id="wa-phone" name="phone" type="tel" autocomplete="tel" placeholder="+27 82 123 4567" value="${esc(d.phone ?? "")}">
      <p class="form-help">With your country code. Leave empty to remove it.</p>
      <label class="form-label" for="wa-key">CallMeBot API key</label>
      <input class="form-control" id="wa-key" name="apikey" type="password" autocomplete="off" placeholder="${d.has_key ? "Saved (leave empty to keep it)" : "Paste the key CallMeBot sent you"}">
      <p class="form-help">One-time setup: follow <a href="${esc(d.setup_url)}" target="_blank" rel="noopener noreferrer">CallMeBot's instructions</a> to message their bot from this phone; it replies with your personal API key.</p>
      <label class="check-row"><input type="checkbox" name="price_alerts" id="wa-alerts"${d.price_alerts ? " checked" : ""}> Price alerts</label>
      <label class="check-row"><input type="checkbox" name="approved_trades" id="wa-trades"${d.approved_trades ? " checked" : ""}> Approved trade candidates (stop loss, take profit, lot size)</label>
      <p class="form-help">${esc(d.note)}</p>
      <p class="form-error" id="whatsapp-error" role="alert"></p>
      <div class="row-actions"><button class="button primary" type="submit">Save WhatsApp settings</button><button class="button" type="button" data-whatsapp-test${d.phone && d.has_key ? "" : " disabled"}>Send a test message</button></div>
    </form>`;
}

function paintWhatsApp() {
  const host = document.querySelector("#whatsapp-body");
  if (host) host.innerHTML = whatsappBody();
}

export async function loadWhatsApp() {
  const result = await wsGet("/me/whatsapp");
  wa.data = result.ok ? result.payload : null;
  wa.error = result.ok ? null : failure(result, "Your WhatsApp settings could not be read.");
  paintWhatsApp();
}

document.addEventListener("click", async (event) => {
  const button = event.target.closest("[data-whatsapp-test]");
  if (!button) return;
  button.disabled = true;
  const result = await wsPost("/me/whatsapp/test", {});
  button.disabled = false;
  if (!result.ok) toast(failure(result, "The test message was not sent."), { tone: "warn" });
  else if (result.payload?.sent) toast("Test message sent. Check WhatsApp.", { tone: "ok" });
  else toast(`Not delivered: ${String(result.payload?.result ?? "unknown").replaceAll("_", " ")}.`, { tone: "warn" });
});

export function profilePage() {
  setTimeout(loadWhatsApp, 0);
  const user = session.user ?? {};
  return `${pageHeading("Profile & Security", "Your account on this Johanna installation")}
    <div class="dash-grid two">
      <section class="panel"><div class="panel-head"><span class="panel-title">Profile</span><span class="panel-meta">${user.role === "ADMINISTRATOR" ? "ADMINISTRATOR" : "TRADER"}</span></div>
        <form id="profile-form" class="form-grid" novalidate>
          <label class="form-label" for="profile-username">Username</label>
          <input class="form-control" id="profile-username" value="${esc(user.username)}" disabled>
          <p class="form-help">Usernames are changed by an administrator.</p>
          <label class="form-label" for="profile-display">Display name</label>
          <input class="form-control" id="profile-display" name="display_name" maxlength="80" value="${esc(user.display_name)}" autocomplete="name">
          <p class="form-error" id="profile-error" role="alert"></p>
          <div><button class="button primary" type="submit">Save profile</button></div>
        </form>
        <div class="info-list">
          <div class="info-row"><span>Account created</span><strong>${esc(user.created_at ? stampSeconds(user.created_at) : "—")}</strong></div>
          <div class="info-row"><span>Last sign-in</span><strong>${esc(user.last_login_at ? stampSeconds(user.last_login_at) : "—")}</strong></div>
        </div>
      </section>
      <section class="panel" id="whatsapp-panel"><div class="panel-head"><span class="panel-title">WhatsApp notifications</span><span class="panel-meta">CALLMEBOT · YOUR NUMBER ONLY</span></div><div id="whatsapp-body">${whatsappBody()}</div></section>
      <section class="panel"><div class="panel-head"><span class="panel-title">Change password</span><span class="panel-meta">SIGNS OUT YOUR OTHER SESSIONS</span></div>
        <form id="password-form" class="form-grid" novalidate>
          <label class="form-label" for="pw-current">Current password</label>
          <input class="form-control" id="pw-current" name="current" type="password" autocomplete="current-password" required>
          <label class="form-label" for="pw-new">New password</label>
          <input class="form-control" id="pw-new" name="next" type="password" autocomplete="new-password" required minlength="12" aria-describedby="pw-rules">
          <div class="strength" id="pw-strength" data-level="0" aria-hidden="true"><i></i><i></i><i></i><i></i></div>
          <p class="form-help" id="pw-rules">At least 12 characters, not containing your username. A passphrase of several words works well.</p>
          <label class="form-label" for="pw-confirm">Confirm new password</label>
          <input class="form-control" id="pw-confirm" name="confirm" type="password" autocomplete="new-password" required>
          <p class="form-error" id="password-error" role="alert"></p>
          <div><button class="button primary" type="submit">Change password</button></div>
        </form>
      </section>
    </div>`;
}

document.addEventListener("input", (event) => {
  if (event.target.id !== "pw-new") return;
  document.querySelector("#pw-strength")?.setAttribute("data-level", String(strengthLevel(event.target.value)));
});

document.addEventListener("submit", async (event) => {
  if (event.target.id === "profile-form") {
    event.preventDefault();
    const error = event.target.querySelector("#profile-error");
    const result = await updateProfile(String(new FormData(event.target).get("display_name") || "").trim());
    error.textContent = result.ok ? "" : failureText(result, "The profile could not be saved.");
    if (result.ok) toast("Profile saved.", { tone: "ok" });
    return;
  }
  if (event.target.id === "whatsapp-form") {
    event.preventDefault();
    const data = new FormData(event.target);
    const error = event.target.querySelector("#whatsapp-error");
    const result = await wsPost("/me/whatsapp", {
      phone: String(data.get("phone") || "").trim(),
      apikey: String(data.get("apikey") || "").trim(),
      price_alerts: data.get("price_alerts") === "on",
      approved_trades: data.get("approved_trades") === "on",
    });
    if (!result.ok) { error.textContent = failure(result, "Your WhatsApp settings were not saved."); return; }
    wa.data = result.payload;
    paintWhatsApp();
    toast("WhatsApp settings saved.", { tone: "ok" });
    return;
  }
  if (event.target.id !== "password-form") return;
  event.preventDefault();
  const form = event.target;
  const data = new FormData(form);
  const error = form.querySelector("#password-error");
  const next = String(data.get("next") || "");
  const problem = passwordProblems(next, session.user?.username) || (next !== data.get("confirm") ? "The new passwords do not match." : "");
  if (problem) {
    error.textContent = problem;
    return;
  }
  const result = await changePassword(String(data.get("current") || ""), next);
  if (!result.ok) {
    error.textContent = failureText(result, "The password could not be changed.");
    return;
  }
  form.reset();
  error.textContent = "";
  document.querySelector("#pw-strength")?.setAttribute("data-level", "0");
  toast("Password changed. Your other sessions were signed out.", { tone: "ok" });
});
