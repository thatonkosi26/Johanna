// Runs inside the chart frame (/chart-frame, served under the other loopback host name, so a
// different origin from Johanna's), never in Johanna's own document. It loads TradingView's official Advanced Chart embed script with the server-built
// configuration and tells the parent page only one of: loading, ready, failed (with a short
// reason). No price or chart value is ever sent to Johanna: the chart is display only.
(function () {
  "use strict";
  const TIMEOUT_MS = 20000;
  const own = document.currentScript;
  const parentOrigin = own.dataset.parent;
  let settled = false;
  const tell = (state, reason) => {
    if (settled && state !== "ready") return;
    if (state !== "loading") settled = true;
    // Only to the exact Johanna origin the server validated; the parent checks origin and source.
    window.parent.postMessage({ source: "johanna-chart", state, reason: reason || null }, parentOrigin);
  };
  const fail = (reason) => { if (!settled) tell("failed", reason); };

  // Never run the widget outside Johanna's sandboxed frame (R-6): opened as a page of its own,
  // no sandbox would apply, so nothing is loaded.
  if (window.top === window.self) { document.getElementById("tv-container").textContent = "This chart is shown only inside Johanna."; return; }
  if (navigator.onLine === false) { fail("offline"); return; }
  let config;
  try {
    config = document.getElementById("tv-config").textContent;
    JSON.parse(config);
  } catch (error) {
    fail("configuration");
    return;
  }
  const container = document.getElementById("tv-container");
  tell("loading");

  // The official embed reads its JSON configuration from the script element's text.
  const script = document.createElement("script");
  script.src = own.dataset.script;
  script.async = true;
  script.textContent = config;
  script.addEventListener("error", () => fail("script"));
  container.appendChild(script);

  // Ready = the widget created its iframe and that iframe finished loading.
  const watch = (frame) => {
    frame.addEventListener("load", () => tell("ready"), { once: true });
    frame.addEventListener("error", () => fail("widget"), { once: true });
  };
  const observer = new MutationObserver(() => {
    const frame = container.querySelector("iframe");
    if (frame) { observer.disconnect(); watch(frame); }
  });
  observer.observe(container, { childList: true, subtree: true });
  window.addEventListener("offline", () => fail("offline"));
  document.addEventListener("securitypolicyviolation", (event) => {
    if (/tradingview/.test(String(event.blockedURI))) fail("blocked");
  });
  setTimeout(() => fail("timeout"), TIMEOUT_MS);
})();
