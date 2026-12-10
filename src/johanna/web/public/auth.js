// Public authentication screens: first-run administrator setup, sign-in, the required password
// change after a temporary password, and "session expired". The backend decides everything:
// these forms only send what the user typed and show the backend's answer. There is no public
// registration (accounts are created by an administrator) and no credential exists in this file.
import { esc } from "../shared/format.js";
import { changePassword, completeSetup, failureText, session, signIn, signOut } from "../shared/session.js";
import { svgIcon } from "../shared/ui.js";

export const MIN_PASSWORD = 12;

// The same rules the backend enforces (backend/auth/passwords.check_policy); checked here only
// to answer sooner. The backend's verdict is final.
export function passwordProblems(password, username = "") {
  if (password.length < MIN_PASSWORD) return `Use at least ${MIN_PASSWORD} characters.`;
  if (password.length > 256) return "Use at most 256 characters.";
  if (password !== password.trim()) return "The password must not start or end with spaces.";
  if (username && password.toLowerCase().includes(String(username).toLowerCase())) return "The password must not contain the username.";
  if (new Set(password).size < 5) return "The password is too repetitive.";
  return "";
}

export function strengthLevel(password) {
  if (!password) return 0;
  let score = 0;
  if (password.length >= MIN_PASSWORD) score += 1;
  if (password.length >= 16) score += 1;
  if (/[a-z]/.test(password) && /[A-Z]/.test(password)) score += 0.5;
  if (/\d/.test(password)) score += 0.5;
  if (/[^A-Za-z0-9]/.test(password) || /\s/.test(password)) score += 0.5;
  if (new Set(password).size < 5) score = 1;
  return Math.max(1, Math.min(4, Math.round(score)));
}

const brand = `<a class="brand-lockup" href="#home" aria-label="Johanna home"><span class="brand-glyph">${svgIcon("markets")}</span><span class="brand-words"><strong>Johanna</strong><small>Trading intelligence</small></span></a>`;

function passwordField(name, label, autocomplete, { describedBy = "", autofocus = false, strength = false } = {}) {
  const id = `au-${name}`;
  return `<div class="au-field"><label for="${id}">${esc(label)}</label><div class="au-input-wrap"><input id="${id}" name="${name}" type="password" autocomplete="${autocomplete}" required${describedBy ? ` aria-describedby="${describedBy}"` : ""}${autofocus ? " autofocus" : ""}><button class="au-reveal" type="button" data-reveal="${id}" aria-label="Show ${esc(label.toLowerCase())}" aria-pressed="false">${svgIcon("eye")}</button></div>${strength ? '<div class="strength" data-strength-for="' + id + '" data-level="0" aria-hidden="true"><i></i><i></i><i></i><i></i></div>' : ""}</div>`;
}

function textField(name, label, { autocomplete = "off", value = "", autofocus = false, help = "", spellcheck = false } = {}) {
  const id = `au-${name}`;
  return `<div class="au-field"><label for="${id}">${esc(label)}</label><div class="au-input-wrap"><input id="${id}" name="${name}" autocomplete="${autocomplete}" value="${esc(value)}" required spellcheck="${spellcheck}"${help ? ` aria-describedby="${id}-help"` : ""}${autofocus ? " autofocus" : ""}></div>${help ? `<p class="au-meta" id="${id}-help">${esc(help)}</p>` : ""}</div>`;
}

function layout(card, { headline = "See the market with <em>more context.</em>", copy = "Market analysis, strategy evidence and risk-aware decisions in one desktop workspace." } = {}) {
  return `<div class="au">
    <aside class="au-brand">${brand}
      <div><h2>${headline}</h2><p>${esc(copy)}</p>
        <div class="au-points">
          <div>${svgIcon("guardrails")}<span>Execution is disabled: Johanna never places an order.</span></div>
          <div>${svgIcon("lock")}<span>Accounts are local to this computer; no cloud sign-in.</span></div>
          <div>${svgIcon("journal")}<span>Every decision and account change is recorded.</span></div>
        </div></div>
      <small class="au-meta">Research and decision support. Trading involves risk; no outcome is guaranteed.</small>
    </aside>
    <main class="au-form-side" id="main-content" tabindex="-1"><div class="au-card">${card}</div></main>
  </div>`;
}

export function signInScreen(notice = "") {
  return layout(`<div><h1>Sign in</h1><p class="au-sub">Use the account your administrator created for you.</p></div>
    ${notice ? `<div class="notice" role="status">${esc(notice)}</div>` : ""}
    <form id="signin-form" class="au-form" novalidate>
      ${textField("username", "Username", { autocomplete: "username", autofocus: true })}
      ${passwordField("password", "Password", "current-password")}
      <p class="au-message" id="auth-message" role="alert" aria-live="assertive"></p>
      <button class="button primary au-submit" type="submit">Sign in ${svgIcon("arrowRight")}</button>
    </form>
    <p class="au-meta">No account? Ask the administrator of this installation. There is no public registration. Forgotten passwords are reset by an administrator.</p>`);
}

export function setupScreen(code = "") {
  return layout(`<div><span class="eyebrow-pill">First run</span><h1>Create the administrator</h1><p class="au-sub">This installation has no accounts yet. The first account is the administrator, who then creates accounts for traders.</p></div>
    <form id="setup-form" class="au-form" novalidate>
      ${textField("setup_code", "Setup code", { value: code, autofocus: !code, help: "Shown once in the Johanna console (or passed by the desktop launcher) when the backend started. It expires when the administrator is created." })}
      ${textField("username", "Administrator username", { autocomplete: "username", autofocus: Boolean(code), help: "3–64 characters, no spaces: letters, digits and . _ @ + - (an optional @ at the start, as in @thato_nkosi)" })}
      ${textField("display_name", "Display name", { autocomplete: "name", spellcheck: true })}
      ${passwordField("password", "Password", "new-password", { describedBy: "au-password-rules", strength: true })}
      <p class="au-meta" id="au-password-rules">At least ${MIN_PASSWORD} characters, not containing the username. A passphrase of several words works well.</p>
      ${passwordField("confirm", "Confirm password", "new-password")}
      <p class="au-message" id="auth-message" role="alert" aria-live="assertive"></p>
      <button class="button primary au-submit" type="submit">Create administrator ${svgIcon("arrowRight")}</button>
    </form>`, { headline: "Set up <em>Johanna</em> on this computer.", copy: "Local accounts, server-side sessions and a protected audit log. No default password exists." });
}

export function changePasswordScreen() {
  const user = session.user;
  return layout(`<div><span class="au-state-icon">${svgIcon("key")}</span><h1>Choose your password</h1><p class="au-sub">${esc(user?.display_name || user?.username || "Your account")} was given a temporary password. Choose your own to continue.</p></div>
    <form id="force-password-form" class="au-form" novalidate>
      ${passwordField("current", "Temporary password", "current-password", { autofocus: true })}
      ${passwordField("next", "New password", "new-password", { describedBy: "au-next-rules", strength: true })}
      <p class="au-meta" id="au-next-rules">At least ${MIN_PASSWORD} characters, not containing your username.</p>
      ${passwordField("confirm", "Confirm new password", "new-password")}
      <p class="au-message" id="auth-message" role="alert" aria-live="assertive"></p>
      <button class="button primary au-submit" type="submit">Save password and continue</button>
    </form>
    <button class="text-link" type="button" data-auth-signout>Sign out instead</button>`);
}

export function expiredScreen() {
  return layout(`<div><span class="au-state-icon">${svgIcon("clock")}</span><h1>Your session has ended</h1><p class="au-sub">You were signed out after a period of inactivity, because the session reached its time limit, or because an administrator ended it. Nothing was changed.</p></div>
    <a class="button primary au-submit" href="#signin">Sign in again ${svgIcon("arrowRight")}</a>`);
}

export function unavailableScreen() {
  return layout(`<div><span class="au-state-icon bad">${svgIcon("alert")}</span><h1>Johanna is not responding</h1><p class="au-sub">The local backend did not answer. Start Johanna again from the desktop launcher, then retry.</p></div>
    <button class="button primary au-submit" type="button" data-auth-retry>Retry</button>`);
}

// In-workspace screen for a page the account's role may not open (the backend refuses its data
// anyway; this only explains why nothing is shown).
export function accessDeniedPage(homeHash) {
  return `<section class="denied-page"><span class="au-state-icon bad">${svgIcon("lock")}</span><h1>Access denied</h1><p>This page is part of the Admin workspace. Your account does not have administrator access.</p><a class="button primary" href="#${esc(homeHash)}">Back to your workspace</a></section>`;
}

// ---------------------------------------------------------------- behaviour
function message(form, text) {
  const target = form.querySelector("#auth-message");
  if (target) target.textContent = text;
}
function busy(form, on) {
  const button = form.querySelector('button[type="submit"]');
  if (button) {
    button.disabled = on;
    button.setAttribute("aria-busy", String(on));
  }
}
const signedIn = () => document.dispatchEvent(new CustomEvent("johanna:signed-in"));

document.addEventListener("submit", async (event) => {
  const form = event.target;
  if (!["signin-form", "setup-form", "force-password-form"].includes(form.id)) return;
  event.preventDefault();
  const data = new FormData(form);
  const get = (name) => String(data.get(name) ?? "");
  if (form.id === "signin-form") {
    if (!get("username").trim() || !get("password")) return message(form, "Enter your username and password.");
    busy(form, true);
    const result = await signIn(get("username").trim(), get("password"));
    busy(form, false);
    if (!result.ok) {
      form.querySelector('[name="password"]').value = "";
      return message(form, failureText(result, "Sign-in failed."));
    }
    return signedIn();
  }
  if (form.id === "setup-form") {
    const username = get("username").trim();
    const problem = !get("setup_code").trim() ? "Enter the setup code from the Johanna console."
      : username.length < 3 ? "Enter a username of at least 3 characters."
      : passwordProblems(get("password"), username) || (get("password") !== get("confirm") ? "The passwords do not match." : "");
    if (problem) return message(form, problem);
    busy(form, true);
    const result = await completeSetup({ setup_code: get("setup_code").trim(), username, display_name: get("display_name").trim() || null, password: get("password") });
    busy(form, false);
    if (!result.ok) return message(form, failureText(result, "Setup failed."));
    return signedIn();
  }
  const problem = passwordProblems(get("next"), session.user?.username) || (get("next") !== get("confirm") ? "The new passwords do not match." : "");
  if (problem) return message(form, problem);
  busy(form, true);
  const result = await changePassword(get("current"), get("next"));
  busy(form, false);
  if (!result.ok) return message(form, failureText(result, "The password could not be changed."));
  return signedIn();
});

document.addEventListener("click", async (event) => {
  const reveal = event.target.closest("[data-reveal]");
  if (reveal) {
    const input = document.getElementById(reveal.dataset.reveal);
    if (!input) return;
    const show = input.type === "password";
    input.type = show ? "text" : "password";
    reveal.setAttribute("aria-pressed", String(show));
    reveal.setAttribute("aria-label", reveal.getAttribute("aria-label").replace(show ? "Show" : "Hide", show ? "Hide" : "Show"));
    reveal.innerHTML = svgIcon(show ? "eyeOff" : "eye");
    return;
  }
  if (event.target.closest("[data-auth-signout]")) {
    await signOut();
    window.location.hash = "signin";
  }
});

document.addEventListener("input", (event) => {
  const meter = event.target.id && document.querySelector(`[data-strength-for="${event.target.id}"]`);
  if (meter) meter.dataset.level = String(strengthLevel(event.target.value));
});
