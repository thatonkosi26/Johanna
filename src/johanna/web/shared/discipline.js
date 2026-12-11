// Shared risk and discipline components for the Trader workspace (minimalist redesign,
// 2026-12-10). Everything shown here comes from the backend:
//   GET /api/workspace/risk/overview   -> verdict, drawdown, open risk, margin, issues
//   GET /api/workspace/guardrails/today -> today's discipline (daily guardrails)
//   GET /api/workspace/risk/positions  -> broker positions with their protection
//   GET /api/workspace/manual/orders   -> manual orders with their lifecycle status
// Rules this module keeps (owner requirements): a verdict is never "safe" when anything is
// unverified; blocking restrictions are always written out (never only in a tooltip); a value
// the backend did not verify is shown as "—" with the reason in words.
import { decimal, esc } from "./format.js";
import { wsGet } from "./workspace.js";

export const discipline = { overview: undefined, guardrails: undefined, positions: undefined, orders: undefined, at: 0, seq: 0 };

const settle = (result) => (result.ok ? result.payload : { __error: result.payload?.message || "unavailable" });

export async function loadDiscipline({ positions = false, orders = false } = {}) {
  const seq = ++discipline.seq;
  const requests = [wsGet("/risk/overview"), wsGet("/guardrails/today")];
  if (positions) requests.push(wsGet("/risk/positions"));
  if (orders) requests.push(wsGet("/manual/orders"));
  const results = await Promise.all(requests);
  if (seq !== discipline.seq) return discipline;
  discipline.overview = settle(results[0]);
  discipline.guardrails = settle(results[1]);
  let next = 2;
  if (positions) discipline.positions = settle(results[next++]);
  if (orders) discipline.orders = settle(results[next++]);
  discipline.at = Date.now();
  return discipline;
}

// ------------------------------------------------------------------ small pieces
const fixed = (value, digits = 2) => (typeof value === "number" ? decimal(value, digits) : null);
export const moneyText = (value, currency) => {
  const text = fixed(value);
  return text == null ? "—" : `${value > 0 ? "+" : ""}${text}${currency ? ` ${esc(currency)}` : ""}`;
};
const plainMoney = (value, currency) => {
  const text = fixed(value);
  return text == null ? "—" : `${text}${currency ? ` <small>${esc(currency)}</small>` : ""}`;
};
const until = (iso) => {
  if (!iso) return "";
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? esc(iso) : date.toLocaleString(undefined, { weekday: "short", hour: "2-digit", minute: "2-digit" });
};

// A meter: share (0..1+) of a limit. Over the limit is "bad"; above 75% is "warn".
export function meter(label, share, caption, { tone = "", id = "" } = {}) {
  const known = typeof share === "number" && Number.isFinite(share);
  const width = known ? Math.max(0, Math.min(100, share * 100)) : 0;
  const level = tone || (!known ? "unknown" : share >= 1 ? "bad" : share >= 0.75 ? "warn" : "ok");
  return `<div class="tr-meter ${level}" ${id ? `id="${esc(id)}"` : ""}><div class="tr-meter-head"><span>${esc(label)}</span><strong>${known ? `${Math.round(share * 100)}%` : "—"}</strong></div><div class="tr-meter-track" role="meter" aria-label="${esc(label)}" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${known ? Math.round(width) : 0}" ${known ? "" : 'aria-valuetext="not available"'}><span style="width:${width.toFixed(1)}%"></span></div><p class="tr-meter-caption">${caption}</p></div>`;
}

export const stat = (label, value, note = "", id = "") => `<div class="tr-stat" ${id ? `id="${esc(id)}"` : ""}><span class="tr-stat-label">${esc(label)}</span><strong class="tr-stat-value">${value}</strong>${note ? `<span class="tr-stat-note">${note}</span>` : ""}</div>`;

// ------------------------------------------------------------------ verdict hero
const VERDICT = {
  restricted: ["bad", "Trading restricted", "A protection rule is blocking new trades."],
  unverified: ["warn", "Not verified", "Johanna cannot confirm every safety check, so nothing is treated as clear."],
  clear: ["ok", "Checks clear", "Every safety check Johanna can see is within its limits."],
};

export function verdictHero(overview, { id = "tr-verdict", compact = false } = {}) {
  if (overview === undefined) return `<section class="tr-verdict loading" id="${esc(id)}" aria-busy="true"><div class="tr-verdict-main"><span class="tr-verdict-dot" aria-hidden="true"></span><div><strong>Checking your account</strong><p>Reading the latest risk state.</p></div></div></section>`;
  if (overview?.__error) return `<section class="tr-verdict warn" id="${esc(id)}" role="status"><div class="tr-verdict-main"><span class="tr-verdict-dot" aria-hidden="true"></span><div><strong>Risk state unavailable</strong><p>${esc(overview.__error)}. Treat trading as not verified.</p></div></div></section>`;
  const [tone, title, fallback] = VERDICT[overview.verdict] ?? VERDICT.unverified;
  const issues = overview.issues ?? [];
  const blocking = issues.filter((i) => i.level === "block");
  const others = issues.filter((i) => i.level !== "block");
  const row = (i) => `<li class="${esc(i.level)}" data-risk-issue><strong>${esc(i.title)}</strong><span>${esc(i.detail ?? "")}</span></li>`;
  // Blocking issues are always written out; the rest fold away in compact mode.
  const list = [
    blocking.length ? `<ul class="tr-issues" data-blocking>${blocking.map(row).join("")}</ul>` : "",
    others.length ? (compact
      ? `<details class="tr-more"><summary>${others.length} other item${others.length === 1 ? "" : "s"} to review</summary><ul class="tr-issues">${others.map(row).join("")}</ul></details>`
      : `<ul class="tr-issues">${others.map(row).join("")}</ul>`) : "",
  ].join("");
  return `<section class="tr-verdict ${tone}" id="${esc(id)}" data-verdict="${esc(overview.verdict)}" role="status" aria-live="polite">
    <div class="tr-verdict-main"><span class="tr-verdict-dot" aria-hidden="true"></span><div><strong>${esc(title)}</strong><p>${esc(overview.headline || fallback)}</p></div></div>
    ${list}
  </section>`;
}

// ------------------------------------------------------------------ account strip
export function accountStrip(overview) {
  if (!overview || overview.__error) return "";
  const a = overview.account ?? {};
  const live = a.status === "LIVE";
  const currency = live ? a.currency ?? null : null;
  const why = live ? "" : esc(a.reason || "MetaTrader 5 is not connected");
  const open = overview.positions?.status === "available" ? String(overview.positions.positions?.length ?? 0) : "—";
  const openRisk = typeof overview.open_risk === "number" ? plainMoney(overview.open_risk, currency) : "—";
  return `<div class="tr-stats" id="tr-account-strip">
    ${stat("Balance", live ? plainMoney(a.balance, currency) : "—", live ? esc(a.account_type ? `${a.account_type} account` : "Verified by MT5") : why)}
    ${stat("Equity", live ? plainMoney(a.equity, currency) : "—", live ? "Balance plus open results" : "")}
    ${stat("Open positions", open, overview.positions?.status === "available" ? "Read from your broker" : esc(overview.positions?.reason || "Not available"))}
    ${stat("Open risk", openRisk, esc(overview.open_risk_note || (typeof overview.open_risk === "number" ? "Loss if every stop-loss is hit" : "Not every position has a verified stop-loss risk")))}
    ${stat("Margin used", typeof overview.margin_use_pct === "number" ? `${overview.margin_use_pct.toFixed(1)}%` : "—", "Of equity")}
  </div>`;
}

// ------------------------------------------------------------------ drawdown
function drawdownMeter(d, id) {
  if (!d) return "";
  if (d.status === "not_decided") return meter(d.label, null, `${esc(d.detail)} No limit is applied until you set one.`, { tone: "unknown", id });
  if (d.status === "unverified") return meter(d.label, null, `Limit ${esc(d.limit_pct)}%. ${esc(d.detail)}`, { tone: "unknown", id });
  const share = d.limit_pct ? d.current_pct / d.limit_pct : null;
  const caption = `${esc(d.current_pct)}% of a ${esc(d.limit_pct)}% limit${d.status === "breached" ? " — limit breached, new trades are refused" : ` · ${esc(fixed(d.remaining) ?? "—")} left`}`;
  return meter(d.label, share, caption, { id, tone: d.status === "breached" ? "bad" : "" });
}

export function drawdownBlock(overview) {
  if (!overview || overview.__error) return "";
  const dd = overview.drawdown ?? {};
  return `<div class="tr-meters" id="tr-drawdown">${drawdownMeter(dd.daily, "tr-dd-daily")}${drawdownMeter(dd.overall, "tr-dd-overall")}</div>`;
}

// ------------------------------------------------------------------ today's discipline
const CHECK_TEXT = { clear: "Clear", blocked: "Blocked", unverified: "Not verified", not_set: "Not set" };

function checkMeter(c) {
  const id = `tr-guard-${c.id}`;
  if (c.status === "not_set") return `<div class="tr-check not_set" id="${esc(id)}"><span>${esc(c.label)}</span><strong>Not set</strong><small>${esc(c.detail)}</small></div>`;
  if (c.id === "daily_loss" || c.id === "weekly_loss") {
    const share = typeof c.value === "number" && c.limit ? Math.max(0, -c.value) / Number(c.limit) : null;
    return meter(c.label, c.status === "unverified" ? null : share, esc(c.detail), { id, tone: c.status === "blocked" ? "bad" : c.status === "unverified" ? "unknown" : "" });
  }
  if (c.id === "daily_profit") {
    const share = typeof c.value === "number" && c.limit ? Math.max(0, c.value) / Number(c.limit) : null;
    return meter(c.label, c.status === "unverified" ? null : share, esc(c.detail), { id, tone: c.status === "blocked" ? "bad" : c.status === "unverified" ? "unknown" : "ok" });
  }
  if (c.id === "max_trades") {
    const share = typeof c.value === "number" && c.limit ? c.value / Number(c.limit) : null;
    return meter(c.label, c.status === "unverified" ? null : share, esc(c.detail), { id, tone: c.status === "blocked" ? "bad" : c.status === "unverified" ? "unknown" : "" });
  }
  return `<div class="tr-check ${esc(c.status)}" id="${esc(id)}"><span>${esc(c.label)}</span><strong>${esc(CHECK_TEXT[c.status] ?? c.status)}</strong><small>${esc(c.detail)}${c.until_utc ? ` (until ${until(c.until_utc)})` : ""}</small></div>`;
}

export function disciplinePanel(g, { id = "tr-discipline", link = "" } = {}) {
  const head = (meta) => `<div class="panel-head"><h2 class="panel-title" id="${esc(id)}-title">Today's discipline</h2><span class="panel-meta">${meta}</span>${link}</div>`;
  if (g === undefined) return `<section class="panel tr-discipline" id="${esc(id)}" aria-labelledby="${esc(id)}-title">${head("")}<p class="muted">Reading today's guardrails…</p></section>`;
  if (g?.__error) return `<section class="panel tr-discipline" id="${esc(id)}" aria-labelledby="${esc(id)}-title">${head("")}<p class="tr-flag warn">Today's guardrails could not be read: ${esc(g.__error)}. Nothing is treated as clear.</p></section>`;
  const today = g.today ?? null;
  const statusText = { blocked: "Blocked", unverified: "Not verified", clear: "Within limits", not_configured: "No limits set" }[g.status] ?? g.status;
  const tone = { blocked: "bad", unverified: "warn", clear: "ok", not_configured: "" }[g.status] ?? "";
  const blocking = (g.blocking ?? []).map((b) => `<li class="${b.status === "blocked" ? "block" : "warn"}"><strong>${esc(b.label)}</strong><span>${esc(b.detail)}${b.until_utc ? ` (until ${until(b.until_utc)})` : ""}</span></li>`).join("");
  const counts = today ? `<div class="tr-stats compact">
      ${stat("Realised today", today.net_realised == null ? "—" : moneyText(today.net_realised, today.currency), today.source ? esc(today.source) : "Broker history not imported")}
      ${stat("Trades today", today.trades_opened == null ? "—" : String(today.trades_opened), today.trades_closed == null ? "" : `${today.trades_closed} closed · ${today.wins ?? 0} won · ${today.losses ?? 0} lost`)}
      ${stat("This week", today.net_realised_week == null ? "—" : moneyText(today.net_realised_week, today.currency), today.next_reset_utc ? `Day resets ${until(today.next_reset_utc)}` : "")}
    </div>` : "";
  // Limits that are not set are listed on one line (minimal); every other check gets a row.
  const unset = (g.checks ?? []).filter((c) => c.status === "not_set");
  const checks = (g.checks ?? []).filter((c) => c.status !== "not_set").map(checkMeter).join("");
  const unsetLine = unset.length ? `<p class="tr-notset" id="${esc(id)}-unset"><span>Not set, not applied:</span> ${unset.map((c) => `<span class="tr-notset-item">${esc(c.label)}</span>`).join("")}</p>` : "";
  const none = g.status === "not_configured" ? `<p class="muted small">No daily guardrail is set. ${"An administrator sets them in Configuration → Risk Management; empty limits are not applied."}</p>` : "";
  return `<section class="panel tr-discipline" id="${esc(id)}" data-guardrails="${esc(g.status)}" aria-labelledby="${esc(id)}-title">${head(`<span class="tr-pill ${tone}">${esc(statusText)}</span>`)}
    ${blocking ? `<ul class="tr-issues" data-blocking>${blocking}</ul>` : ""}
    ${counts}
    ${checks ? `<div class="tr-meters">${checks}</div>` : ""}
    ${unsetLine}${none}${g.note ? `<p class="muted small">${esc(g.note)}</p>` : ""}
  </section>`;
}

// ------------------------------------------------------------------ positions
const PROTECTION = {
  protected: ["ok", "Stop-loss and target"],
  "stop-loss only": ["ok", "Stop-loss only"],
  unprotected: ["bad", "No stop-loss"],
};

export function positionsTable(payload, { id = "tr-positions", empty = "No open positions at your broker." } = {}) {
  if (payload === undefined) return `<p class="muted" id="${esc(id)}">Reading positions from your broker…</p>`;
  if (payload?.__error) return `<p class="tr-flag warn" id="${esc(id)}">Positions could not be read: ${esc(payload.__error)}.</p>`;
  if (payload.status !== "available") return `<p class="muted" id="${esc(id)}">Broker positions are not available: ${esc(payload.reason || "MetaTrader 5 is not connected")}. Check MetaTrader 5 for the authoritative view.</p>`;
  const rows = payload.positions ?? [];
  if (!rows.length) return `<div class="tr-empty" id="${esc(id)}"><strong>No open positions</strong><p>${esc(empty)}</p></div>`;
  return `<div class="table-scroll"><table class="data-table tr-table" id="${esc(id)}"><thead><tr><th scope="col">Market</th><th scope="col">Side</th><th scope="col" class="num">Volume</th><th scope="col" class="num">Entry</th><th scope="col" class="num">Stop-loss</th><th scope="col" class="num">Target</th><th scope="col" class="num">Risk to stop</th><th scope="col" class="num">Floating</th><th scope="col">Protection</th></tr></thead><tbody>${rows.map((p) => {
    const [tone, text] = PROTECTION[p.protection] ?? ["warn", p.protection ?? "Unknown"];
    return `<tr data-position="${esc(p.ref)}"><td><strong>${esc(p.symbol)}</strong><small class="tr-sub">${esc(p.origin ?? "")}</small></td><td><span class="dir ${p.side === "sell" ? "sell" : "buy"}">${esc(p.side === "sell" ? "Sell" : "Buy")}</span></td><td class="num">${esc(p.volume ?? "—")}</td><td class="num">${esc(p.open_price ?? "—")}</td><td class="num">${esc(p.stop_loss ?? "—")}</td><td class="num">${esc(p.take_profit ?? "—")}</td><td class="num" title="${esc(p.risk_status)}">${p.risk_status === "verified" ? esc(fixed(p.risk_to_stop) ?? "—") : '<span class="muted">—</span>'}</td><td class="num ${Number(p.floating) < 0 ? "neg" : Number(p.floating) > 0 ? "pos" : ""}">${esc(fixed(p.floating) ?? "—")}</td><td><span class="tr-pill ${tone}">${esc(text)}</span></td></tr>`;
  }).join("")}</tbody></table></div>${rows[0]?.actions_note ? `<p class="muted small">${esc(rows[0].actions_note)}</p>` : ""}`;
}

const ORDER_TONE = { FILLED: "ok", CLOSED: "", PARTIALLY_FILLED: "warn", UNCERTAIN: "bad", RECONCILIATION_REQUIRED: "bad", REJECTED_BY_BROKER: "bad", SUBMISSION_PENDING: "warn", SUBMITTED: "warn", NOT_SENT: "" };

export function ordersTable(payload, { id = "tr-orders", admin = false } = {}) {
  if (payload === undefined) return `<p class="muted" id="${esc(id)}">Reading your orders…</p>`;
  if (payload?.__error) return `<p class="tr-flag warn" id="${esc(id)}">Orders could not be read: ${esc(payload.__error)}.</p>`;
  const rows = payload.orders ?? [];
  const meaning = Object.fromEntries((payload.statuses ?? []).map((s) => [s.status, s.meaning]));
  const unresolved = payload.unresolved ? `<p class="tr-flag bad" data-unresolved>${esc(payload.unresolved)} order${payload.unresolved === 1 ? " needs" : "s need"} reconciliation. New orders are refused until it is resolved.</p>` : "";
  if (!rows.length) return `${unresolved}<p class="muted" id="${esc(id)}">No orders placed through Johanna.</p>`;
  return `${unresolved}<div class="table-scroll"><table class="data-table tr-table" id="${esc(id)}"><thead><tr><th scope="col">Created</th><th scope="col">Market</th><th scope="col">Side</th><th scope="col" class="num">Volume</th><th scope="col" class="num">Stop-loss</th><th scope="col" class="num">Fill</th><th scope="col">Status</th>${admin ? '<th scope="col"><span class="visually-hidden">Action</span></th>' : ""}</tr></thead><tbody>${rows.map((o) => `<tr data-order="${esc(o.request_id)}"><td>${esc(new Date(o.created_at).toLocaleString(undefined, { dateStyle: "short", timeStyle: "short" }))}</td><td>${esc(o.broker_symbol)}</td><td>${esc(o.side === "sell" ? "Sell" : "Buy")}</td><td class="num">${esc(o.volume)}</td><td class="num">${esc(o.stop_loss)}</td><td class="num">${esc(o.fill_price ?? "—")}</td><td><span class="tr-pill ${ORDER_TONE[o.status] ?? ""}" title="${esc(meaning[o.status] ?? "")}">${esc(String(o.status).replaceAll("_", " ").toLowerCase())}</span><small class="tr-sub">${esc(meaning[o.status] ?? "")}</small></td>${admin ? `<td>${o.status === "UNCERTAIN" ? `<button class="ghost-button small" type="button" data-order-resolve="${esc(o.request_id)}">Resolve</button>` : ""}</td>` : ""}</tr>`).join("")}</tbody></table></div>`;
}
