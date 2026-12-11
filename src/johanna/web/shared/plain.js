// Trader-facing vocabulary (trader-first redesign, 2026-12-09). Engine codes are translated into
// plain trading language here, in one place, so trader screens never show reason codes, pipeline
// stages or contract names. Administrator screens keep the technical terms.
//
// Rules: a translation may simplify, never upgrade -- an unknown code reads as "unavailable", a
// research finding is never called an opportunity, and nothing is described as approved or
// executable unless the backend says so.

const OUTCOME = {
  NO_TRADE: "No trade",
  TRADE_CANDIDATE: "Possible setup",
  REVIEW_MANUAL: "Ready for your review",
  WAIT: "Waiting",
  NO_ACTION: "No action",
  BLOCKED: "Blocked by risk protection",
  CYCLE_INCOMPLETE: "Analysis incomplete",
};

const RISK = {
  APPROVED: "Passed risk checks",
  REJECTED: "Blocked by risk protection",
  UNVERIFIED: "Risk check incomplete",
  NOT_EVALUATED: "Not checked yet",
  INSUFFICIENT_DATA: "Risk check incomplete",
};

const PLAN = {
  PENDING_APPROVAL: "Waiting for approval",
  EXECUTION_REFUSED: "Not sent (execution unavailable)",
  BLOCKED: "Blocked by risk protection",
  REJECTED: "Rejected",
  WITHDRAWN: "Withdrawn",
  EXPIRED: "Expired",
};

const MODE = { MANUAL: "Manual", ASSISTED: "Assisted", AUTONOMOUS: "Autonomous" };

const titleCase = (code) => String(code ?? "").toLowerCase().replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase());

export const outcomeText = (code) => OUTCOME[code] ?? (code ? titleCase(code) : "Not available");
export const riskText = (code) => RISK[code] ?? (code ? "Risk check incomplete" : "Not checked yet");
export const planText = (code) => PLAN[code] ?? titleCase(code);
export const modeText = (code) => MODE[code] ?? "Not available";
export const directionText = (code) => (code === "BUY" || code === "LONG" ? "Buy" : code === "SELL" || code === "SHORT" ? "Sell" : "—");

// Strategy families by their trading names (the internal ids stay on administrator screens).
const STRATEGY = {
  trend_continuation: "Trend continuation",
  breakout_retest: "Breakout and retest",
  range_reversal: "Range reversal",
  liquidity_sweep: "Liquidity sweep",
  TC2: "Trend continuation",
  BR1: "Breakout and retest",
  RR3: "Range reversal",
  LS1: "Liquidity sweep",
};
export const strategyText = (id) => STRATEGY[id] ?? (id ? titleCase(id) : "");

// Engine reasons are written for engineers ("T5 analysis status 'rejected'", "rule R1",
// "unexpected_candle_in_closure"). For a trader the honest summary is the category.
const REASON_RULES = [
  [/closure|closed market|weekend|holiday/i, "The market is closed or was closed for part of this period."],
  [/stale|fresh|recency|age|out of date|no recent/i, "Market data is not recent enough to analyse."],
  [/missing|unavailable|no data|no bars|insufficient (bars|data)|not enough/i, "Market data is temporarily unavailable."],
  [/cost|commission|slippage|swap/i, "Trading costs are not yet confirmed, so no position size can be set."],
  [/spread/i, "The spread is too wide right now."],
  [/calendar|news|event/i, "A major economic event is close."],
  [/daily risk|daily limit|allowance/i, "Today's risk allowance is used up."],
  [/exposure|correlat/i, "Too much risk is already concentrated in the same currency."],
  [/reward|r:r|risk.?reward|target/i, "The potential reward is too small for the risk."],
  [/research|timeframe|eligib/i, "This timeframe is used for context only, not for trading decisions."],
  [/conflict|disagree/i, "The market analysis is mixed, with no clear direction."],
  [/no setup|no strategy|not qualify|did not qualify|no candidate/i, "No trading setup meets Johanna's rules right now."],
];

export function reasonText(reason) {
  const text = String(reason ?? "").trim();
  if (!text) return "No trading setup meets Johanna's rules right now.";
  for (const [pattern, plain] of REASON_RULES) if (pattern.test(text)) return plain;
  return "Johanna could not complete the analysis for this market.";
}

// Distinct plain reasons, in order, at most `limit`.
export function reasonsText(reasons, limit = 3) {
  const out = [];
  for (const reason of reasons ?? []) {
    const plain = reasonText(reason);
    if (!out.includes(plain)) out.push(plain);
    if (out.length >= limit) break;
  }
  return out;
}

// Matches anything that must never reach a trader first view (used by tests and a dev guard).
export const ENGINEERING_PATTERN = /\b(T[0-6]|R[0-9]|P6\.\w+|Phase \d|schema v?\d|fingerprint|HMAC|COST_?TERMS|scheduler|coordinator|shadow|PROVISIONAL_UNVALIDATED|[A-Z]{2,}(?:_[A-Z0-9]+)+)\b/;
