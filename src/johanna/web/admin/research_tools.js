// Admin -> Research -> Models & Replay: the honest status of research tooling. Nothing here runs
// a replay, trains a model or changes a decision: these capabilities are command-line or
// specification-only in this version, and the page says exactly that.
import { esc, pageHeading } from "../shared/format.js";
import { svgIcon } from "../shared/ui.js";

const TOOLS = [
  {
    glyph: "chart",
    title: "Historical replay",
    availability: ["implemented", "Command line only"],
    copy: "Deterministic replay of the four strategies and the Risk Engine over registered historical datasets. Every run must be registered first; an out-of-sample period can be claimed once.",
    facts: [["Entry point", "scripts/run_replay.py"], ["Registry", "Outside the application data directory"], ["From this screen", "Not runnable"]],
  },
  {
    glyph: "agent",
    title: "Meta-model (machine learning)",
    availability: ["planned", "Specification only"],
    copy: "A research specification exists for a model that would rank candidate decisions. No model has been trained, evaluated, deployed or activated, and no decision uses one.",
    facts: [["Status", "Not trained"], ["Influence on decisions", "None"], ["Specification", "docs/research (Phase 6)"]],
  },
  {
    glyph: "database",
    title: "Transaction-cost evidence",
    availability: ["inactive", "Evidence collection is manual"],
    copy: "Cost evidence is reviewed on Costs & Evidence. Production cost terms are not populated, so risk proposals carry no actionable volume until they are approved.",
    facts: [["Production cost terms", "Not populated"], ["Review", "Costs & Evidence"]],
  },
];

export function researchToolsPage() {
  return `${pageHeading("Models & Replay", "Research tooling status: nothing on this page runs or activates anything")}
    <div class="dash-grid three">${TOOLS.map((t) => `<section class="panel tool-card"><div class="panel-head"><span class="panel-title">${svgIcon(t.glyph)} ${esc(t.title)}</span><span class="availability ${t.availability[0]}">${esc(t.availability[1])}</span></div>
      <p class="panel-copy">${esc(t.copy)}</p>
      <div class="info-list">${t.facts.map(([label, value]) => `<div class="info-row"><span>${esc(label)}</span><strong>${esc(value)}</strong></div>`).join("")}</div>
      ${t.title === "Transaction-cost evidence" ? '<div class="panel-foot"><button class="text-link" type="button" data-page="evidence">Open Costs &amp; Evidence</button></div>' : ""}</section>`).join("")}</div>`;
}
