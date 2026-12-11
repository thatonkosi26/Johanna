// Public landing page (first visit). Describes only what this version does, labelled honestly:
// Implemented, Inactive or Planned. No testimonials, statistics, broker claims or performance
// promises; the preview is labelled as an illustration and shows no market data.
import { esc } from "../shared/format.js";
import { svgIcon } from "../shared/ui.js";

const brand = `<a class="brand-lockup" href="#home" aria-label="Johanna home"><span class="brand-glyph">${svgIcon("markets")}</span><span class="brand-words"><strong>Johanna</strong><small>Trading intelligence</small></span></a>`;

const CAPABILITIES = [
  {
    id: "analysis", glyph: "chart", title: "Market analysis", availability: ["implemented", "Implemented"],
    copy: "Market state, structure, volatility and session context for each instrument on M15, H1, H4 and D1, computed from closed candles.",
    points: ["Live MT5 quotes and candles, with freshness shown on every value", "Analysis overlay drawn on the chart", "Missing or stale data is reported, never filled in"],
  },
  {
    id: "strategies", glyph: "layers", title: "Four strategies", availability: ["implemented", "Implemented"],
    copy: "Trend Continuation, Breakout and Retest, Range Reversal and Liquidity Sweep are evaluated side by side and coordinated into one assessment.",
    points: ["Each strategy states why it qualified or not", "Conflicting strategies resolve to NO_TRADE", "Parameters are provisional research values"],
  },
  {
    id: "risk", glyph: "guardrails", title: "Risk Engine", availability: ["implemented", "Implemented"],
    copy: "Every candidate passes sizing, daily-limit, exposure and reward-to-risk checks. The engine fails closed when anything cannot be verified.",
    points: ["Risk per trade and daily limits enforced", "Currency and correlated exposure checked", "Without established transaction costs, no actionable volume is proposed"],
  },
  {
    id: "journal", glyph: "journal", title: "Decision journal", availability: ["implemented", "Implemented"],
    copy: "Analysis, risk and eligibility outcomes are recorded for each decision, next to your manual records of trades executed in MT5.",
    points: ["Analysis, risk, eligibility and execution kept separate", "Manual trade logbook with fills and costs", "Performance computed only from recorded results"],
  },
  {
    id: "execution", glyph: "pause", title: "Order execution", availability: ["inactive", "Disabled"],
    copy: "Johanna does not place, modify or close orders. You remain the decision-maker and act in MT5 yourself.",
    points: ["No order is sent by the application", "Autonomous operation is not available", "Shown here so the boundary is explicit"],
  },
  {
    id: "models", glyph: "agent", title: "Meta-model", availability: ["planned", "Planned research"],
    copy: "A machine-learning ranking of candidates exists only as a research specification. No model is trained or used.",
    points: ["No decision depends on a model", "Any future model would be evaluated out of sample first"],
  },
];

function explorer(selected = "analysis") {
  const current = CAPABILITIES.find((c) => c.id === selected) ?? CAPABILITIES[0];
  return `<div class="lp-tabs" role="tablist" aria-label="Capabilities">${CAPABILITIES.map((c) => `<button class="lp-tab" type="button" role="tab" id="lp-tab-${c.id}" aria-controls="lp-panel" aria-selected="${c.id === current.id}" tabindex="${c.id === current.id ? 0 : -1}" data-capability="${c.id}">${svgIcon(c.glyph)}<span>${esc(c.title)}</span></button>`).join("")}</div>
    <div class="lp-panel" id="lp-panel" role="tabpanel" aria-labelledby="lp-tab-${current.id}">
      <span class="availability ${current.availability[0]}">${esc(current.availability[1])}</span>
      <h3>${esc(current.title)}</h3><p class="lp-lead">${esc(current.copy)}</p>
      <ul>${current.points.map((p) => `<li>${esc(p)}</li>`).join("")}</ul>
    </div>`;
}

const preview = `<div class="lp-preview" role="img" aria-label="Illustration of the Johanna workspace (no real data)">
    <span class="lp-preview-label">Illustration</span>
    <div class="lp-mock-top"><i></i><i></i><i></i></div>
    <div class="lp-mock-grid">
      <div class="lp-mock-card"><small>Market data</small><div class="lp-mock-bar lime w70"></div></div>
      <div class="lp-mock-card"><small>Analysis</small><div class="lp-mock-bar w55"></div></div>
      <div class="lp-mock-card"><small>Execution</small><div class="lp-mock-bar w30"></div></div>
      <div class="lp-mock-card lp-mock-chart"><small>Chart</small><svg viewBox="0 0 300 120" preserveAspectRatio="none" aria-hidden="true"><path d="M0 95 C30 92 32 70 62 76 S100 98 128 64 S170 60 196 78 S236 96 262 50 S288 40 300 26" fill="none" stroke="#a3f000" stroke-width="2"/></svg></div>
      <div class="lp-mock-card"><small>Risk</small><div class="lp-mock-bar lime w40"></div><div class="lp-mock-bar w80"></div></div>
    </div>
    <div class="lp-mock-navbar" aria-hidden="true"><i class="on"></i><i></i><i></i><i></i><i></i><i></i></div>
    <div class="lp-callout c1">${svgIcon("guardrails")}<span>NO_TRADE is a valid outcome</span></div>
    <div class="lp-callout c2">${svgIcon("pause")}<span>Execution disabled</span></div>
  </div>`;

export function landingPage() {
  return `<div class="lp">
    <header class="lp-nav">${brand}
      <nav class="lp-links" aria-label="Page sections"><a href="#home" data-scroll="lp-capabilities">Capabilities</a><a href="#home" data-scroll="lp-how">How it works</a><a href="#home" data-scroll="lp-safety">Safety</a></nav>
      <div class="lp-actions"><a class="pill-button primary" href="#signin">Sign in ${svgIcon("arrowRight")}</a></div>
    </header>
    <main id="main-content" tabindex="-1">
      <section class="lp-section lp-hero">
        <div class="lp-hero-copy">
          <span class="eyebrow-pill">Desktop trading intelligence</span>
          <h1 class="two-tone">Understand the market.<br><em>Decide with evidence.</em></h1>
          <p class="lp-lead">Johanna analyses currency markets with four strategies and a fail-closed Risk Engine, records every decision and leaves every trade to you.</p>
          <div class="lp-cta-row"><a class="pill-button primary" href="#signin">Sign in ${svgIcon("arrowRight")}</a><a class="pill-button" href="#home" data-scroll="lp-capabilities">See what it does</a></div>
          <p class="lp-reassure">Runs locally on your computer. Order execution is disabled.</p>
        </div>
        ${preview}
      </section>
      <section class="lp-section lp-tight"><div class="lp-triplet">
        <div><span class="icon-tile">${svgIcon("chart")}</span><strong>Context first</strong><p>Every value shows where it came from and how fresh it is.</p></div>
        <div><span class="icon-tile">${svgIcon("guardrails")}</span><strong>Risk before opportunity</strong><p>A candidate is never a trade until risk checks pass.</p></div>
        <div><span class="icon-tile">${svgIcon("journal")}</span><strong>Everything recorded</strong><p>Decisions, account changes and sign-ins are journaled.</p></div>
      </div></section>
      <section class="lp-section reveal" id="lp-problem">
        <div class="lp-head"><span class="eyebrow-pill">Why Johanna</span><h2>Discretionary trading fails <em>quietly.</em></h2><p>Decisions get made on stale data, half-remembered rules and position sizes picked under pressure. Johanna makes each of those visible.</p></div>
        <div class="lp-cards">
          <article class="lp-card"><span class="icon-tile">${svgIcon("clock")}</span><h3>Stale information</h3><p>Prices and analyses carry their age. Anything too old is marked and not used for a decision.</p></article>
          <article class="lp-card"><span class="icon-tile">${svgIcon("layers")}</span><h3>Inconsistent rules</h3><p>The same four strategies are applied the same way every time, with the reasons written down.</p></article>
          <article class="lp-card"><span class="icon-tile">${svgIcon("target")}</span><h3>Improvised sizing</h3><p>Position size follows from your stop-loss and the enforced risk limits, not from mood.</p></article>
          <article class="lp-card"><span class="icon-tile">${svgIcon("file")}</span><h3>No record</h3><p>Every evaluation, including NO_TRADE, is kept, so you can review what happened and why.</p></article>
        </div>
      </section>
      <section class="lp-section reveal" id="lp-capabilities">
        <div class="lp-head"><span class="eyebrow-pill">Capabilities</span><h2>What this version <em>actually does.</em></h2><p>Each capability is labelled: implemented, disabled, or planned research.</p></div>
        <div class="lp-explorer" id="lp-explorer">${explorer()}</div>
      </section>
      <section class="lp-section reveal" id="lp-how">
        <div class="lp-head"><span class="eyebrow-pill">How it works</span><h2>From market data to <em>your decision.</em></h2></div>
        <div class="lp-steps">
          <div class="lp-step"><h3>Read the market</h3><p>Live quotes and closed candles from your MT5 terminal, with freshness checks.</p></div>
          <div class="lp-step"><h3>Evaluate</h3><p>Four strategies assess the setup; conflicts or missing evidence give NO_TRADE.</p></div>
          <div class="lp-step"><h3>Check risk</h3><p>The Risk Engine sizes the proposal and rejects anything that breaks a limit.</p></div>
          <div class="lp-step"><h3>You decide</h3><p>Review the proposal and act in MT5 yourself. Johanna records the outcome.</p></div>
        </div>
      </section>
      <section class="lp-section reveal">
        <div class="lp-compare">
          <div><h3>Trading on instinct</h3><ul>
            <li><span class="mark no">✕</span>Position size chosen in the moment</li>
            <li><span class="mark no">✕</span>Setups judged differently each day</li>
            <li><span class="mark no">✕</span>Stale prices mistaken for live ones</li>
            <li><span class="mark no">✕</span>No record of why a trade was taken</li></ul></div>
          <div class="with"><h3>With Johanna</h3><ul>
            <li><span class="mark yes">✓</span>Size derived from the stop-loss and enforced limits</li>
            <li><span class="mark yes">✓</span>The same four strategies, reasons stated</li>
            <li><span class="mark yes">✓</span>Every value shows its source and age</li>
            <li><span class="mark yes">✓</span>Each decision journaled, including NO_TRADE</li></ul></div>
        </div>
      </section>
      <section class="lp-section reveal" id="lp-safety">
        <div class="lp-head"><span class="eyebrow-pill">Safety by design</span><h2>Built to <em>refuse</em> rather than guess.</h2></div>
        <div class="lp-safety">
          <article class="lp-card"><span class="icon-tile">${svgIcon("pause")}</span><h3>No order execution</h3><p>The application has no path that sends an order to a broker.</p></article>
          <article class="lp-card"><span class="icon-tile">${svgIcon("guardrails")}</span><h3>Fail-closed checks</h3><p>Unverifiable data, unknown costs or broken limits lead to rejection, not approximation.</p></article>
          <article class="lp-card"><span class="icon-tile">${svgIcon("lock")}</span><h3>Local accounts</h3><p>Administrator-created accounts, server-side sessions and an append-only audit log on your computer.</p></article>
        </div>
      </section>
      <section class="lp-section reveal">
        <div class="lp-final"><h2>Open your workspace.</h2><p class="lp-lead">Sign in with the account your administrator created for you.</p><a class="pill-button primary" href="#signin">Sign in ${svgIcon("arrowRight")}</a></div>
      </section>
    </main>
    <footer class="lp-footer">
      <div>${brand}<p class="lp-footnote">Desktop trading intelligence for manual traders.</p></div>
      <div><h4>Product</h4><a href="#home" data-scroll="lp-capabilities">Capabilities</a><a href="#home" data-scroll="lp-how">How it works</a><a href="#home" data-scroll="lp-safety">Safety</a></div>
      <div><h4>Account</h4><a href="#signin">Sign in</a></div>
      <p class="risk-disclosure">Risk disclosure: trading foreign exchange and CFDs on margin carries a high level of risk and may not be suitable for every investor. You can lose more than your deposit. Johanna is research and decision-support software: it gives no investment advice, makes no promise of results and does not execute trades. Past or simulated results do not indicate future results.</p>
    </footer>
  </div>`;
}

// Capability tabs (roving tabindex; arrows move), section links and scroll reveal.
export function activateLanding(root) {
  const observer = "IntersectionObserver" in window
    ? new IntersectionObserver((entries) => entries.forEach((entry) => { if (entry.isIntersecting) { entry.target.classList.add("revealed"); observer.unobserve(entry.target); } }), { threshold: 0.12 })
    : null;
  root.querySelectorAll(".reveal").forEach((element) => (observer ? observer.observe(element) : element.classList.add("revealed")));
}

document.addEventListener("click", (event) => {
  const tab = event.target.closest("[data-capability]");
  if (tab) {
    const host = document.querySelector("#lp-explorer");
    host.innerHTML = explorer(tab.dataset.capability);
    host.querySelector(`[data-capability="${tab.dataset.capability}"]`)?.focus();
    return;
  }
  const scroll = event.target.closest("[data-scroll]");
  if (scroll) {
    event.preventDefault();
    const target = document.getElementById(scroll.dataset.scroll);
    target?.classList.add("revealed");
    target?.scrollIntoView({ behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
  }
});

document.addEventListener("keydown", (event) => {
  const tab = event.target.closest?.("[data-capability]");
  if (!tab || !["ArrowDown", "ArrowUp", "ArrowRight", "ArrowLeft", "Home", "End"].includes(event.key)) return;
  event.preventDefault();
  const ids = CAPABILITIES.map((c) => c.id);
  const index = ids.indexOf(tab.dataset.capability);
  const next = event.key === "Home" ? 0 : event.key === "End" ? ids.length - 1 : (index + (event.key === "ArrowDown" || event.key === "ArrowRight" ? 1 : -1) + ids.length) % ids.length;
  const host = document.querySelector("#lp-explorer");
  host.innerHTML = explorer(ids[next]);
  host.querySelector(`[data-capability="${ids[next]}"]`)?.focus();
});
