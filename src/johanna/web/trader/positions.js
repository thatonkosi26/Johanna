// Trader -> Positions (trader-first redesign, 2026-12-09): the trader's open positions from the
// trade journal, in plain words, with one honest line about broker synchronisation. Broker
// monitoring and reconciliation exist in the backend but are not activated, so positions are not
// read from the broker; their technical state stays available under "Broker synchronisation"
// (open by default for administrators).
import { state } from "../shared/state.js";
import { esc, pageHeading, setInner } from "../shared/format.js";
import { inactivePanel } from "../shared/components.js";
import { isAdmin } from "../shared/session.js";
import { monitoringValue, opsViews } from "../admin/control.js";
import { directionText } from "../shared/plain.js";
import { discipline, loadDiscipline, ordersTable, positionsTable } from "../shared/discipline.js";

// Broker positions and Johanna orders (minimalist redesign, 2026-12-10): read once per page open.
export async function loadPositionsLive() {
  await loadDiscipline({ positions: true, orders: true });
  renderPositions();
}

function openPositions() {
  const list = state.trades.list?.trades;
  if (!Array.isArray(list)) {
    return state.trades.error
      ? `<p class="muted">Your trade journal is not available right now: ${esc(state.trades.error.message || "the request failed")}.</p>`
      : `<p class="muted">Reading your positions…</p>`;
  }
  const open = list.filter((t) => t.status === "OPEN" || t.status === "PARTIALLY_CLOSED");
  if (!open.length) return `<div class="home-empty"><strong>No open positions</strong><p>Open positions appear here with their stop-loss and take-profit. Closed trades come into your journal from MetaTrader 5, where you add notes, tags and screenshots.</p><p>${isAdmin() ? '<button class="text-link" type="button" data-page="history">Record a trade</button>' : '<button class="text-link" type="button" data-page="broker-journal">Open your journal</button>'}</p></div>`;
  return `<div class="table-scroll"><table class="data-table" id="positions-open"><thead><tr><th scope="col">Market</th><th scope="col">Direction</th><th scope="col" class="num">Volume</th><th scope="col" class="num">Entry</th><th scope="col" class="num">Stop-loss</th><th scope="col" class="num">Take-profit</th><th scope="col" class="num">Open result</th><th scope="col">Status</th></tr></thead><tbody>${open.map((t) => {
    const acc = t.accounting ?? {};
    const unreal = acc.unrealised?.value;
    return `<tr><td>${esc(t.symbol)}</td><td>${esc(directionText(t.direction))}</td><td class="num">${esc(acc.open_volume ?? "—")}</td><td class="num">${esc(acc.open_average_entry_price ?? "—")}</td><td class="num">${esc(t.protection?.stop_loss ?? "—")}</td><td class="num">${esc(t.protection?.take_profit ?? "—")}</td><td class="num" title="${esc(acc.unrealised?.status ?? "")}">${unreal == null ? '<span class="muted">—</span>' : `${esc(Number(unreal).toFixed(2))} ${esc(acc.currency ?? "")}`}</td><td>${t.status === "PARTIALLY_CLOSED" ? "Partly closed" : "Open"}</td></tr>`;
  }).join("")}</tbody></table></div>`;
}

function positionsContent() {
  const monitoring = monitoringValue();
  const syncLine = monitoring === "ACTIVE"
    ? "Broker monitoring is reported active by the backend."
    : "Positions come from your trade journal. Johanna does not yet read positions from your broker, so check MetaTrader 5 for the authoritative view.";
  return `<section class="panel" id="positions-broker"><div class="panel-head"><h2 class="panel-title">At your broker</h2><span class="panel-meta">Read from MT5</span></div><div class="home-card-body">${positionsTable(discipline.positions, { id: "positions-broker-table" })}</div></section>
    <section class="panel" id="positions-orders"><div class="panel-head"><h2 class="panel-title">Orders placed through Johanna</h2><button class="text-link" type="button" data-page="order">Trading</button></div><div class="home-card-body">${ordersTable(discipline.orders, { id: "positions-orders-table", admin: isAdmin() })}</div></section>
    <details class="disclosure" id="positions-journal-disclosure"><summary>Trade journal records</summary>
    <section class="panel" id="positions-journal"><div class="panel-head"><h2 class="panel-title">Open positions in your journal</h2><button class="text-link" type="button" data-page="history">Trade journal</button></div><div class="home-card-body">${openPositions()}<p class="muted small">${esc(syncLine)}</p></div></section></details>
    <details class="disclosure" ${isAdmin() ? "open" : ""}><summary>Broker synchronisation</summary>
    ${inactivePanel("Broker monitoring", monitoring,
      monitoring === "ACTIVE"
        ? "Johanna reports that it is watching the broker account."
        : "Monitoring is inactive: no broker observation is taken and open positions are not synchronised. Reconciliation results, candidate matches and discrepancies will appear here only after monitoring is separately approved and activated.",
      "positions-monitoring")}
    ${inactivePanel("User-confirmed trade links", "INACTIVE", "The link confirmation endpoint is not activated. A candidate match is never treated as a confirmed link and nothing is linked automatically.", "positions-links")}
    </details>`;
}

export function positionsPage() {
  return `${pageHeading("Positions", "Open positions with their protection, and every order placed through Johanna")}<div id="positions-content">${positionsContent()}</div>`;
}

export function renderPositions() {
  if (state.page === "positions") setInner(document.querySelector("#positions-content"), positionsContent());
}
opsViews.positions = renderPositions;
document.addEventListener("johanna:trades-loaded", renderPositions);
