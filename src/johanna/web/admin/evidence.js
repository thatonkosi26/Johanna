// B7.2 Evidence & Costs. The CostTerms state comes from the readiness snapshot; the per-instrument
// cost-readiness view (GET /api/costs/readiness, which reads broker instruments from MT5) is
// planned for B7.3 and is deliberately not requested here. The production evidence registry
// stays NOT AVAILABLE for automatic recording; the owner records and approves trading costs in
// the M-7 section (cost_registry.js). The DQ-A workbench below writes to temporary journals only.
import { pageHeading, setInner } from "../shared/format.js";
import { costTermsValue, inactivePanel } from "../shared/components.js";
import { opsViews } from "./control.js";
import { workbenchSection } from "./cost_workbench.js";
import { loadCostRegistry, registrySection } from "./cost_registry.js";

function evidenceContent() {
  const costs = costTermsValue();
  const costText = costs === "NOT CONFIGURED"
    ? "Production cost terms are empty: commission, slippage and holding-period assumptions are not verified, so every risk proposal is UNVERIFIED on costs and produces no actionable volume. Unknown costs are never treated as zero."
    : costs === "CONFIGURED"
      ? "Cost terms are reported configured. Per-instrument verification, approval and expiry are shown in the cost-readiness view planned for B7.3."
      : "The CostTerms state has not been established yet.";
  return `${inactivePanel("Cost terms", costs, costText, "evidence-costs")}
    ${inactivePanel("Evidence registry", "NOT AVAILABLE", "Production evidence recording is inactive: nothing is written to the production journal or registry, nothing is recorded automatically and no production evidence is shown as verified. Trading costs are recorded and approved only by you, in the Trading costs section below. The workbench uses temporary journals only.", "evidence-registry")}`;
}

export function evidencePage() {
  // The owner's M-7 steps come first (2026-12-11). The registry and workbench sit outside #evidence-content so the readiness refresh never
  // rebuilds them; the registry reads its view once the markup is in place.
  setTimeout(loadCostRegistry, 0);
  return `${pageHeading("Costs & Evidence", "Cost verification and evidence records · nothing is approved unless you approve it")}${registrySection()}<div id="evidence-content">${evidenceContent()}</div>${workbenchSection()}`;
}

opsViews.evidence = () => setInner(document.querySelector("#evidence-content"), evidenceContent());
