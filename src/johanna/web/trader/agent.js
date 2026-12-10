// Trader -> Johanna (trader-first redesign, 2026-12-09): what Johanna is doing, in plain words,
// exactly as the backend reports it. Johanna analyses, checks risk and records decisions; placing
// orders is not available in this version in any operating mode. Nothing on this page starts,
// stops or enables anything. The technical decision table lives in Administrator -> Decision Log.
import { state } from "../shared/state.js";
import { esc, pageHeading, setInner, stampSeconds } from "../shared/format.js";
import { marketStatus } from "../shared/status.js";
import { svgIcon } from "../shared/ui.js";
import { modeText } from "../shared/autonomy.js";
import { aiAnnotationsSection } from "../shared/ai_annotations.js";
import { outcomeText } from "../shared/plain.js";

function agentState() {
  const status = state.data?.status;
  const online = status?.state === "running";
  const market = marketStatus();
  if (!online) return ["offline", "Offline", "Johanna's service is not running. Start Johanna on this computer and try again."];
  if (market !== "LIVE") return ["waiting", "Waiting for market data", "Prices are not live, so Johanna cannot analyse the markets right now. Check that MetaTrader 5 is open and connected."];
  return ["observing", "Watching the markets", "Prices are live. Johanna analyses the supported markets and records every decision, including when there is no trade."];
}

const row = (label, value, note = "") => `<div class="info-row"><span>${esc(label)}</span><strong>${value}</strong>${note ? `<small class="row-note">${esc(note)}</small>` : ""}</div>`;

export function agentHero() {
  const [tone, title, copy] = agentState();
  const status = state.data?.status;
  return `<section class="panel agent-hero"><div class="agent-state" data-agent-state="${esc(tone)}"><span class="agent-orb ${esc(tone)}" aria-hidden="true">${svgIcon("agent")}</span>
      <div><small class="eyebrow">Johanna</small><h2>${esc(title)}</h2><p>${esc(copy)}</p></div></div>
    <div class="info-list agent-facts">
      ${row("Operating mode", `<span data-mode-value>${esc(modeText())}</span>`, "Change it from the mode control at the top of the screen.")}
      ${row("Placing trades", '<span class="status-pill off">Not available</span>', "In this version you place every trade yourself in MetaTrader 5.")}
      ${row("Market data", marketStatus() === "LIVE" ? "Live" : "Not live")}
      ${row("Service", status?.state === "running" ? (status?.health === "ok" ? "Running" : "Running with problems") : "Offline")}
    </div></section>`;
}

function howItWorks() {
  const steps = [
    ["database", "Reads the market", "Live prices and completed candles from MetaTrader 5"],
    ["chart", "Analyses", "Market conditions and four trading strategies"],
    ["guardrails", "Protects", "Position size and risk limits are checked before anything is suggested"],
    ["journal", "Records", "Every decision is kept, including “no trade”"],
    ["pause", "You decide", "You review and place the trade yourself"],
  ];
  return `<section class="panel"><div class="panel-head"><h2 class="panel-title">How Johanna decides</h2></div>
    <ol class="pipeline">${steps.map(([glyph, title, copy], index) => `<li class="${index === steps.length - 1 ? "disabled" : ""}"><span class="icon-tile">${svgIcon(glyph)}</span><div><strong>${esc(title)}</strong><small>${esc(copy)}</small></div></li>`).join("")}</ol>
    <p class="panel-note">"No trade" is a normal result: Johanna only suggests a setup when every rule and risk check agrees.</p></section>`;
}

function recentDecisions() {
  const data = state.overview.decisions;
  let body;
  if (!data) body = state.overview.decisionsError ? `<p class="muted">Recent decisions are not available right now.</p>` : `<p class="muted">Loading recent decisions…</p>`;
  else if (!data.decisions.length) body = `<div class="home-empty"><strong>No decisions yet</strong><p>Johanna records a decision each time it analyses a market.</p></div>`;
  else {
    body = `<ul class="decision-feed">${data.decisions.slice(0, 6).map((d) => `<li data-decision="${esc(d.id)}"><span class="decision-time">${esc(stampSeconds(d.last_seen_utc))}</span><strong>${esc(d.symbol)}</strong><span class="decision-outcome">${esc(outcomeText(d.analysis_outcome))}</span><span class="muted small">${esc(d.market_direction && d.market_direction !== "NONE" ? `Market leaning ${String(d.market_direction).toLowerCase()}` : "")}</span></li>`).join("")}</ul>`;
  }
  return `<section class="panel" id="agent-decisions-panel"><div class="panel-head"><h2 class="panel-title">Recent decisions</h2></div><div class="home-card-body">${body}</div></section>`;
}

export function agentPage() {
  return `${pageHeading("Johanna", "What Johanna is doing now, and how it decides")}
    <div id="agent-hero">${agentHero()}</div>
    <div class="dash-grid two">
      <div id="agent-decisions">${recentDecisions()}</div>
      ${howItWorks()}
    </div>
    ${aiAnnotationsSection(`agent:recent:${Math.floor(Date.now() / 60000)}`, { limit: 5 }, "most recently, for any instrument (the five newest)")}`;
}

document.addEventListener("johanna:decisions-loaded", () => {
  if (state.page !== "agent") return;
  setInner(document.querySelector("#agent-decisions"), recentDecisions());
  setInner(document.querySelector("#agent-hero"), agentHero());
});
