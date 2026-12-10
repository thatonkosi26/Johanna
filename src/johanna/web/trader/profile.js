// Settings -> Profile & Security: the signed-in user's own account (display name and password).
// Only the user's own record is reachable (/api/me*); a password change signs out every other
// session of this account.
import { esc, pageHeading, stampSeconds } from "../shared/format.js";
import { changePassword, failureText, session, updateProfile } from "../shared/session.js";
import { toast } from "../shared/ui.js";
import { passwordProblems, strengthLevel } from "../public/auth.js";

export function profilePage() {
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
