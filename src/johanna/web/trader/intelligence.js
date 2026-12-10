// Johanna Intelligence: the Johanna Assistant (Gemini, read-only, conversational) and the
// evidence explanations (deterministic, no AI). Both work in every operating mode. AI answers
// are labelled as AI-generated; deterministic explanations are labelled as such and are never
// presented as AI output. When the assistant is disabled or unavailable the input is disabled
// with the reason, and previous conversations remain readable.
import { esc } from "../shared/format.js";
import { isAdmin } from "../shared/session.js";
import { toast } from "../shared/ui.js";
import { chip, failure, list, panel, refreshWorkspacePage, registerWorkspacePage, when, wsGet, wsPost } from "../shared/workspace.js";

const chat = { conversationId: null, pending: false, explanation: null, failed: null };
// Starter questions: education and platform use only (the assistant is read-only).
const STARTERS = ["Why did Johanna not suggest a trade today?", "What is a stop-loss and how is it placed?", "How does Johanna decide how much to risk?", "What does the London session mean for EURUSD?"];

function messageMarkup(m) {
  const meta = m.meta || {};
  if (m.role === "user") return `<div class="msg user"><div class="bubble">${esc(m.content)}</div></div>`;
  const ai = meta.ai_generated === true;
  return `<div class="msg assistant${ai ? "" : " system"}"><div class="bubble">
      <div class="msg-label">${ai ? `${chip("AI-generated", "ai")} <span class="small muted">${esc(meta.model || "")} · verify before acting</span>` : chip(meta.status ? meta.status.replaceAll("_", " ") : "Notice", "warn")}</div>
      <p class="msg-text">${esc(m.content).replaceAll("\n", "<br>")}</p>
      ${meta.references?.length ? `<p class="small muted">Based on: ${esc(meta.references.join(", "))}</p>` : ""}
      ${meta.unavailable?.length ? `<p class="small muted">Could not retrieve: ${esc(meta.unavailable.join("; "))}</p>` : ""}
      ${ai ? `<button class="ghost-button small" type="button" data-copy-text="${esc(m.content)}">Copy</button>` : ""}
    </div></div>`;
}

function explanationMarkup(x) {
  if (!x) return "";
  return `<div class="explanation" aria-live="polite"><div class="msg-label">${chip("Evidence explanation · not AI", "")} <span class="small muted">${when(x.generated_at)}</span></div>
    <h3>${esc(x.title)}</h3><p>${esc(x.summary)}</p>
    ${x.points?.length ? `<ul class="ws-list">${x.points.map((p) => `<li>${esc(p.text)} <span class="small muted">(${esc(p.source)})</span></li>`).join("")}</ul>` : ""}
    <p class="small muted">${esc(x.method)}</p></div>`;
}

registerWorkspacePage("intelligence", {
  title: "Ask Johanna",
  subtitle: "Ask about markets, your decisions, risk, research and the platform",
  async load() {
    const [list_, briefing] = await Promise.all([wsGet("/ai/conversations"), wsGet("/intelligence/briefing")]);
    const status = list_.payload || {};
    let conversation = null;
    if (chat.conversationId) conversation = (await wsGet(`/ai/conversations/${chat.conversationId}`)).payload;
    return { status, conversations: status.conversations || [], conversation, briefing: briefing.payload };
  },
  render({ status, conversations, conversation, briefing }) {
    const enabled = status.state === "ENABLED";
    // Traders get a plain explanation; administrators keep the exact backend reason.
    const admin = isAdmin();
    const stateNote = enabled ? "Read-only: the assistant explains and teaches; it cannot trade or change any setting."
      : admin ? status.reason || "The assistant is unavailable."
        : "The AI assistant is turned off for this installation; your administrator can turn it on. The quick answers on the right always work.";
    const stateChip = admin || enabled ? chip(status.state || "—", enabled ? "good" : "warn") : chip("Off", "warn");
    const messages = conversation?.messages?.length ? conversation.messages.map(messageMarkup).join("") : `<div class="empty-state"><h3>${enabled ? "Ask Johanna" : "Assistant unavailable"}</h3><p>${esc(stateNote)}</p></div>`;
    const suggestions = (briefing?.suggestions || []).map((s) => `<button class="ghost-button small" type="button" data-explain-topic="${esc(s.topic)}">${esc(s.question)}</button>`).join("");
    return `<div class="assistant-layout">
      <aside class="panel conversation-list" aria-label="Conversations"><div class="panel-head"><span class="panel-title">Conversations</span><button class="ghost-button small" type="button" data-chat-new>New</button></div>
        ${conversations.length ? `<ul>${conversations.map((c) => `<li><button class="lesson-link" type="button" data-chat-open="${esc(c.id)}" ${c.id === chat.conversationId ? 'aria-current="true"' : ""}>${esc(c.title)}<span class="small muted">${when(c.updated_at)}</span></button><button class="icon-button small" type="button" data-chat-delete="${esc(c.id)}" aria-label="Delete conversation">×</button></li>`).join("")}</ul>` : '<p class="small muted">No conversations yet.</p>'}</aside>
      <section class="panel chat-panel"><div class="panel-head"><span class="panel-title">Johanna Assistant</span><span class="panel-meta">${stateChip}</span></div>
        ${enabled ? `<p class="small muted">${esc(stateNote)}</p>` : ""}
        <div class="chat-log" id="chat-log" aria-live="polite">${messages}${enabled && !conversation?.messages?.length && !chat.pending ? `<div class="chat-starters" role="group" aria-label="Suggested questions">${STARTERS.map((q) => `<button class="ghost-button small" type="button" data-chat-starter="${esc(q)}">${esc(q)}</button>`).join("")}</div>` : ""}${chat.failed && !chat.pending ? `<div class="msg assistant system" role="alert"><div class="bubble">Your last question could not be answered: ${esc(chat.failed.reason)} <button class="text-link" type="button" data-chat-retry>Try again</button></div></div>` : ""}${chat.pending ? '<div class="msg assistant"><div class="bubble"><span class="loader" aria-hidden="true"></span> Thinking…</div></div>' : ""}</div>
        <form id="chat-form" class="chat-form"><label class="sr-only" for="chat-input">Your question</label><textarea class="text-input" id="chat-input" name="question" rows="2" maxlength="2000" placeholder="${enabled ? "Ask about a decision, a concept or the platform…" : "The assistant is unavailable"}" ${enabled && !chat.pending ? "" : "disabled"}></textarea><button class="button primary" type="submit" ${enabled && !chat.pending ? "" : "disabled"}>Send</button></form>
      </section>
      <section class="panel explain-panel"><div class="panel-head"><span class="panel-title">${admin ? "Evidence explanations" : "Quick answers"}</span><span class="panel-meta">${admin ? "NO AI · ALWAYS AVAILABLE" : "FROM YOUR RECORDS"}</span></div>
        <p class="small muted">${admin ? "Deterministic summaries of Johanna's own records." : "Answers built from Johanna's own records, without AI."}</p><div class="suggestions">${suggestions}</div>${explanationMarkup(chat.explanation)}
        ${(briefing?.answers || []).length && !chat.explanation ? `<h3 class="small">Today's briefing</h3>${briefing.answers.map((a) => `<div class="briefing-item"><strong>${esc(a.title)}</strong><p class="small">${esc(a.summary)}</p></div>`).join("")}` : ""}
      </section></div>`;
  },
  after(root) {
    const log = root.querySelector("#chat-log");
    if (log) log.scrollTop = log.scrollHeight;
  },
});

async function ask(question) {
  if (!question || chat.pending) return;
  chat.pending = true;
  chat.failed = null;
  await refreshWorkspacePage("intelligence");
  const result = await wsPost("/ai/ask", { question, conversation_id: chat.conversationId });
  chat.pending = false;
  if (!result.ok) {
    // Keep the question so the user can retry without retyping; nothing is resent automatically.
    chat.failed = { question, reason: failure(result) };
    toast(failure(result), { tone: "bad" });
  } else chat.conversationId = result.payload.conversation_id;
  refreshWorkspacePage("intelligence");
}

document.addEventListener("submit", async (event) => {
  if (event.target.id !== "chat-form") return;
  event.preventDefault();
  await ask(event.target.querySelector("#chat-input").value.trim());
});

document.addEventListener("click", async (event) => {
  const topic = event.target.closest("[data-explain-topic]");
  if (topic) {
    const result = await wsPost("/intelligence/ask", { topic: topic.dataset.explainTopic });
    if (!result.ok) { toast(failure(result), { tone: "bad" }); return; }
    chat.explanation = result.payload;
    refreshWorkspacePage("intelligence");
    return;
  }
  const starter = event.target.closest("[data-chat-starter]");
  if (starter) { await ask(starter.dataset.chatStarter); return; }
  if (event.target.closest("[data-chat-retry]") && chat.failed) { await ask(chat.failed.question); return; }
  if (event.target.closest("[data-chat-new]")) { chat.conversationId = null; chat.explanation = null; chat.failed = null; refreshWorkspacePage("intelligence"); return; }
  const open = event.target.closest("[data-chat-open]");
  if (open) { chat.conversationId = open.dataset.chatOpen; refreshWorkspacePage("intelligence"); return; }
  const del = event.target.closest("[data-chat-delete]");
  if (del) {
    const result = await wsPost(`/ai/conversations/${del.dataset.chatDelete}/delete`, {});
    if (!result.ok) toast(failure(result), { tone: "bad" });
    if (chat.conversationId === del.dataset.chatDelete) chat.conversationId = null;
    refreshWorkspacePage("intelligence");
    return;
  }
  const copy = event.target.closest("[data-copy-text]");
  if (copy) {
    try { await navigator.clipboard.writeText(copy.dataset.copyText); toast("Copied."); } catch { toast("Copy is not available here.", { tone: "bad" }); }
  }
});
