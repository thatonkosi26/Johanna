// Trader -> Broker Journal, Results and Price Alerts (EdgeFlo gap programme, minimalist redesign,
// 2026-12-10). Real data only:
//   Broker Journal  closed positions imported from MT5 with the broker's own results, a month
//                   calendar (SAST trading days), emotion/mistake tags, notes, plan link,
//                   screenshots and a reflection (AI when enabled, otherwise rule-based; never a
//                   trade signal).
//   Results         period (today, this week, 14 / 30 days) in money, percent or R, profit factor
//                   (none without a loss), equity line, plan statistics, the active plan and a
//                   weekly review.
//   Price alerts    checked against the live MT5 mid price while the page is open (no background
//                   monitoring, no notification service).
import { decimal, esc } from "../shared/format.js";
import { closeDialog, openDialog, toast } from "../shared/ui.js";
import { chip, failure, num, panel, refreshWorkspacePage, registerWorkspacePage, when, wsGet, wsPost } from "../shared/workspace.js";
import { moneyText, stat } from "../shared/discipline.js";

const label = (code) => String(code).replaceAll("_", " ");
const signed = (v, currency) => moneyText(typeof v === "number" ? v : null, currency);

// ================================================================== Broker Journal
const journal = { month: null, data: null, calendar: null, busy: false };

function monthKey(date = new Date()) {
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}`;
}
function shiftMonth(key, delta) {
  const [y, m] = key.split("-").map(Number);
  return monthKey(new Date(y, m - 1 + delta, 1));
}

function calendarGrid(cal) {
  if (!cal) return `<p class="muted small">The calendar is not available.</p>`;
  const [y, m] = cal.month.split("-").map(Number);
  const first = new Date(Date.UTC(y, m - 1, 1));
  const days = new Date(Date.UTC(y, m, 0)).getUTCDate();
  const offset = (first.getUTCDay() + 6) % 7; // Monday first
  const cells = [];
  for (let i = 0; i < offset; i += 1) cells.push('<div class="jc-cell empty" aria-hidden="true"></div>');
  for (let d = 1; d <= days; d += 1) {
    const key = `${cal.month}-${String(d).padStart(2, "0")}`;
    const day = cal.days?.[key];
    const tone = !day ? "" : day.net > 0 ? "pos" : day.net < 0 ? "neg" : "flat";
    cells.push(`<div class="jc-cell ${tone}" data-day="${key}"><span class="jc-date">${d}</span>${day ? `<strong>${esc(num(day.net))}</strong><small>${day.trades} trade${day.trades === 1 ? "" : "s"}</small>` : ""}</div>`);
  }
  const s = cal.month_summary ?? {};
  const head = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"].map((d) => `<div class="jc-head">${d}</div>`).join("");
  return `<div class="jc-bar"><button class="ghost-button small" type="button" data-jc-month="-1" aria-label="Previous month">‹</button><strong>${esc(new Date(y, m - 1, 1).toLocaleString(undefined, { month: "long", year: "numeric" }))}</strong><button class="ghost-button small" type="button" data-jc-month="1" aria-label="Next month">›</button><span class="muted small">Net ${esc(num(s.net))} · ${s.trades ?? 0} trades · win rate ${s.win_rate == null ? "—" : `${s.win_rate}%`}</span></div>
    <div class="jc-grid" role="grid" aria-label="Results by trading day (SAST)">${head}${cells.join("")}</div>
    <p class="muted small">${esc(cal.time_zone)}.</p>`;
}

function tradesTable(d) {
  const rows = d.trades ?? [];
  if (!rows.length) return `<div class="tr-empty"><strong>No imported trades</strong><p>Import your closed positions from MetaTrader 5. Johanna reads the broker's own results; nothing is changed at the broker.</p></div>`;
  return `<div class="table-scroll"><table class="data-table tr-table" id="journal-trades"><thead><tr><th scope="col">Closed</th><th scope="col">Market</th><th scope="col">Side</th><th scope="col" class="num">Volume</th><th scope="col" class="num">Net</th><th scope="col">Tags</th><th scope="col"><span class="visually-hidden">Open</span></th></tr></thead><tbody>${rows.slice().reverse().map((t) => `<tr data-trade="${esc(t.trade_ref)}"><td>${when(t.closed_at)}</td><td>${esc(t.symbol)}</td><td>${esc(t.side === "sell" ? "Sell" : "Buy")}</td><td class="num">${esc(t.volume)}</td><td class="num ${t.net > 0 ? "pos" : t.net < 0 ? "neg" : ""}">${esc(num(t.net))} <small>${esc(t.currency ?? "")}</small></td><td>${[...t.emotions, ...t.mistakes].slice(0, 3).map((x) => chip(label(x))).join(" ")}${t.screenshots ? chip(`${t.screenshots} image${t.screenshots === 1 ? "" : "s"}`) : ""}${t.note ? chip("note") : ""}</td><td><button class="ghost-button small" type="button" data-trade-open="${esc(t.trade_ref)}">Review</button></td></tr>`).join("")}</tbody></table></div>`;
}

registerWorkspacePage("broker-journal", {
  title: "Broker Journal",
  subtitle: "Closed trades from MetaTrader 5 with the broker's own results. Tag, annotate and reflect.",
  headingExtra: () => '<button class="button" type="button" data-journal-import>Import from MT5</button>',
  async load() {
    journal.month = journal.month || monthKey();
    const [trades, calendar] = await Promise.all([wsGet("/journal/trades"), wsGet(`/journal/calendar?month=${journal.month}`)]);
    if (!trades.ok) throw new Error(failure(trades, "The journal could not be read."));
    journal.data = trades.payload;
    journal.calendar = calendar.ok ? calendar.payload : null;
    return journal;
  },
  render(j) {
    const last = j.data.import?.last_import;
    const lastText = !last ? "Not imported yet." : last.status === "OK" ? `Last import ${when(last.at)}: ${last.detail?.added ?? 0} new, ${last.detail?.already_imported ?? 0} already imported.` : `Last import ${when(last.at)} failed: ${last.detail?.message ?? last.status}.`;
    return `<p class="muted small" id="journal-import-status">${esc(j.data.note)} ${esc(lastText)}</p>
      ${panel("Calendar", "Trading days in SAST", `<div id="journal-calendar">${calendarGrid(j.calendar)}</div>`)}
      ${panel("Trades", `${(j.data.trades ?? []).length}`, tradesTable(j.data))}`;
  },
  after(root, j) {
    root.addEventListener("click", (event) => {
      const step = event.target.closest("[data-jc-month]");
      if (step) { journal.month = shiftMonth(journal.month, Number(step.dataset.jcMonth)); refreshWorkspacePage("broker-journal"); return; }
      const ref = event.target.closest("[data-trade-open]")?.dataset.tradeOpen;
      if (ref) openTrade((j.data.trades ?? []).find((t) => t.trade_ref === ref), j.data);
    });
  },
});

document.addEventListener("click", async (event) => {
  if (!event.target.closest("[data-journal-import]") || journal.busy) return;
  journal.busy = true;
  const result = await wsPost("/journal/import", { days: 90 });
  journal.busy = false;
  if (!result.ok) { toast(failure(result, "The import failed."), { tone: "warn" }); return; }
  const r = result.payload.import ?? {};
  toast(`MT5 history read: ${r.added ?? 0} new closed position(s), ${r.already_imported ?? 0} already imported.`);
  refreshWorkspacePage("broker-journal");
});

function tagBoxes(name, options, chosen) {
  return `<div class="tag-boxes">${options.map((o) => `<label class="tag-box"><input type="checkbox" name="${name}" value="${esc(o)}" ${chosen.includes(o) ? "checked" : ""}><span>${esc(label(o))}</span></label>`).join("")}</div>`;
}

function openTrade(t, data) {
  if (!t) return;
  const body = `<div class="trade-drawer">
    <div class="tr-stats compact">${stat("Net", signed(t.net, t.currency))}${stat("Gross", esc(num(t.gross)))}${stat("Costs", esc(num(t.costs)))}${stat("Volume", esc(t.volume))}</div>
    <p class="muted small">${esc(t.symbol)} ${esc(t.side)} · opened ${when(t.opened_at)} at ${esc(t.open_price)} · closed ${when(t.closed_at)} at ${esc(t.close_price)} · ${esc(t.source)}</p>
    <form id="trade-form" class="form-grid" novalidate>
      <fieldset class="wide"><legend>How did you feel?</legend>${tagBoxes("emotions", data.emotions ?? [], t.emotions)}</fieldset>
      <fieldset class="wide"><legend>Mistakes</legend>${tagBoxes("mistakes", data.mistakes ?? [], t.mistakes)}</fieldset>
      <label class="field">Followed my plan<select class="select" name="followed_plan"><option value="">Not recorded</option><option value="true" ${t.followed_plan === true ? "selected" : ""}>Yes</option><option value="false" ${t.followed_plan === false ? "selected" : ""}>No</option></select></label>
      <label class="field">Planned risk (account currency)<input class="text-input" name="risk_amount" inputmode="decimal" value="${t.risk_amount ?? ""}" placeholder="Needed for R"></label>
      <label class="field">Rating (1–5)<input class="text-input" name="rating" inputmode="numeric" value="${t.rating ?? ""}"></label>
      <label class="field wide">Notes<textarea class="text-input" name="note" rows="3" maxlength="5000">${esc(t.note)}</textarea></label>
      <p class="form-error wide" id="trade-error" role="alert"></p>
    </form>
    <section class="trade-shots"><div class="opportunity-head"><strong>Screenshots</strong><label class="ghost-button small">Add image<input type="file" accept="image/png,image/jpeg" data-shot-file hidden></label></div><div id="trade-shots" class="shot-grid"><p class="muted small">Loading…</p></div></section>
    <section class="trade-reflect"><div class="opportunity-head"><strong>Reflection</strong><button class="ghost-button small" type="button" data-trade-reflect>Reflect on this trade</button></div><div id="trade-reflection"></div></section>
  </div>`;
  openDialog({
    title: `${t.symbol} ${t.side === "sell" ? "sell" : "buy"} · ${num(t.net)} ${t.currency ?? ""}`,
    body, wide: true,
    actions: [["cancel", "Close", "ghost-button"], ["save", "Save", "button primary"]],
    onAction: async (action, dialog) => {
      if (action !== "save") return closeDialog();
      const f = new FormData(dialog.querySelector("#trade-form"));
      const text = (k) => String(f.get(k) ?? "").trim();
      const payload = {
        emotions: f.getAll("emotions"), mistakes: f.getAll("mistakes"), note: text("note"),
        followed_plan: text("followed_plan") === "" ? null : text("followed_plan") === "true",
        risk_amount: text("risk_amount") === "" ? null : Number(text("risk_amount")),
        rating: text("rating") === "" ? null : Number(text("rating")),
      };
      const result = await wsPost(`/journal/trades/${encodeURIComponent(t.trade_ref)}`, payload);
      if (!result.ok) { dialog.querySelector("#trade-error").textContent = failure(result); return; }
      closeDialog();
      toast("Saved.");
      refreshWorkspacePage("broker-journal");
    },
  });
  const dialog = document.querySelector(".j-dialog");
  loadShots(t.trade_ref);
  dialog?.querySelector("[data-shot-file]")?.addEventListener("change", (event) => uploadShot(t.trade_ref, event.target.files?.[0]));
  dialog?.querySelector("[data-trade-reflect]")?.addEventListener("click", async (event) => {
    event.target.disabled = true;
    const result = await wsPost(`/journal/trades/${encodeURIComponent(t.trade_ref)}/reflect`, {});
    event.target.disabled = false;
    const host = document.querySelector("#trade-reflection");
    if (host) host.innerHTML = result.ok ? coachMarkup(result.payload) : `<p class="error-text">${esc(failure(result))}</p>`;
  });
}

async function loadShots(ref) {
  const host = document.querySelector("#trade-shots");
  const result = await wsGet(`/journal/trades/${encodeURIComponent(ref)}/screenshots`);
  if (!host) return;
  const shots = result.ok ? result.payload.screenshots ?? [] : [];
  host.innerHTML = shots.length
    ? shots.map((s) => `<figure class="shot"><img src="${esc(s.data_url)}" alt="${esc(s.caption || "Trade screenshot")}"><figcaption><button class="text-link" type="button" data-shot-delete="${esc(s.id)}">Delete</button></figcaption></figure>`).join("")
    : `<p class="muted small">${result.ok ? "No screenshots yet (PNG or JPEG, up to 2 MB, 6 per trade)." : esc(failure(result))}</p>`;
  host.querySelectorAll("[data-shot-delete]").forEach((b) => b.addEventListener("click", async () => {
    const r = await wsPost(`/journal/screenshots/${b.dataset.shotDelete}/delete`, {});
    if (!r.ok) toast(failure(r), { tone: "warn" });
    loadShots(ref);
  }));
}

function uploadShot(ref, file) {
  if (!file) return;
  if (file.size > 2 * 1024 * 1024) { toast("The image is larger than 2 MB.", { tone: "warn" }); return; }
  const reader = new FileReader();
  reader.onload = async () => {
    const result = await wsPost(`/journal/trades/${encodeURIComponent(ref)}/screenshots`, { data: String(reader.result) });
    if (!result.ok) toast(failure(result), { tone: "warn" });
    loadShots(ref);
  };
  reader.readAsDataURL(file);
}

function coachMarkup(entry) {
  const c = entry.content ?? {};
  const parts = Object.entries(c).map(([k, v]) => `<div><strong class="small">${esc(label(k))}</strong>${Array.isArray(v) ? `<ul class="ws-list">${v.map((x) => `<li>${esc(typeof x === "string" ? x : JSON.stringify(x))}</li>`).join("")}</ul>` : `<p class="small">${esc(typeof v === "string" ? v : JSON.stringify(v))}</p>`}</div>`).join("");
  return `<div class="coach-entry"><span class="tr-pill ${entry.ai_generated ? "" : "ok"}">${esc(entry.label)}</span>${entry.message ? `<p class="muted small">${esc(entry.message)}</p>` : ""}${parts}</div>`;
}

// ================================================================== Results
const results = { period: "30d", unit: "money", data: null, plans: null, coach: null, active: null };
const PERIODS = [["day", "Today"], ["week", "This week"], ["14d", "14 days"], ["30d", "30 days"]];
const UNITS = [["money", "Money"], ["percent", "%"], ["r", "R"]];

// The equity chart: cumulative net result over time, with a value axis, date axis and one
// marker per closed trade (hover: date, the trade's result and the running total). Dates are in
// SAST, like the Broker Journal calendar. A "Trade by trade" list gives the exact figures.
const SAST = "Africa/Johannesburg";
const dayLabel = new Intl.DateTimeFormat("en-GB", { timeZone: SAST, day: "2-digit", month: "short" });
const stampLabel = new Intl.DateTimeFormat("en-GB", { timeZone: SAST, day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" });
const signedText = (v) => `${v > 0 ? "+" : ""}${decimal(v) ?? "—"}`;

function niceTicks(min, max, count = 4) {
  const span = max - min || Math.abs(max) || 1;
  const raw = span / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw) ?? raw;
  const ticks = [];
  for (let v = Math.floor(min / step) * step; v <= max + step * 1e-9; v += step) ticks.push(Math.round(v / step) * step);
  return ticks;
}

export function equityPoints(curve) {
  let previous = 0;
  return (curve ?? []).map((p) => {
    const at = new Date(p.at);
    const point = { at, time: at.getTime(), total: Number(p.net), trade: Math.round((Number(p.net) - previous) * 100) / 100 };
    previous = Number(p.net);
    return point;
  }).filter((p) => Number.isFinite(p.time) && Number.isFinite(p.total));
}

function equityChart(curve, currency) {
  const points = equityPoints(curve);
  if (!points.length) return `<p class="muted small">No closed trades in this period.</p>`;
  const W = 1000, H = 260, L = 72, R = 16, T = 14, B = 34;
  const first = points[0].time, last = points.at(-1).time;
  const t0 = first === last ? first - 3600e3 : first, t1 = first === last ? last + 3600e3 : last;
  const ticks = niceTicks(Math.min(0, ...points.map((p) => p.total)), Math.max(0, ...points.map((p) => p.total)));
  const lo = ticks[0], hi = ticks.at(-1) === lo ? lo + 1 : ticks.at(-1);
  const x = (t) => L + ((t - t0) / (t1 - t0)) * (W - L - R);
  const y = (v) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  const unit = currency ? ` ${currency}` : "";
  const grid = ticks.map((v) => `<line class="eq-grid${v === 0 ? " zero" : ""}" x1="${L}" x2="${W - R}" y1="${y(v).toFixed(1)}" y2="${y(v).toFixed(1)}"/><text class="eq-y" x="${L - 8}" y="${(y(v) + 4).toFixed(1)}">${esc(decimal(v, Math.abs(hi - lo) < 10 ? 2 : 0))}</text>`).join("");
  // Date labels on SAST midnights (UTC+2, no daylight saving), at most about six of them.
  const DAY = 86400e3, OFFSET = 2 * 3600e3;
  const firstDay = Math.ceil((t0 + OFFSET) / DAY) * DAY - OFFSET;
  const step = Math.max(1, Math.ceil((t1 - firstDay) / DAY / 6)) * DAY;
  const xTicks = [];
  for (let t = firstDay; t <= t1; t += step) xTicks.push(t);
  const xAxis = xTicks.map((t) => {
    const px = x(t);
    const anchor = px < L + 30 ? "start" : px > W - R - 30 ? "end" : "middle";
    return `<line class="eq-tick" x1="${px.toFixed(1)}" x2="${px.toFixed(1)}" y1="${H - B}" y2="${H - B + 5}"/><text class="eq-x" x="${px.toFixed(1)}" y="${H - 10}" text-anchor="${anchor}">${esc(dayLabel.format(new Date(t)))}</text>`;
  }).join("");
  const path = [`${x(first).toFixed(1)},${y(0).toFixed(1)}`, ...points.map((p) => `${x(p.time).toFixed(1)},${y(p.total).toFixed(1)}`)].join(" ");
  const markers = points.map((p) => `<circle class="eq-pt ${p.trade >= 0 ? "win" : "loss"}" cx="${x(p.time).toFixed(1)}" cy="${y(p.total).toFixed(1)}" r="5" tabindex="0"><title>${esc(stampLabel.format(p.at))} SAST · trade ${esc(signedText(p.trade))}${esc(unit)} · total ${esc(signedText(p.total))}${esc(unit)}</title></circle>`).join("");
  const label = `Cumulative net result${unit ? ` in${unit}` : ""}: ${points.length} trades from ${stampLabel.format(points[0].at)} to ${stampLabel.format(points.at(-1).at)} SAST, ending at ${signedText(points.at(-1).total)}${unit}.`;
  const rows = points.slice().reverse().map((p) => `<tr><td>${esc(stampLabel.format(p.at))}</td><td class="num ${p.trade < 0 ? "neg" : "pos"}">${esc(signedText(p.trade))}</td><td class="num">${esc(signedText(p.total))}</td></tr>`).join("");
  return `<svg class="equity-chart" id="equity-chart" viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(label)}">${grid}<line class="eq-axis" x1="${L}" x2="${W - R}" y1="${H - B}" y2="${H - B}"/>${xAxis}<polyline class="eq-line ${points.at(-1).total >= 0 ? "up" : "down"}" points="${path}"/>${markers}</svg>
    <p class="muted small eq-hint">Hover over or focus a point for its date and result. Times in SAST.</p>
    <details class="disclosure" id="equity-trades"><summary>Trade by trade (${points.length})</summary><div class="table-scroll"><table class="data-table"><thead><tr><th>Closed (SAST)</th><th class="num">Trade${esc(unit)}</th><th class="num">Running total${esc(unit)}</th></tr></thead><tbody>${rows}</tbody></table></div></details>`;
}

function headline(d) {
  const s = d.stats ?? {};
  const cur = d.currency;
  const value = results.unit === "percent"
    ? (s.percent == null ? "—" : `${s.percent > 0 ? "+" : ""}${s.percent}%`)
    : results.unit === "r"
      ? (s.r?.total == null ? "—" : `${s.r.total > 0 ? "+" : ""}${s.r.total} R`)
      : signed(s.net, cur);
  const note = results.unit === "percent" ? (d.percent_note ?? `Of a ${num(d.start_balance)} starting balance`) : results.unit === "r" ? `${d.r_note} ${s.r?.trades_with_risk ?? 0} of ${s.trades ?? 0} trades.` : "Net after the broker's costs";
  return `<div class="tr-stats" id="results-stats">
    ${stat("Net result", value, esc(note), "results-net")}
    ${stat("Profit factor", s.profit_factor == null ? "—" : esc(s.profit_factor), esc(s.profit_factor_note ?? "Gross profit ÷ gross loss"), "results-pf")}
    ${stat("Win rate", s.win_rate == null ? "—" : `${s.win_rate}%`, `${s.wins ?? 0} won · ${s.losses ?? 0} lost · ${s.breakeven ?? 0} even`)}
    ${stat("Expectancy", s.expectancy == null ? "—" : esc(num(s.expectancy)), "Average net per trade")}
    ${stat("Worst losing run", String(s.max_consecutive_losses ?? 0), "Consecutive losses")}
  </div>`;
}

function plansBlock(p, active) {
  if (!p) return `<p class="muted small">Plan statistics are not available.</p>`;
  if (!p.plans?.length) return `<p class="muted small">No trade plans yet. Write one in the Notebook, then link trades to it from the Broker Journal.</p>`;
  return `<div class="table-scroll"><table class="data-table tr-table" id="results-plans"><thead><tr><th scope="col">Plan</th><th scope="col" class="num">Trades</th><th scope="col" class="num">Net</th><th scope="col" class="num">Win rate</th><th scope="col" class="num">Followed</th><th scope="col"><span class="visually-hidden">Active</span></th></tr></thead><tbody>${p.plans.map((x) => `<tr><td>${esc(x.title)}${x.symbol ? ` <small class="muted">${esc(x.symbol)}</small>` : ""}</td><td class="num">${x.stats.trades}</td><td class="num">${esc(num(x.stats.net))}</td><td class="num">${x.stats.win_rate == null ? "—" : `${x.stats.win_rate}%`}</td><td class="num">${x.compliance == null ? "—" : `${x.compliance}% of ${x.compliance_trades}`}</td><td>${x.active ? '<span class="tr-pill ok">Active</span>' : `<button class="ghost-button small" type="button" data-plan-active="${esc(x.id)}">Make active</button>`}</td></tr>`).join("")}</tbody></table></div>${active?.plan ? `<p class="small">Active plan: <strong>${esc(active.plan.title)}</strong> — shown on the Trading page.</p>` : ""}`;
}

// Manual vs automated (2026-12-10): reported by the backend; automated is never estimated.
function originBlock(d) {
  const o = d?.by_origin;
  if (!o) return "";
  return `<div class="tr-origin" id="results-origin"><span><strong>Manual</strong> ${esc(o.manual.trades)} trade${o.manual.trades === 1 ? "" : "s"}</span><span><strong>Automated</strong> ${esc(o.automated.trades)}</span><small class="muted">${esc(o.automated.note)}</small></div>`;
}

registerWorkspacePage("results", {
  title: "Results",
  subtitle: "Your broker-verified results by period, with your plans and a weekly review",
  async load() {
    const [perf, plans, coach, active] = await Promise.all([
      wsGet(`/journal/performance?period=${results.period}`), wsGet("/journal/plans"), wsGet("/journal/coach"), wsGet("/journal/active-plan"),
    ]);
    if (!perf.ok) throw new Error(failure(perf, "Results could not be read."));
    Object.assign(results, { data: perf.payload, plans: plans.ok ? plans.payload : null, coach: coach.ok ? coach.payload : null, active: active.ok ? active.payload : null });
    return results;
  },
  render(r) {
    const seg = (attr, items, on) => `<div class="tw-seg" role="group">${items.map(([id, text]) => `<button type="button" class="tw-seg-btn${id === on ? " active" : ""}" ${attr}="${id}" aria-pressed="${id === on}">${esc(text)}</button>`).join("")}</div>`;
    const reviews = (r.coach?.entries ?? []).filter((e) => e.kind === "weekly_review").slice(0, 3);
    return `<div class="tw-bar">${seg("data-results-period", PERIODS, r.period)}${seg("data-results-unit", UNITS, r.unit)}</div>
      ${headline(r.data)}
      ${originBlock(r.data)}
      ${panel("Equity", r.data.currency ? `Cumulative net, ${esc(r.data.currency)}` : "", `<div class="equity-wrap">${equityChart(r.data.stats?.equity_curve, r.data.currency)}</div>`)}
      ${panel("Plans", "", plansBlock(r.plans, r.active))}
      ${panel("Weekly review", "", `<div class="row-actions"><button class="button" type="button" data-weekly-review="current">Review this week</button><button class="ghost-button" type="button" data-weekly-review="previous">Review last week</button></div><div id="weekly-review">${reviews.map(coachMarkup).join("") || '<p class="muted small">No reviews yet. A review summarises your results and tags; it never suggests trades.</p>'}</div>`)}`;
  },
  after(root) {
    root.addEventListener("click", async (event) => {
      const period = event.target.closest("[data-results-period]")?.dataset.resultsPeriod;
      if (period) { results.period = period; refreshWorkspacePage("results"); return; }
      const unit = event.target.closest("[data-results-unit]")?.dataset.resultsUnit;
      if (unit) { results.unit = unit; refreshWorkspacePage("results"); return; }
      const plan = event.target.closest("[data-plan-active]")?.dataset.planActive;
      if (plan) {
        const res = await wsPost("/journal/active-plan", { plan_id: plan });
        if (!res.ok) toast(failure(res), { tone: "warn" });
        refreshWorkspacePage("results");
        return;
      }
      const week = event.target.closest("[data-weekly-review]");
      if (week) {
        week.disabled = true;
        const res = await wsPost("/journal/weekly-review", { week: week.dataset.weeklyReview });
        week.disabled = false;
        if (!res.ok) { toast(failure(res), { tone: "warn" }); return; }
        refreshWorkspacePage("results");
      }
    });
  },
});

// ================================================================== Price alerts
const alerts = { data: null };
registerWorkspacePage("alerts", {
  title: "Price Alerts",
  subtitle: "Checked against the live MT5 price while this page is open",
  async load() {
    const res = await wsGet("/alerts");
    if (!res.ok) throw new Error(failure(res, "Alerts could not be read."));
    alerts.data = res.payload;
    return alerts;
  },
  render(a) {
    const rows = a.data.alerts ?? [];
    const fired = new Set(a.data.triggered_now ?? []);
    const list = rows.length ? `<div class="table-scroll"><table class="data-table tr-table" id="alerts-table"><thead><tr><th scope="col">Market</th><th scope="col">Condition</th><th scope="col">Status</th><th scope="col">Note</th><th scope="col"><span class="visually-hidden">Action</span></th></tr></thead><tbody>${rows.map((r) => `<tr class="${fired.has(r.id) ? "fired" : ""}"><td>${esc(r.symbol)}</td><td>${esc(r.condition)} ${esc(r.price)}</td><td><span class="tr-pill ${r.status === "triggered" ? "ok" : r.status === "active" ? "" : "warn"}">${esc(r.status)}</span>${r.triggered_at ? `<small class="tr-sub">${when(r.triggered_at)} at ${esc(num(r.triggered_price, 5))}</small>` : ""}</td><td>${esc(r.note ?? "")}</td><td>${r.status === "active" ? `<button class="ghost-button small" type="button" data-alert-cancel="${esc(r.id)}">Cancel</button>` : ""}</td></tr>`).join("")}</tbody></table></div>` : `<p class="muted small">No alerts yet.</p>`;
    return `${fired.size ? `<p class="tr-flag" role="alert">${fired.size} alert${fired.size === 1 ? "" : "s"} reached ${fired.size === 1 ? "its" : "their"} price.</p>` : ""}
      ${panel("New alert", "", `<form id="alert-form" class="form-grid" novalidate><label class="field">Market<select class="select" name="symbol"><option>EURUSD</option><option>GBPUSD</option><option>USDJPY</option></select></label><label class="field">When the price is<select class="select" name="condition"><option value="above">at or above</option><option value="below">at or below</option></select></label><label class="field">Price<input class="text-input" name="price" inputmode="decimal" required></label><label class="field">Note<input class="text-input" name="note" maxlength="200"></label><p class="form-error wide" id="alert-error" role="alert"></p><div class="row-actions wide"><button class="button primary" type="submit">Add alert</button></div></form>`)}
      ${panel("Your alerts", esc(a.data.note ?? ""), list)}`;
  },
  after(root) {
    root.querySelector("#alert-form")?.addEventListener("submit", async (event) => {
      event.preventDefault();
      const f = new FormData(event.target);
      const res = await wsPost("/alerts", { symbol: f.get("symbol"), condition: f.get("condition"), price: Number(String(f.get("price")).replace(",", ".")), note: String(f.get("note") || "") });
      if (!res.ok) { root.querySelector("#alert-error").textContent = failure(res); return; }
      refreshWorkspacePage("alerts");
    });
    root.addEventListener("click", async (event) => {
      const id = event.target.closest("[data-alert-cancel]")?.dataset.alertCancel;
      if (!id) return;
      const res = await wsPost(`/alerts/${id}/cancel`, {});
      if (!res.ok) toast(failure(res), { tone: "warn" });
      refreshWorkspacePage("alerts");
    });
  },
});
