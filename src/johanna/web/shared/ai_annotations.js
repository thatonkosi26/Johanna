// Contextual AI assessments (Gemini Trading Intelligence) shown beside Johanna's own records:
// Trading opportunities, the Decision Log detail and the Trade History detail. Read-only and
// labelled as shadow-only, advisory annotations: they never change a candidate, a decision, a
// trade or the Risk Engine's result, and an absent assessment is never a positive signal.
// Matching is by symbol and time window (the scan opportunity id is not part of the decision
// or journal records); the window used is always stated next to the results.
import { esc } from "./format.js";
import { chip, list, when, wsGet } from "./workspace.js";
import { isAdmin } from "./session.js";

export const CLASS_TONE = { SUPPORTIVE: "good", NEUTRAL: "", CAUTION: "warn", INSUFFICIENT_EVIDENCE: "warn" };

export function assessmentMarkup(a) {
  if (!a) return "";
  if (a.status !== "VALID") {
    return `<div class="ai-note"><span class="ws-chip">AI ${esc(a.status.replaceAll("_", " ").toLowerCase())}</span> <span class="small muted">${esc(a.validation?.reason || "")}</span></div>`;
  }
  const x = a.assessment || {};
  return `<div class="ai-note" data-ai-assessment="${esc(a.id)}">
    <div class="ai-note-head"><span class="ws-chip ai">Gemini · shadow-only</span>${chip(a.classification.replaceAll("_", " "), CLASS_TONE[a.classification])}<span class="small muted">${when(a.created_at)} · ${esc(a.model || "")} · ${esc(a.prompt_version)}</span></div>
    <p>${esc(x.explanation)}</p>
    <div class="grid-two"><div><strong class="small">Supporting</strong>${list(x.supporting_evidence)}</div><div><strong class="small">Contradicting</strong>${list(x.contradicting_evidence)}</div></div>
    ${x.uncertainties?.length ? `<strong class="small">Uncertain or missing</strong>${list(x.uncertainties)}` : ""}
    ${x.confidence ? `<p class="small muted">Model self-assessment: ${esc(x.confidence.label)} (not a calibrated probability)</p>` : ""}
    <p class="small muted">${esc(a.classification_note || "")} ${esc(a.advisory)}</p></div>`;
}

const cache = new Map();

function sectionBody(entry, note) {
  if (!entry || entry.loading) return '<p class="small muted">Reading recorded AI assessments…</p>';
  if (entry.error) return `<p class="small muted">AI assessments could not be read: ${esc(entry.error)}</p>`;
  if (!entry.items.length) {
    return isAdmin()
      ? `<p class="small muted">No contextual AI assessment was recorded ${esc(note)}. Absence of an assessment is not a positive signal.</p>`
      : `<p class="small muted">No AI notes yet (${esc(note)}). Johanna's checks never depend on them, and no note is not a good sign.</p>`;
  }
  return `<p class="small muted">Recorded ${esc(note)}.</p>${entry.items.map(assessmentMarkup).join("")}`;
}

function paint(key, note) {
  const host = document.querySelector(`[data-ai-annotations="${CSS.escape(key)}"] .ai-annotations-body`);
  if (host) host.innerHTML = sectionBody(cache.get(key), note);
}

// Markup for a lazily loaded section. `query`: { symbols: [..], since, until, limit } (ISO times).
// The request is made once per key (per page load) and painted into the section when it answers.
export function aiAnnotationsSection(key, query, note) {
  const symbols = [...new Set((query.symbols || []).filter(Boolean))].slice(0, 4);
  if (!cache.has(key)) {
    cache.set(key, { loading: true });
    const params = new URLSearchParams();
    if (symbols.length) params.set("symbols", symbols.join(","));
    if (query.since) params.set("since", query.since);
    if (query.until) params.set("until", query.until);
    if (query.limit) params.set("limit", String(query.limit));
    wsGet(`/ai/assessments?${params}`).then((result) => {
      cache.set(key, result.ok
        ? { items: result.payload.assessments || [] }
        : { error: result.payload?.message || "the request failed" });
      paint(key, note);
    });
  }
  return `<section class="panel ai-annotations" data-ai-annotations="${esc(key)}"><div class="panel-head"><span class="panel-title">${isAdmin() ? "Contextual AI assessments" : "AI notes"}</span><span class="panel-meta">${chip(isAdmin() ? "SHADOW · ADVISORY" : "Advisory only", "ai")}</span></div><div class="ai-annotations-body">${sectionBody(cache.get(key), note)}</div></section>`;
}
