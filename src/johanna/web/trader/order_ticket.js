// Trader -> Trading (manual real-account trading, Milestone A, 2026-12-10; Trading workspace
// with the TradingView chart, 2026-12-10). Layout: instrument and timeframe bar; the chart
// (TradingView, display only -- shared/tv_chart.js) beside a compact order ticket and the risk
// summary; positions and orders below. The chart never feeds the ticket: every figure in the
// ticket comes from the backend, which uses MT5 quotes only.
//
// The browser decides nothing. Every figure and every verdict comes from the backend:
//   POST /manual/validate  the Risk Engine's verdict on this exact order (sends nothing)
//   POST /manual/confirm   re-validated; a confirmation bound to this exact order (sends nothing)
//   POST /manual/submit    re-validated again immediately, then the broker gateway decides --
//                          which refuses every order until real-account submission is activated.
// The review button stays disabled unless the Risk Engine approves; every blocking reason is
// shown with what to do. Validation repeats when an input changes and every few seconds.
import { state } from "../shared/state.js";
import { esc, price } from "../shared/format.js";
import { marketStatus, quoteFor } from "../shared/status.js";
import { closeDialog, openDialog, toast } from "../shared/ui.js";
import { chip, failure, num, panel, registerWorkspacePage, wsGet, wsPost } from "../shared/workspace.js";
import { TV_SYMBOLS, TV_TIMEFRAMES, brokerToChart, mountTvChart, setTvChart, tv, tvChartMarkup } from "../shared/tv_chart.js";
import { ordersTable, positionsTable, verdictHero } from "../shared/discipline.js";
import { outcomeText, riskText, strategyText } from "../shared/plain.js";

const SYMBOLS = [["EURUSDc", "EUR/USD"], ["GBPUSDc", "GBP/USD"], ["USDJPYc", "USD/JPY"]];
const REVALIDATE_MS = 5000;
const ticket = { symbol: TV_SYMBOLS.find((s) => s.id === tv.symbol)?.broker ?? "EURUSDc", bottom: "positions", side_tab: "order", side: "buy", volume: "", stop_loss: "", take_profit: "", view: null, error: "", seq: 0, timer: null, busy: false, permitted: false };
// The backend re-checks the manual execution permission at confirmation and on every submission;
// this flag only decides what the page explains and offers.
const NO_PERMISSION = "Order blocked: your account has not been given manual execution permission. What you can do: ask an administrator to grant it to your account.";
const STATUS_WORDS = {
  APPROVED_FOR_MANUAL_REVIEW: ["Passed every risk check — ready for your review", "ok"],
  REJECTED: ["Blocked by the Risk Engine", "bad"],
  UNVERIFIED: ["Blocked: required information could not be verified", "warn"],
};

const digits = (symbol) => (symbol.startsWith("USDJPY") ? 3 : 5);
const parse = (text) => (String(text).trim() === "" ? null : Number(String(text).replace(",", ".")));

function body() {
  const order = { symbol: ticket.symbol, side: ticket.side, volume: parse(ticket.volume), stop_loss: parse(ticket.stop_loss) };
  const tp = parse(ticket.take_profit);
  if (tp !== null) order.take_profit = tp;
  return order;
}
const complete = () => {
  const order = body();
  return [order.volume, order.stop_loss].every((v) => v !== null && Number.isFinite(v) && v > 0);
};

// ------------------------------------------------------------------ rendering
function quoteBlock() {
  const quote = quoteFor(ticket.symbol) || quoteFor(ticket.symbol.replace(/c$/, ""));
  const d = digits(ticket.symbol);
  if (!quote) return `<p class="small muted" id="ticket-quote">No live quote for ${esc(ticket.symbol)} yet.</p>`;
  return `<div class="ticket-quote" id="ticket-quote"><span>Bid <strong>${price(quote.bid, d)}</strong></span><span>Ask <strong>${price(quote.ask, d)}</strong></span><span>Spread <strong>${esc(quote.spread_pips ?? quote.spread ?? "—")}</strong></span></div>`;
}

function form() {
  const options = SYMBOLS.map(([id, label]) => `<option value="${id}"${id === ticket.symbol ? " selected" : ""}>${label} (${id})</option>`).join("");
  const side = (id, label) => `<button type="button" class="ticket-side ${id}${ticket.side === id ? " active" : ""}" data-ticket-side="${id}" aria-pressed="${ticket.side === id}">${label}</button>`;
  const field = (id, label, hint) => `<label class="ticket-field"><span>${label}</span><input id="ticket-${id}" name="${id}" inputmode="decimal" autocomplete="off" value="${esc(ticket[id])}" aria-describedby="ticket-${id}-hint"><small id="ticket-${id}-hint" class="muted">${hint}</small></label>`;
  return `<form id="ticket-form" class="ticket-form" novalidate>
      <label class="ticket-field"><span>Instrument</span><select id="ticket-symbol" name="symbol">${options}</select></label>
      <div class="ticket-sides" role="group" aria-label="Direction">${side("buy", "BUY")}${side("sell", "SELL")}</div>
      ${quoteBlock()}
      <p class="small muted">Execution: market order at the current ${ticket.side === "buy" ? "ask" : "bid"}.</p>
      ${field("volume", "Volume (lots)", "Exactly this volume is checked; it is never increased.")}
      ${field("stop_loss", "Stop-loss", "Required. It protects the position.")}
      ${field("take_profit", "Take-profit", "Required by the risk policy (reward at least twice the risk).")}
    </form>`;
}

function figures(view) {
  const risk = view?.risk || {};
  const sizing = risk.sizing || {};
  const margin = risk.margin || {};
  const account = risk.account_view || {};
  const currency = sizing.currency || account.currency || "USC";
  const required = margin.mt5_calculator ?? margin.estimated ?? margin.formula;
  const loss = sizing.final_loss ?? sizing.estimated_loss;
  const percent = sizing.final_loss_percent_of_equity ?? sizing.estimated_loss_percent_of_equity;
  const reward = sizing.estimated_reward_net ?? sizing.estimated_reward_gross;
  const costs = sizing.estimated_costs;
  const rows = [
    ["Estimated risk", loss == null ? "Not established" : `${num(loss)} ${currency}`],
    ["Risk as % of equity", percent == null ? "Not established" : `${num(percent, 3)}%`],
    ["Potential reward", reward == null ? "Not established" : `${num(reward)} ${currency}`],
    ["Reward : risk", risk.net_reward_risk != null ? `1 : ${num(risk.net_reward_risk)} after costs` : risk.gross_reward_risk != null ? `1 : ${num(risk.gross_reward_risk)} before costs` : "—"],
    ["Estimated margin", required != null ? `${num(required)} ${currency}` : "Not established"],
    ["Trading costs", costs == null ? "Not verified" : `${num(costs)} ${currency}`],
    ["Free margin", account.free_margin != null ? `${num(account.free_margin)} ${currency}` : "—"],
    ["Balance", account.balance != null ? `${num(account.balance)} ${currency}` : "—"],
    ["Equity", account.equity != null ? `${num(account.equity)} ${currency}` : "—"],
  ];
  return `<dl class="ticket-figures">${rows.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>`;
}

function blocking(view) {
  const items = view?.blocking || [];
  if (!items.length) return "";
  return `<ul class="ticket-blocking" id="ticket-blocking">${items.map((item) => `<li class="${item.kind === "rejection_reasons" ? "bad" : "warn"}"><strong>${esc(item.message)}</strong>${item.details?.length ? `<ul>${item.details.map((d) => `<li class="small">${esc(d)}</li>`).join("")}</ul>` : ""}${item.action ? `<p class="small">What you can do: ${esc(item.action)}</p>` : ""}</li>`).join("")}</ul>`;
}

function permitted(view) {
  const manual = view?.risk?.sizing?.manual_volume;
  if (!manual || manual.within_maximum !== false || !manual.permitted_maximum) return "";
  return `<p class="ticket-permitted" id="ticket-permitted">The largest volume the Risk Engine permits for this stop-loss is <strong>${esc(manual.permitted_maximum)} lots</strong> (${esc(manual.permitted_maximum_basis)}). <button type="button" class="button small" data-ticket-use-volume="${esc(manual.permitted_maximum)}">Use ${esc(manual.permitted_maximum)} lots</button> — you will review and confirm that exact volume.</p>`;
}

function validationPanel() {
  const view = ticket.view;
  let inner;
  if (ticket.error) inner = `<p class="error-text">${esc(ticket.error)}</p>`;
  else if (!complete()) inner = `<p class="muted">Enter a volume and a stop-loss to check the order.</p>`;
  else if (!view) inner = `<p class="muted">Checking with the Risk Engine…</p>`;
  else {
    const [label, tone] = STATUS_WORDS[view.risk_status] || [view.risk_status, "warn"];
    inner = `<div class="ticket-verdict">${chip(label, tone)}</div>${figures(view)}${permitted(view)}${blocking(view)}`;
  }
  const approved = Boolean(view?.eligible_for_confirmation) && complete() && !ticket.error;
  const eligible = approved && ticket.permitted;
  const side = ticket.side === "buy" ? "BUY" : "SELL";
  const hint = approved && !ticket.permitted
    ? `<p class="small muted" id="ticket-permission-hint">${esc(NO_PERMISSION)}</p>`
    : `<p class="small muted">The ${side} button stays disabled until the Risk Engine approves this exact order.</p>`;
  const action = `<div class="ticket-actions"><button type="button" class="button primary ticket-review ${ticket.side}" id="ticket-review" data-ticket-review ${eligible ? "" : "disabled"} aria-describedby="ticket-blocking">Review ${side} order</button>${eligible ? "" : hint}</div>`;
  return panel("Risk Engine validation", "This order only", `<div id="ticket-validation" aria-live="polite">${inner}</div>${action}`);
}

function availability(status) {
  const messages = (status?.blockers || []).map((b) => b.message);
  if (!ticket.permitted) messages.unshift(NO_PERMISSION);
  if (!messages.length) return "";
  return `<section class="panel ticket-availability" id="ticket-availability"><h2 class="panel-title">Sending orders is not available</h2><p class="small">You can check orders here, but nothing can be sent to the broker:</p><ul>${messages.map((m) => `<li>${esc(m)}</li>`).join("")}</ul>${status.open_owner_decisions?.length ? `<p class="small muted">Open owner decisions: ${esc(status.open_owner_decisions.join(", "))}.</p>` : ""}</section>`;
}

// ------------------------------------------------------------------ workspace layout
const MARKET_WORDS = { LIVE: ["Live", "ok"], CACHED: ["Delayed", "warn"], STALE: ["Delayed", "warn"], "…": ["Connecting", ""] };
const page = { scan: undefined };
const symbolLabel = () => TV_SYMBOLS.find((s) => s.id === tv.symbol)?.label ?? tv.symbol;

function toolbar() {
  const [word, tone] = MARKET_WORDS[marketStatus()] ?? ["Unavailable", "bad"];
  const seg = (attr, items, active) => items.map(([id, label]) => `<button type="button" class="tw-seg-btn${id === active ? " active" : ""}" ${attr}="${esc(id)}" aria-pressed="${id === active}">${esc(label)}</button>`).join("");
  return `<div class="tw-bar" id="tw-bar">
    <div class="tw-seg" role="group" aria-label="Instrument">${seg("data-tw-symbol", TV_SYMBOLS.map((s) => [s.id, s.label]), tv.symbol)}</div>
    <div class="tw-seg tw-seg-tf" role="group" aria-label="Chart timeframe">${seg("data-tw-tf", TV_TIMEFRAMES.map((t) => [t, t]), tv.timeframe)}</div>
    <span class="tr-pill ${tone}" id="tw-market" title="Johanna's own MT5 market data (not the chart)">MT5 data: ${esc(word)}</span>
    <span class="tw-quote" id="tw-quote">${brokerQuote()}</span>
  </div>`;
}

function brokerQuote() {
  const quote = quoteFor(ticket.symbol) || quoteFor(ticket.symbol.replace(/c$/, ""));
  if (!quote || marketStatus() !== "LIVE") return `<span class="muted small">No verified MT5 quote</span>`;
  const d = digits(ticket.symbol);
  return `<span class="small muted">${esc(ticket.symbol)} · MT5</span> <span>Bid <strong>${price(quote.bid, d)}</strong></span> <span>Ask <strong>${price(quote.ask, d)}</strong></span>`;
}

function johannaView(scan) {
  if (scan === undefined) return `<p class="muted small">Reading Johanna's latest analysis…</p>`;
  if (!scan || scan.__error) return `<p class="muted small">No market analysis is available${scan?.__error ? `: ${esc(scan.__error)}` : " yet"}.</p>`;
  const row = (scan.ranked ?? []).find((r) => String(r.symbol || "").toUpperCase().startsWith(tv.symbol));
  const when = scan.scanned_at ? new Date(scan.scanned_at).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : "—";
  if (!row) return `<p class="small"><strong>No opportunity for ${esc(symbolLabel())}</strong></p><p class="muted small">No setup met Johanna's rules at the last analysis (${esc(when)}). "No trade" is a normal outcome.</p>`;
  return `<dl class="tw-facts"><div><dt>Outcome</dt><dd>${esc(outcomeText(row.state || row.classification))}</dd></div><div><dt>Direction</dt><dd>${esc(row.direction ?? "—")}</dd></div><div><dt>Strategy</dt><dd>${esc(row.strategy_id ? strategyText(row.strategy_id) : "—")}</dd></div><div><dt>Reward : risk</dt><dd>${row.net_reward_risk == null ? "—" : `${esc(Number(row.net_reward_risk).toFixed(1))} : 1`}</dd></div><div><dt>Risk check</dt><dd>${esc(riskText(row.re_status))}</dd></div></dl><p class="muted small">Analysed ${esc(when)} from Johanna's MT5 data, not from the chart. An opportunity is not a trade instruction.</p>`;
}

// The trader's active plan (Notebook), shown as a reminder only; it never fills the ticket.
function activePlan(plan) {
  if (!plan) return "";
  const p = plan.plan || {};
  const levels = [["Entry", p.entry], ["Stop", p.stop_loss], ["Target", p.take_profit]].filter(([, v]) => v != null).map(([k, v]) => `${k} ${esc(v)}`).join(" · ");
  return `<p class="tw-plan" id="tw-active-plan"><span class="tr-sub">Active plan</span><strong>${esc(plan.title)}</strong>${plan.symbol ? ` ${esc(plan.symbol)} ${esc(plan.direction ?? "")}` : ""}${levels ? `<small class="tr-sub">${levels}</small>` : ""}</p>`;
}

function sideTabs(data) {
  const tab = (id, label) => `<button type="button" role="tab" class="tw-tab${ticket.side_tab === id ? " active" : ""}" data-tw-side="${id}" aria-selected="${ticket.side_tab === id}" aria-controls="tw-side-${id}">${label}</button>`;
  return `<div class="tw-tabs" role="tablist" aria-label="Side panel">${tab("order", "Order")}${tab("johanna", "Johanna")}</div>
    <div class="tw-side-pane" id="tw-side-order" role="tabpanel" ${ticket.side_tab === "order" ? "" : "hidden"}>${activePlan(data.plan)}${panel("Order", "Manual · market execution", form())}<div id="ticket-validation-panel">${validationPanel()}</div></div>
    <div class="tw-side-pane" id="tw-side-johanna" role="tabpanel" ${ticket.side_tab === "johanna" ? "" : "hidden"}>${panel("Johanna's view", esc(symbolLabel()), `<div id="tw-analysis">${johannaView(data.scan)}</div>`)}</div>`;
}

function bottom(data) {
  const tab = (id, label) => `<button type="button" role="tab" class="tw-tab${ticket.bottom === id ? " active" : ""}" data-tw-tab="${id}" aria-selected="${ticket.bottom === id}" aria-controls="tw-bottom-${id}">${label}</button>`;
  const count = data.positions?.status === "available" ? ` <span class="tw-count">${data.positions.positions?.length ?? 0}</span>` : "";
  return `<section class="panel tw-bottom" id="tw-bottom"><div class="tw-tabs" role="tablist" aria-label="Positions and orders">${tab("positions", `Open positions${count}`)}${tab("orders", "Orders")}</div>
    <div id="tw-bottom-positions" role="tabpanel" ${ticket.bottom === "positions" ? "" : "hidden"}>${positionsTable(data.positions, { id: "tw-positions" })}</div>
    <div id="tw-bottom-orders" role="tabpanel" ${ticket.bottom === "orders" ? "" : "hidden"}>${ordersTable(data.orders, { id: "tw-orders" })}</div></section>`;
}

function render(data) {
  const status = data.status;
  ticket.permitted = status?.manual_execution?.permitted === true;
  return `<div class="tw" data-trading-workspace>
    ${toolbar()}
    <div class="tw-main">
      <div class="tw-chart-col">${tvChartMarkup()}</div>
      <aside class="tw-side" aria-label="Order ticket and risk">${verdictHero(data.overview, { id: "tw-verdict", compact: true })}${availability(status)}${sideTabs(data)}</aside>
    </div>
    ${bottom(data)}
  </div>`;
}

function chooseSymbol(root, id) {
  const info = TV_SYMBOLS.find((s) => s.id === id);
  if (!info) return;
  setTvChart({ symbol: id });
  ticket.symbol = info.broker;
  const select = root.querySelector("#ticket-symbol");
  if (select) select.value = info.broker;
  root.querySelectorAll("[data-tw-symbol]").forEach((b) => { b.classList.toggle("active", b.dataset.twSymbol === id); b.setAttribute("aria-pressed", String(b.dataset.twSymbol === id)); });
  const quote = root.querySelector("#tw-quote");
  if (quote) quote.innerHTML = brokerQuote();
  const analysis = root.querySelector("#tw-analysis");
  if (analysis) analysis.innerHTML = johannaView(page.scan);
  const meta = root.querySelector("#tw-side-johanna .panel-meta");
  if (meta) meta.textContent = info.label;
}

// ------------------------------------------------------------------ behaviour
function refreshValidation() {
  const host = document.querySelector("#ticket-validation-panel");
  if (host) host.innerHTML = validationPanel();
  const quote = document.querySelector("#ticket-quote");
  if (quote) quote.outerHTML = quoteBlock();
}

async function validate() {
  const seq = ++ticket.seq;
  ticket.error = "";
  if (!complete()) { ticket.view = null; refreshValidation(); return; }
  const result = await wsPost("/manual/validate", body());
  if (seq !== ticket.seq || state.page !== "order") return;
  if (!result.ok) { ticket.view = null; ticket.error = failure(result, "The order could not be checked."); }
  else ticket.view = result.payload;
  refreshValidation();
}

function schedule(delay = 400) {
  clearTimeout(ticket.timer);
  ticket.view = null;  // a changed order is never shown with an old verdict
  refreshValidation();
  ticket.timer = setTimeout(validate, delay);
}

function summary(view, confirmation) {
  const risk = view.risk || {};
  const order = confirmation.order || {};
  const account = risk.provenance?.account || {};
  const sizing = risk.sizing || {};
  const d = digits(view.symbol);
  const rows = [
    ["Account", [account.company, account.server, account.account_type].filter(Boolean).join(" · ") || "—"],
    ["Instrument", order.broker_symbol],
    ["Direction", String(order.side || "").toUpperCase()],
    ["Volume", `${order.volume} lots`],
    ["Expected entry", `${price(order.expected_price, d)} (market; up to ${order.deviation_points} points of slippage accepted)`],
    ["Stop-loss", price(order.stop_loss, d)],
    ["Take-profit", order.take_profit == null ? "None" : price(order.take_profit, d)],
    ["Estimated risk", `${num(sizing.final_loss ?? sizing.estimated_loss)} ${sizing.currency || "USC"}`],
    ["Estimated margin", (risk.margin?.mt5_calculator ?? risk.margin?.estimated) != null ? `${num(risk.margin.mt5_calculator ?? risk.margin.estimated)} ${sizing.currency || "USC"}` : "—"],
    ["Costs", sizing.estimated_costs != null ? `${num(sizing.estimated_costs)} ${sizing.currency || "USC"} (spread included in the entry price)` : "—"],
    ["Risk Engine", STATUS_WORDS[risk.status]?.[0] || risk.status],
    ["Confirmation valid until", confirmation.expires_at_utc],
  ];
  const blockers = view.submission_blockers || [];
  return `<p class="dialog-copy">This is exactly what would be sent to the broker. Johanna checks it again the moment you confirm; if anything has changed you will be asked to review it again.</p>
    <dl class="ticket-figures">${rows.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>
    ${blockers.length ? `<div class="ticket-blocking"><strong>This order cannot be sent now:</strong><ul>${blockers.map((b) => `<li>${esc(b.message)}</li>`).join("")}</ul></div>` : ""}`;
}

const OUTCOME_TEXT = {
  FILLED: ["The broker confirmed the order.", "ok"],
  PARTIALLY_FILLED: ["The broker filled part of the order.", "warn"],
  REJECTED_BY_BROKER: ["The broker rejected the order.", "bad"],
  NOT_SENT: ["The order was not sent.", "warn"],
  UNCERTAIN: ["Johanna could not confirm the result. It will not resend the order.", "bad"],
  DUPLICATE: ["This order was already submitted; it was not sent again.", "warn"],
};

async function review() {
  if (ticket.busy) return;
  ticket.busy = true;
  const result = await wsPost("/manual/confirm", body());
  ticket.busy = false;
  if (!result.ok) {
    ticket.view = result.payload?.detail || ticket.view;
    ticket.error = result.payload?.detail ? "" : failure(result, "The order could not be confirmed.");
    refreshValidation();
    toast(result.payload?.message || "The order could not be confirmed.", { tone: "warn" });
    return;
  }
  const view = result.payload;
  const confirmation = view.confirmation;
  const canSend = !(view.submission_blockers || []).length;
  openDialog({
    title: `Confirm ${String(confirmation.order?.side || "").toUpperCase()} ${confirmation.order?.volume} lots ${confirmation.order?.broker_symbol}`,
    body: summary(view, confirmation),
    wide: true,
    actions: canSend
      ? [["cancel", "Cancel", "button ghost-button"], ["send", "Confirm and send this order", `button primary ticket-review ${ticket.side}`]]
      : [["cancel", "Close", "button"]],
    onAction: async (action, dialog, button) => {
      if (action !== "send") { closeDialog(); return; }
      button.disabled = true;  // one click, one submission (the server enforces it too)
      const sent = await wsPost("/manual/submit", { token: confirmation.token, confirm: true });
      closeDialog();
      if (!sent.ok) {
        toast(sent.payload?.message || "The order was not sent.", { tone: "warn" });
        if (sent.payload?.detail) { ticket.view = sent.payload.detail; refreshValidation(); }
        return;
      }
      const [text, tone] = OUTCOME_TEXT[sent.payload.outcome] || [sent.payload.outcome, "warn"];
      toast(`${text} ${(sent.payload.reasons || []).join(" ")}`.trim(), { tone, timeout: 9000 });
      schedule(0);
    },
  });
}

function bind(root) {
  root.querySelector("#ticket-form")?.addEventListener("input", (event) => {
    const name = event.target.name;
    if (!name) return;
    ticket[name] = event.target.value;
    if (name === "symbol") { const id = brokerToChart(event.target.value); if (id) chooseSymbol(root, id); }
    schedule();
  });
  mountTvChart(root);
  root.addEventListener("click", (event) => {
    const sym = event.target.closest("[data-tw-symbol]");
    if (sym) { chooseSymbol(root, sym.dataset.twSymbol); schedule(0); return; }
    const tf = event.target.closest("[data-tw-tf]");
    if (tf) {
      setTvChart({ timeframe: tf.dataset.twTf });
      root.querySelectorAll("[data-tw-tf]").forEach((b) => { b.classList.toggle("active", b === tf); b.setAttribute("aria-pressed", String(b === tf)); });
      return;
    }
    const tabs = event.target.closest("[data-tw-tab], [data-tw-side]");
    if (tabs) {
      const bottomTab = tabs.dataset.twTab !== undefined;
      const [attr, key, prefix] = bottomTab ? ["data-tw-tab", "bottom", "tw-bottom-"] : ["data-tw-side", "side_tab", "tw-side-"];
      const value = tabs.getAttribute(attr);
      ticket[key] = value;
      root.querySelectorAll(`[${attr}]`).forEach((b) => {
        const on = b.getAttribute(attr) === value;
        b.classList.toggle("active", on);
        b.setAttribute("aria-selected", String(on));
        const pane = root.querySelector(`#${prefix}${b.getAttribute(attr)}`);
        if (pane) pane.hidden = !on;
      });
      return;
    }
    const side = event.target.closest("[data-ticket-side]");
    if (side) {
      ticket.side = side.dataset.ticketSide;
      root.querySelectorAll("[data-ticket-side]").forEach((b) => {
        b.classList.toggle("active", b === side);
        b.setAttribute("aria-pressed", String(b === side));
      });
      schedule(0);
      return;
    }
    const use = event.target.closest("[data-ticket-use-volume]");
    if (use) {
      ticket.volume = use.dataset.ticketUseVolume;
      const input = root.querySelector("#ticket-volume");
      if (input) input.value = ticket.volume;
      schedule(0);
      return;
    }
    if (event.target.closest("[data-ticket-review]")) review();
  });
  clearInterval(ticket.poll);
  ticket.poll = setInterval(() => {
    if (state.page !== "order") { clearInterval(ticket.poll); return; }
    if (complete() && !document.querySelector(".j-dialog")) validate();
    else refreshValidation();
  }, REVALIDATE_MS);
  if (complete()) validate();
}

const settle = (result) => (result.ok ? result.payload : { __error: result.payload?.message || "unavailable" });
registerWorkspacePage("order", {
  title: "Trading",
  subtitle: "Chart, order ticket and risk in one place. Every order is checked by the Risk Engine.",
  load: async () => {
    const [result, overview, positions, orders, scan, plan] = await Promise.all([
      wsGet("/manual/status"), wsGet("/risk/overview"), wsGet("/risk/positions"), wsGet("/manual/orders"), wsGet("/control/scan"), wsGet("/journal/active-plan"),
    ]);
    if (!result.ok) throw new Error(failure(result, "Manual trading status is unavailable."));
    page.scan = scan.ok ? scan.payload?.scan ?? null : { __error: scan.payload?.message || "unavailable" };
    return { status: result.payload, overview: settle(overview), positions: settle(positions), orders: settle(orders), scan: page.scan, plan: plan.ok ? plan.payload?.plan ?? null : null };
  },
  render,
  after: (root) => bind(root),
});

export const ticketState = () => ({ ...ticket, timer: undefined, poll: undefined });
