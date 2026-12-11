// Edge, News, Notebook, Sanctuary and Academy: personal workspace features available to every
// signed-in account in every operating mode. Records are the user's own; the backend validates.
import { esc } from "../shared/format.js";
import { isAdmin } from "../shared/session.js";
import { closeDialog, confirmDialog, openDialog, toast } from "../shared/ui.js";
import { chip, failure, list, num, panel, refreshWorkspacePage, registerWorkspacePage, when, wsGet, wsPost } from "../shared/workspace.js";

// ================================================================== Edge
function groupTable(title, groups) {
  const rows = Object.entries(groups || {});
  if (!rows.length) return "";
  return `<div class="table-wrap"><table class="data-table"><caption class="sr-only">${esc(title)}</caption><thead><tr><th>${esc(title)}</th><th class="num">Trades</th><th class="num">Win rate</th><th class="num">Avg R</th><th class="num">Total R</th><th>Net</th><th>Sample</th></tr></thead><tbody>${rows.map(([name, g]) => `<tr><td>${esc(name)}</td><td class="num">${g.trades}</td><td class="num">${g.win_rate == null ? "—" : `${Math.round(g.win_rate * 100)}%`}</td><td class="num">${num(g.average_r)}</td><td class="num">${num(g.total_r)}</td><td>${g.money ? `${num(g.money.net)} ${esc(g.money.currency)}` : g.currencies.length > 1 ? "Mixed currencies" : "—"}</td><td>${g.insufficient ? chip("Small sample", "warn") : chip("OK", "good")}</td></tr>`).join("")}</tbody></table></div>`;
}

registerWorkspacePage("edge", {
  title: "Results by Setup",
  subtitle: "Where your recorded results come from, in R and by context",
  load: async () => (await wsGet("/edge")).payload,
  render(edge) {
    const o = edge?.overall;
    if (!o) return panel("No evidence yet", "", `<p class="muted">Edge is built from closed trades with a calculated result. Record trades in the Journal; each trade's initial stop gives its R-multiple.</p>`);
    const b = edge.breakdowns || {};
    return `<p class="panel-note">${esc(edge.label)} Breakdowns below ${edge.min_sample} trades are early indications, not conclusions.</p>
      <div class="kpi-grid"><div class="kpi"><small>Closed trades</small><strong>${o.trades}</strong><span>${edge.open_or_partial} open</span></div>
      <div class="kpi"><small>Win rate</small><strong>${Math.round(o.win_rate * 100)}%</strong><span>${o.wins} wins · ${o.losses} losses</span></div>
      <div class="kpi"><small>Expectancy</small><strong>${o.expectancy_r == null ? "—" : `${num(o.expectancy_r)}R`}</strong><span>${o.r_trades} trades with an initial stop</span></div>
      <div class="kpi"><small>Net result</small><strong>${o.money ? `${num(o.money.net)} ${esc(o.money.currency)}` : "—"}</strong><span>${o.money ? "Account currency" : "Not summed across currencies"}</span></div></div>
      ${panel("By session", "UTC", groupTable("Session", b.session))}
      ${panel("By strategy", "", groupTable("Strategy", b.strategy))}
      ${panel("By instrument", "", groupTable("Instrument", b.symbol))}
      ${panel("By weekday", "", groupTable("Weekday", b.weekday))}
      ${panel("By direction", "", groupTable("Direction", b.direction))}`;
  },
});

// ================================================================== News
function eventRows(events) {
  if (!events?.length) return '<p class="muted small">None.</p>';
  return `<div class="table-wrap"><table class="data-table"><thead><tr><th>Time</th><th>Currency</th><th>Event</th><th>Impact</th><th>Previous</th><th>Forecast</th><th>Actual</th><th>Affects</th></tr></thead><tbody>${events.map((e) => `<tr><td>${when(e.scheduled_at_utc)}</td><td>${esc(e.currency)}</td><td>${esc(e.event_name)}</td><td>${chip(e.impact || "—", e.impact === "high" ? "bad" : e.impact === "medium" ? "warn" : "")}</td><td>${esc(e.previous ?? "—")}</td><td>${esc(e.forecast ?? "—")}</td><td>${esc(e.actual ?? "—")}</td><td>${esc((e.affects || []).join(", ") || "—")}</td></tr>`).join("")}</tbody></table></div>`;
}

// Headlines: owner-authorised public feeds only. Filters run in the browser over what the
// backend returned; nothing is fetched from the browser and nothing is invented.
const newsFilter = { q: "", currency: "", category: "", mine: true };
function headlineRows(h, currencies) {
  const items = (h.items || []).filter((i) =>
    (!newsFilter.mine || i.relevant)
    && (!newsFilter.currency || i.currencies.includes(newsFilter.currency))
    && (!newsFilter.category || i.category === newsFilter.category || i.topics.includes(newsFilter.category))
    && (!newsFilter.q || i.title.toLowerCase().includes(newsFilter.q.toLowerCase())));
  if (!items.length) return `<p class="muted small">No headline matches these filters.</p>`;
  return `<ul class="headline-list">${items.map((i) => `<li class="headline"><div class="headline-title">${i.url ? `<a href="${esc(i.url)}" target="_blank" rel="noopener noreferrer">${esc(i.title)}</a>` : esc(i.title)}</div>
    <div class="small muted">${esc(i.publisher)} · ${when(i.published_at_utc)} · ${esc(i.category)}${i.topics.length ? ` · ${esc(i.topics.join(", "))}` : ""}</div>
    <div>${i.currencies.map((c) => chip(c, currencies.includes(c) ? "good" : "")).join(" ")}</div></li>`).join("")}</ul>`;
}
function headlinesPanel(n) {
  const h = n.headlines || {};
  const sources = (h.sources || []).map((s) => `${esc(s.publisher)}: ${esc(s.state === "OK" ? `updated ${new Date(s.last_success_at).toLocaleTimeString()}` : s.state === "FAILED" ? `failed (${s.error})${s.last_success_at ? `, last success ${new Date(s.last_success_at).toLocaleString()}` : ""}` : "not checked yet")}`).join(" · ");
  if (h.status !== "AVAILABLE") return panel("Headlines", esc(h.status || "UNAVAILABLE"), `<p class="muted">${esc(h.reason)}</p>${sources ? `<p class="small muted">Sources: ${sources}</p>` : ""}`);
  const all = h.items || [];
  const curr = [...new Set(all.flatMap((i) => i.currencies))].sort();
  const cats = [...new Set(all.flatMap((i) => [i.category, ...i.topics]))].sort();
  const opt = (v, label, sel) => `<option value="${esc(v)}" ${sel === v ? "selected" : ""}>${esc(label)}</option>`;
  return panel("Headlines", `${all.length} ITEMS`, `<form class="news-filters" id="news-filters" role="search" aria-label="Filter headlines">
      <label>Search <input class="text-input" type="search" name="q" value="${esc(newsFilter.q)}" placeholder="Words in the headline"></label>
      <label>Currency <select class="text-input" name="currency">${opt("", "All", newsFilter.currency)}${curr.map((c) => opt(c, c, newsFilter.currency)).join("")}</select></label>
      <label>Topic <select class="text-input" name="category">${opt("", "All", newsFilter.category)}${cats.map((c) => opt(c, c, newsFilter.category)).join("")}</select></label>
      <label class="check"><input type="checkbox" name="mine" ${newsFilter.mine ? "checked" : ""}> Only my instruments' currencies</label></form>
    <div id="headline-results">${headlineRows(h, n.currencies || [])}</div>
    <p class="small muted">Sources: ${sources}. Headlines link to the publisher; Johanna does not rewrite them. News is context only: it never changes the Risk Engine's decisions.</p>`);
}
let newsCache = null;
document.addEventListener("input", (event) => {
  const form = event.target.closest("#news-filters");
  if (!form || !newsCache) return;
  newsFilter.q = form.q.value; newsFilter.currency = form.currency.value; newsFilter.category = form.category.value; newsFilter.mine = form.mine.checked;
  const out = document.querySelector("#headline-results");
  if (out) out.innerHTML = headlineRows(newsCache.headlines || {}, newsCache.currencies || []);
});

// Sources (2026-12-10): how the calendar and the headlines are kept up to date, in plain words.
// "No data" is never shown as "no events": without a calendar, event risk is UNKNOWN.
const CAL_WORD = { fresh: "Up to date", stale: "Out of date", no_snapshot: "Not downloaded yet", missing: "Not downloaded yet", error: "Could not be read" };
const REFRESH_WORD = {
  running: "Refreshing automatically", degraded: "Automatic refresh is failing", error: "Automatic refresh stopped with an error",
  exited: "Automatic refresh stopped", stopped: "Automatic refresh stopped", idle: "Automatic refresh waiting to start",
  disabled: "Turned off in this installation", not_configured: "No calendar source configured",
};
const RESTARTABLE = new Set(["degraded", "error", "exited", "stopped", "idle"]);
function sourcesPanel(n) {
  const cal = n.calendar || {};
  const h = n.headlines || {};
  const calTone = cal.freshness === "fresh" ? "good" : cal.freshness === "stale" ? "warn" : "bad";
  const headTone = h.status === "AVAILABLE" ? "good" : h.status === "EMPTY" ? "warn" : "bad";
  const restart = isAdmin() && RESTARTABLE.has(cal.refresh_state)
    ? '<button class="ghost-button small" type="button" data-calendar-retry>Restart automatic refresh</button>' : "";
  return panel("Sources", "WHERE THIS PAGE COMES FROM", `<dl class="news-sources" id="news-sources">
      <dt>Economic calendar</dt><dd data-source="calendar">${chip(CAL_WORD[cal.freshness] || "Unavailable", calTone)}
        <span class="small">${esc(REFRESH_WORD[cal.refresh_state] || "Refresh state unknown")}${cal.refresh_failed && cal.refresh_state === "running" ? " (the last attempt failed)" : ""}.</span>
        <span class="small muted">${cal.retrieved_at_utc ? `Saved ${when(cal.retrieved_at_utc)}${cal.source ? ` from ${esc(cal.source)}` : ""}.` : "Nothing saved yet."}${cal.last_attempt_utc ? ` Last attempt ${when(cal.last_attempt_utc)}.` : ""}${cal.max_age_hours ? ` Counts as up to date for ${esc(cal.max_age_hours)} h.` : ""}</span> ${restart}</dd>
      <dt>Headlines</dt><dd data-source="headlines">${chip(({ AVAILABLE: "Available", EMPTY: "No headlines", FAILED: "Failed" })[h.status] || "Not available", headTone)}
        <span class="small muted">${h.status === "AVAILABLE" ? `${(h.items || []).length} from ${(h.sources || []).length} official source(s)${h.cache_minutes ? `, reused for ${esc(h.cache_minutes)} min` : ""}.` : esc(h.reason || "")}</span></dd>
    </dl>`, "news-sources-panel");
}

registerWorkspacePage("news", {
  title: "News & Events",
  subtitle: "Economic events and event risk for your instruments",
  headingExtra: () => '<button class="ghost-button" type="button" data-news-reload>Check again</button>',
  load: async () => {
    const result = await wsGet("/news");
    if (!result.ok) throw new Error(failure(result, "News and events could not be read."));
    return (newsCache = result.payload);
  },
  render(n) {
    const risk = n.event_risk || {};
    const tone = risk.level === "ELEVATED" ? "warn" : risk.level === "UNKNOWN" ? "bad" : "good";
    const hasData = ["fresh", "stale"].includes(n.calendar?.freshness);
    const events = hasData
      ? `${panel("Upcoming for your instruments", `${n.upcoming?.length ?? 0} EVENTS`, eventRows(n.upcoming))}
      ${panel("Recently released", "", eventRows(n.recent))}
      ${panel("Other currencies", "", eventRows(n.upcoming_other))}`
      : panel("Events", "NO CALENDAR DATA", '<p class="muted" id="news-no-calendar">Johanna has no calendar data, so it cannot list events. This does not mean the week is quiet: check another source before trading around releases.</p>');
    return `<div class="notice ${tone === "good" ? "" : "danger"}" role="status"><strong>Event risk: ${esc(risk.level)}</strong><p>${esc(risk.detail)}</p></div>
      <p class="small muted">Instruments: ${esc((n.instruments || []).join(", ") || "none configured")} · Currencies: ${esc((n.currencies || []).join(", ") || "—")}</p>
      ${sourcesPanel(n)}
      ${events}
      ${headlinesPanel(n)}
      <p class="small muted">Times are shown in your time zone (${esc(Intl.DateTimeFormat().resolvedOptions().timeZone)}). News and events are context only: they never change the Risk Engine's decisions.</p>`;
  },
});

document.addEventListener("click", async (event) => {
  if (event.target.closest("[data-news-reload]")) { refreshWorkspacePage("news"); return; }
  if (!event.target.closest("[data-calendar-retry]")) return;
  const result = await wsPost("/news/calendar/refresh", {});
  toast(result.ok ? result.payload?.message || "Done." : failure(result, "Refresh could not be restarted."), { tone: result.ok ? "info" : "warn" });
  refreshWorkspacePage("news");
});

// ================================================================== Notebook
const KINDS = { NOTE: "Note", TRADE_PLAN: "Trade plan", REVIEW: "Review" };
function noteCard(n) {
  const p = n.plan || {};
  const links = Object.entries(n.links || {}).map(([k, v]) => `${k.replace("_id", "")}: ${v}`);
  return `<article class="note-card" data-note="${esc(n.id)}">
    <div class="opportunity-head"><strong>${esc(n.title)}</strong>${chip(KINDS[n.kind])}${chip(n.status)}${n.symbol ? chip(`${n.symbol} ${n.direction || ""} ${n.timeframe || ""}`) : ""}<span class="small muted">${when(n.updated_at)}</span></div>
    ${n.body ? `<p class="note-body">${esc(n.body)}</p>` : ""}
    ${n.kind === "TRADE_PLAN" ? `<div class="opportunity-facts"><span>Entry <strong>${num(p.entry, 5)}</strong></span><span>Stop <strong>${num(p.stop_loss, 5)}</strong></span><span>Target <strong>${num(p.take_profit, 5)}</strong></span><span>Risk <strong>${p.risk_pct == null ? "—" : `${p.risk_pct}%`}</strong></span><span>Reward:risk <strong>${n.metrics?.valid ? num(n.metrics.reward_risk) : "—"}</strong></span></div>${p.condition ? `<p class="small">Condition: ${esc(p.condition)}</p>` : ""}${p.invalidation ? `<p class="small">Skip if: ${esc(p.invalidation)}</p>` : ""}` : ""}
    ${links.length ? `<p class="small muted">Linked ${esc(links.join(" · "))}</p>` : ""}
    ${n.tags?.length ? `<p>${n.tags.map((t) => chip(`#${t}`)).join(" ")}</p>` : ""}
    <div class="row-actions"><button class="ghost-button small" type="button" data-note-pin="${esc(n.id)}" data-pinned="${notebookState.pins.includes(n.id)}" aria-pressed="${notebookState.pins.includes(n.id)}">${notebookState.pins.includes(n.id) ? "Unpin" : "Pin"}</button><button class="ghost-button small" type="button" data-note-edit="${esc(n.id)}">Edit</button>${n.status !== "DONE" ? `<button class="ghost-button small" type="button" data-note-done="${esc(n.id)}" data-version="${n.version}">Mark done</button>` : ""}<button class="ghost-button small" type="button" data-note-delete="${esc(n.id)}">Delete</button></div>
  </article>`;
}

// Search, pins and templates (EdgeFlo gap programme, 2026-12-10): the backend filters and keeps
// the pins; templates are fixed starting texts the trader edits before saving.
const notebookState = { notes: [], pins: [], matches: null, q: "", templates: [] };
registerWorkspacePage("notebook", {
  title: "Notebook",
  subtitle: "Notes, trade plans and reviews linked to opportunities and trades",
  headingExtra: () => '<button class="button primary" type="button" data-note-new>New entry</button>',
  async load() {
    const [notes, search, templates] = await Promise.all([
      wsGet("/notebook"), wsGet(`/notebook/search?q=${encodeURIComponent(notebookState.q)}`),
      notebookState.templates.length ? Promise.resolve(null) : wsGet("/notebook/templates"),
    ]);
    notebookState.notes = notes.payload?.notes || [];
    notebookState.pins = search.payload?.pins || [];
    notebookState.matches = notebookState.q && search.ok ? new Set((search.payload?.notes || []).map((n) => n.id)) : null;
    if (templates?.ok) notebookState.templates = templates.payload?.templates || [];
    return notebookState;
  },
  render(s) {
    const tools = `<form class="nb-tools" id="notebook-search" role="search"><input class="text-input" type="search" name="q" maxlength="100" value="${esc(s.q)}" placeholder="Search titles, notes, tags or a symbol" aria-label="Search the notebook"><button class="ghost-button" type="submit">Search</button>${s.q ? '<button class="text-link" type="button" data-note-clear>Clear</button>' : ""}<select class="select" data-note-template aria-label="Start from a template"><option value="">Start from a template…</option>${s.templates.map((t) => `<option value="${esc(t.id)}">${esc(t.title)}</option>`).join("")}</select></form>`;
    const shown = s.matches ? s.notes.filter((n) => s.matches.has(n.id)) : s.notes;
    if (!s.notes.length) return tools + panel("Notebook", "", '<p class="muted">Write a plan before you trade and a review afterwards. Plans can be linked to an opportunity, an agent plan or a Journal trade.</p>');
    if (!shown.length) return tools + panel("Search", "", `<p class="muted">Nothing matches “${esc(s.q)}”.</p>`);
    const pinned = shown.filter((n) => s.pins.includes(n.id));
    const rest = shown.filter((n) => !s.pins.includes(n.id));
    const groups = Object.keys(KINDS).map((kind) => [kind, rest.filter((n) => n.kind === kind)]).filter(([, items]) => items.length);
    return tools
      + (pinned.length ? panel("Pinned", `${pinned.length}`, `<div class="opportunity-list">${pinned.map(noteCard).join("")}</div>`, "nb-pinned") : "")
      + groups.map(([kind, items]) => panel(`${KINDS[kind]}s`, `${items.length}`, `<div class="opportunity-list">${items.map(noteCard).join("")}</div>`)).join("");
  },
  after(root) {
    root.querySelector("#notebook-search")?.addEventListener("submit", (event) => {
      event.preventDefault();
      notebookState.q = String(new FormData(event.target).get("q") || "").trim();
      refreshWorkspacePage("notebook");
    });
    root.querySelector("[data-note-clear]")?.addEventListener("click", () => { notebookState.q = ""; refreshWorkspacePage("notebook"); });
    root.querySelector("[data-note-template]")?.addEventListener("change", (event) => {
      const t = notebookState.templates.find((x) => x.id === event.target.value);
      event.target.value = "";
      if (t) openNoteEditor({ kind: t.kind, title: t.title, body: t.body });
    });
    root.addEventListener("click", async (event) => {
      const pin = event.target.closest("[data-note-pin]");
      if (!pin) return;
      const res = await wsPost(`/notebook/${pin.dataset.notePin}/pin`, { pinned: pin.dataset.pinned !== "true" });
      if (!res.ok) toast(failure(res), { tone: "warn" });
      refreshWorkspacePage("notebook");
    });
  },
});

function noteForm(n = {}) {
  const p = n.plan || {};
  const v = (x) => esc(x ?? "");
  return `<form id="note-form" class="form-grid" novalidate>
    <label class="field">Type<select class="select" name="kind">${Object.entries(KINDS).map(([k, l]) => `<option value="${k}" ${(n.kind || "NOTE") === k ? "selected" : ""}>${l}</option>`).join("")}</select></label>
    <label class="field">Title<input class="text-input" name="title" required maxlength="160" value="${v(n.title)}"></label>
    <label class="field">Symbol<input class="text-input" name="symbol" maxlength="20" value="${v(n.symbol)}" placeholder="EURUSDc"></label>
    <label class="field">Direction<select class="select" name="direction"><option value="">—</option>${["BUY", "SELL"].map((d) => `<option ${n.direction === d ? "selected" : ""}>${d}</option>`).join("")}</select></label>
    <label class="field">Timeframe<select class="select" name="timeframe"><option value="">—</option>${["M5", "M15", "M30", "H1", "H4", "D1"].map((t) => `<option ${n.timeframe === t ? "selected" : ""}>${t}</option>`).join("")}</select></label>
    <label class="field">Entry<input class="text-input" name="entry" inputmode="decimal" value="${v(p.entry)}"></label>
    <label class="field">Stop-loss<input class="text-input" name="stop_loss" inputmode="decimal" value="${v(p.stop_loss)}"></label>
    <label class="field">Take-profit<input class="text-input" name="take_profit" inputmode="decimal" value="${v(p.take_profit)}"></label>
    <label class="field">Risk %<input class="text-input" name="risk_pct" inputmode="decimal" value="${v(p.risk_pct)}"></label>
    <label class="field wide">Entry condition<input class="text-input" name="condition" maxlength="500" value="${v(p.condition)}"></label>
    <label class="field wide">Skip the trade if<input class="text-input" name="invalidation" maxlength="500" value="${v(p.invalidation)}"></label>
    <label class="field wide">Notes<textarea class="text-input" name="body" rows="5" maxlength="20000">${v(n.body)}</textarea></label>
    <label class="field">Opportunity id<input class="text-input" name="opportunity_id" value="${v(n.links?.opportunity_id)}"></label>
    <label class="field">Journal trade id<input class="text-input" name="trade_id" value="${v(n.links?.trade_id)}"></label>
    <label class="field wide">Tags (comma separated)<input class="text-input" name="tags" value="${v((n.tags || []).join(", "))}"></label>
    <p class="form-error wide" id="note-error" role="alert"></p></form>`;
}

function readNote(form) {
  const f = new FormData(form);
  const get = (k) => String(f.get(k) ?? "").trim();
  const number = (k) => (get(k) === "" ? null : Number(get(k)));
  const body = {
    kind: get("kind"), title: get("title"), body: get("body"), symbol: get("symbol") || null,
    direction: get("direction") || null, timeframe: get("timeframe") || null,
    links: { opportunity_id: get("opportunity_id") || null, trade_id: get("trade_id") || null },
    tags: get("tags") ? get("tags").split(",").map((t) => t.trim()).filter(Boolean) : [],
  };
  if (["entry", "stop_loss", "take_profit", "risk_pct", "condition", "invalidation"].some((k) => get(k))) {
    body.plan = { entry: number("entry"), stop_loss: number("stop_loss"), take_profit: number("take_profit"), risk_pct: number("risk_pct"), condition: get("condition") || null, invalidation: get("invalidation") || null };
  }
  return body;
}

export function openNoteEditor(note = {}) {
  openDialog({
    title: note.id ? "Edit entry" : "New notebook entry", wide: true, body: noteForm(note),
    actions: [["cancel", "Cancel", "ghost-button"], ["save", "Save", "button primary"]],
    onAction: async (action, dialog) => {
      if (action === "cancel") return closeDialog();
      const body = readNote(dialog.querySelector("#note-form"));
      const result = note.id
        ? await wsPost(`/notebook/${note.id}`, { ...body, expected_version: note.version })
        : await wsPost("/notebook", body);
      if (!result.ok) { dialog.querySelector("#note-error").textContent = failure(result); return; }
      closeDialog();
      toast("Saved to Notebook.");
      refreshWorkspacePage("notebook");
    },
  });
}

// ================================================================== Sanctuary
// Focus timer (EdgeFlo gap programme, 2026-12-10): a session is recorded by the backend when
// it starts and when it is finished; the countdown runs in the page only.
const focus = { session: null, endsAt: 0, timer: null, history: null };
const FOCUS_KINDS = [["focus", "Focus"], ["breathing", "Breathing"], ["review", "Review"]];
function focusPanel() {
  const h = focus.history;
  const running = focus.session && Date.now() < focus.endsAt;
  const left = Math.max(0, Math.round((focus.endsAt - Date.now()) / 1000));
  const clock = `${String(Math.floor(left / 60)).padStart(2, "0")}:${String(left % 60).padStart(2, "0")}`;
  const recent = (h?.sessions ?? []).slice(0, 5).map((r) => `<li><strong>${esc(r.kind)}</strong> ${Math.round((r.completed_seconds ?? 0) / 60)} of ${Math.round(r.planned_seconds / 60)} min <span class="small muted">${when(r.started_at)}</span></li>`).join("");
  return panel("Focus timer", h ? `${h.minutes_last_7_days} min in 7 days` : "", `<div class="focus-timer" id="focus-timer">
    ${focus.session ? `<div class="focus-clock" aria-live="off">${running ? clock : "00:00"}</div><p class="small muted">${running ? `${esc(focus.session.kind)} session in progress` : "Time is up."}</p><div class="row-actions"><button class="button primary" type="button" data-focus-done>Finish session</button></div>`
      : `<form id="focus-form" class="nb-tools"><select class="select" name="kind" aria-label="Session type">${FOCUS_KINDS.map(([id, text]) => `<option value="${id}">${text}</option>`).join("")}</select><select class="select" name="minutes" aria-label="Minutes">${[3, 5, 10, 15, 25, 45].map((m) => `<option value="${m}" ${m === 10 ? "selected" : ""}>${m} min</option>`).join("")}</select><button class="button" type="submit">Start</button></form>`}
    ${recent ? `<ul class="ws-list">${recent}</ul>` : ""}</div>`);
}
function tickFocus() {
  clearInterval(focus.timer);
  focus.timer = setInterval(() => {
    const host = document.querySelector("#focus-timer");
    if (!host) { clearInterval(focus.timer); return; }
    host.closest(".panel").outerHTML = focusPanel();
    if (Date.now() >= focus.endsAt) clearInterval(focus.timer);
  }, 1000);
}
document.addEventListener("submit", async (event) => {
  if (event.target.id !== "focus-form") return;
  event.preventDefault();
  const f = new FormData(event.target);
  const res = await wsPost("/sanctuary/sessions", { kind: f.get("kind"), minutes: Number(f.get("minutes")) });
  if (!res.ok) { toast(failure(res), { tone: "warn" }); return; }
  focus.session = res.payload.session;
  focus.endsAt = Date.now() + focus.session.planned_seconds * 1000;
  document.querySelector("#focus-timer")?.closest(".panel")?.replaceWith(Object.assign(document.createElement("div"), { innerHTML: focusPanel() }).firstElementChild);
  tickFocus();
});
document.addEventListener("click", async (event) => {
  if (!event.target.closest("[data-focus-done]") || !focus.session) return;
  const res = await wsPost(`/sanctuary/sessions/${focus.session.id}/complete`, {});
  clearInterval(focus.timer);
  focus.session = null;
  if (res.ok) focus.history = res.payload;
  else toast(failure(res), { tone: "warn" });
  refreshWorkspacePage("sanctuary");
});

registerWorkspacePage("sanctuary", {
  title: "Sanctuary",
  subtitle: "Routine, daily check-in and reflection",
  load: async () => {
    const [day, sessions] = await Promise.all([wsGet("/sanctuary"), wsGet("/sanctuary/sessions")]);
    focus.history = sessions.ok ? sessions.payload : null;
    return day.payload;
  },
  after: () => { if (focus.session) tickFocus(); },
  render(s) {
    const today = s.today || {};
    const checks = s.routine.map((item) => `<label class="check-row"><input type="checkbox" name="check" value="${esc(item.id)}" ${today.checklist?.[item.id] ? "checked" : ""}><span>${esc(item.label)}</span></label>`).join("");
    const moods = [1, 2, 3, 4, 5].map((m) => `<label class="mood"><input type="radio" name="mood" value="${m}" ${today.mood === m ? "checked" : ""}><span>${m}</span></label>`).join("");
    const st = s.stats;
    return `<div class="kpi-grid"><div class="kpi"><small>Routine streak</small><strong>${st.streak_days} days</strong><span>Complete routines in a row</span></div>
      <div class="kpi"><small>Check-ins (30 days)</small><strong>${st.check_ins_30d}</strong><span>${st.complete_days_30d} complete</span></div>
      <div class="kpi"><small>Average mood</small><strong>${st.average_mood_30d ?? "—"}</strong><span>1 (poor) to 5 (great)</span></div></div>
      ${panel(`Today · ${s.today_date}`, "CHECK-IN", `<form id="sanctuary-form" class="sanctuary-form">
        <fieldset><legend>Pre-session routine</legend>${checks}</fieldset>
        <fieldset><legend>How do you feel?</legend><div class="mood-row">${moods}</div></fieldset>
        <label class="field">Today's focus<input class="text-input" name="focus" maxlength="300" value="${esc(today.focus ?? "")}"></label>
        <label class="field">Reflection<textarea class="text-input" name="reflection" rows="4" maxlength="4000">${esc(today.reflection ?? "")}</textarea></label>
        <div class="row-actions"><button class="button primary" type="submit">Save check-in</button><button class="ghost-button" type="button" data-routine-edit>Edit routine</button></div></form>`)}
      ${focusPanel()}
      ${panel("Recent days", "", s.entries.length ? `<ul class="timeline">${s.entries.map((e) => `<li><span class="dot"></span><div><strong>${esc(e.day)}</strong> ${e.mood ? chip(`mood ${e.mood}`) : ""} <span class="small muted">${Object.values(e.checklist || {}).filter(Boolean).length}/${s.routine.length} routine</span>${e.focus ? `<p class="small">Focus: ${esc(e.focus)}</p>` : ""}${e.reflection ? `<p class="small muted">${esc(e.reflection)}</p>` : ""}</div></li>`).join("")}</ul>` : '<p class="muted">No check-ins yet.</p>')}`;
  },
});

// ================================================================== Academy
const academyState = { lesson: null, result: null };
registerWorkspacePage("academy", {
  title: "Academy",
  subtitle: "A structured course: foundations, risk, analysis, news, discipline and Johanna",
  async load() {
    const catalogue = (await wsGet("/academy")).payload;
    let lesson = null;
    if (academyState.lesson) lesson = (await wsGet(`/academy/lessons/${academyState.lesson}`)).payload;
    return { catalogue, lesson };
  },
  render({ catalogue, lesson }) {
    const outline = catalogue.modules.map((m, i) => `<section class="module${m.unlocked ? "" : " locked"}"><h3>${i + 1}. ${esc(m.title)} <span class="small muted">${m.completed}/${m.lessons.length}</span></h3><p class="small muted">${esc(m.summary)}</p><ul class="lesson-list">${m.lessons.map((l) => `<li><button class="lesson-link" type="button" data-lesson="${esc(l.id)}" ${m.unlocked ? "" : "disabled"} ${lesson?.id === l.id ? 'aria-current="true"' : ""}>${l.status === "COMPLETED" ? "✓" : l.status === "STARTED" ? "◐" : "○"} ${esc(l.title)} <span class="small muted">${l.minutes} min${l.score != null ? ` · ${l.score}%` : ""}</span></button></li>`).join("")}</ul>${m.unlocked ? "" : '<p class="small muted">Complete the previous module to unlock.</p>'}</section>`).join("");
    const progress = catalogue.progress;
    const body = lesson ? lessonMarkup(lesson) : `<div class="empty-state"><h3>Start learning</h3><p>${progress.completed} of ${progress.total} lessons completed. Pass mark ${catalogue.pass_mark}%.</p>${catalogue.next_lesson ? `<button class="button primary" type="button" data-lesson="${esc(catalogue.next_lesson)}">Continue with the next lesson</button>` : "<p>Course complete.</p>"}</div>`;
    return `<div class="academy-progress" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${progress.percent}" aria-label="Course progress"><span class="bar" data-width="${progress.percent}"></span><span class="small">${progress.percent}% complete</span></div>
      <div class="academy-layout"><nav class="panel academy-outline" aria-label="Course outline">${outline}</nav><article class="panel academy-lesson" id="academy-lesson">${body}</article></div>`;
  },
  after(root) {
    const bar = root.querySelector(".academy-progress .bar");
    if (bar) bar.style.width = `${bar.dataset.width}%`;
  },
});

function lessonMarkup(l) {
  const result = academyState.result?.lesson_id === l.id ? academyState.result : null;
  const quiz = l.quiz.map((q, qi) => `<fieldset class="quiz-q"><legend>${qi + 1}. ${esc(q.prompt)}</legend>${q.choices.map((c, ci) => {
    const graded = result?.results?.[qi];
    const mark = graded ? (ci === graded.answer ? " correct" : "") : "";
    return `<label class="quiz-choice${mark}"><input type="radio" name="q${qi}" value="${ci}" required><span>${esc(c)}</span></label>`;
  }).join("")}${result ? `<p class="small ${result.results[qi].correct ? "good-text" : "bad-text"}">${result.results[qi].correct ? "Correct." : "Not quite."} ${esc(result.results[qi].explanation)}</p>` : ""}</fieldset>`).join("");
  return `<p class="eyebrow">${esc(l.module.title)} · ${l.minutes} min</p><h2>${esc(l.title)}</h2>
    ${l.sections.map((s) => `<h3>${esc(s.heading)}</h3><p>${esc(s.body)}</p>`).join("")}
    <div class="notice"><strong>Key points</strong>${list(l.key_points)}</div>
    ${l.practice ? `<p class="small"><strong>Practice in Johanna:</strong> ${esc(l.practice)}</p>` : ""}
    <h3>Check your understanding</h3>
    ${l.unlocked ? `<form id="quiz-form" data-lesson-id="${esc(l.id)}">${quiz}${result ? `<div class="notice ${result.passed ? "" : "danger"}"><strong>${result.score}% · ${result.passed ? "Lesson completed" : "Not passed yet"}</strong></div>` : ""}<button class="button primary" type="submit">${result ? "Try again" : "Submit answers"}</button></form>` : '<p class="muted">This lesson unlocks when the previous module is completed.</p>'}`;
}

// ================================================================== events
document.addEventListener("click", async (event) => {
  if (event.target.closest("[data-note-new]")) return openNoteEditor({});
  const plan = event.target.closest("[data-plan-note]");
  if (plan) {
    return openNoteEditor({ kind: "TRADE_PLAN", title: `${plan.dataset.symbol} plan`, symbol: plan.dataset.symbol, direction: plan.dataset.direction === "bullish" ? "BUY" : plan.dataset.direction === "bearish" ? "SELL" : "", links: { opportunity_id: plan.dataset.planNote } });
  }
  const edit = event.target.closest("[data-note-edit]");
  if (edit) return openNoteEditor(notebookState.notes.find((n) => n.id === edit.dataset.noteEdit));
  const done = event.target.closest("[data-note-done]");
  if (done) {
    const result = await wsPost(`/notebook/${done.dataset.noteDone}`, { status: "DONE", expected_version: Number(done.dataset.version) });
    if (!result.ok) toast(failure(result), { tone: "bad" });
    return refreshWorkspacePage("notebook");
  }
  const del = event.target.closest("[data-note-delete]");
  if (del) {
    if (!(await confirmDialog({ title: "Delete entry?", message: "The notebook entry is removed permanently.", confirm: "Delete", tone: "danger" }))) return;
    const result = await wsPost(`/notebook/${del.dataset.noteDelete}/delete`, {});
    if (!result.ok) toast(failure(result), { tone: "bad" });
    return refreshWorkspacePage("notebook");
  }
  const lesson = event.target.closest("[data-lesson]");
  if (lesson) {
    academyState.lesson = lesson.dataset.lesson;
    academyState.result = null;
    await refreshWorkspacePage("academy");
    document.querySelector("#academy-lesson")?.scrollIntoView({ block: "start" });
    return;
  }
  if (event.target.closest("[data-routine-edit]")) {
    const current = [...document.querySelectorAll('#sanctuary-form input[name="check"]')].map((i) => i.nextElementSibling.textContent);
    openDialog({
      title: "Edit routine", body: `<p class="dialog-copy">One checklist item per line (up to 12).</p><textarea class="text-input" id="routine-text" rows="8">${esc(current.join("\n"))}</textarea><p class="form-error" id="routine-error" role="alert"></p>`,
      actions: [["cancel", "Cancel", "ghost-button"], ["save", "Save routine", "button primary"]],
      onAction: async (action, dialog) => {
        if (action === "cancel") return closeDialog();
        const items = dialog.querySelector("#routine-text").value.split("\n").map((l) => l.trim()).filter(Boolean).map((label) => ({ label }));
        const result = await wsPost("/sanctuary/routine", { items });
        if (!result.ok) { dialog.querySelector("#routine-error").textContent = failure(result); return; }
        closeDialog(); refreshWorkspacePage("sanctuary");
      },
    });
  }
});

document.addEventListener("submit", async (event) => {
  const form = event.target;
  if (form.id === "sanctuary-form") {
    event.preventDefault();
    const f = new FormData(form);
    const checklist = Object.fromEntries([...form.querySelectorAll('input[name="check"]')].map((i) => [i.value, i.checked]));
    const mood = f.get("mood") ? Number(f.get("mood")) : null;
    const result = await wsPost("/sanctuary/check-in", { checklist, mood, focus: f.get("focus") || null, reflection: f.get("reflection") || null });
    if (!result.ok) toast(failure(result), { tone: "bad" }); else toast("Check-in saved.");
    refreshWorkspacePage("sanctuary");
  }
  if (form.id === "quiz-form") {
    event.preventDefault();
    const count = form.querySelectorAll(".quiz-q").length;
    const answers = [...Array(count).keys()].map((i) => Number(form.querySelector(`input[name="q${i}"]:checked`)?.value ?? -1));
    if (answers.includes(-1)) { toast("Answer every question first.", { tone: "bad" }); return; }
    const result = await wsPost(`/academy/lessons/${form.dataset.lessonId}/attempt`, { answers });
    if (!result.ok) { toast(failure(result), { tone: "bad" }); return; }
    academyState.result = result.payload;
    toast(result.payload.passed ? "Lesson completed." : `Score ${result.payload.score}%. Review and try again.`);
    refreshWorkspacePage("academy");
  }
});
