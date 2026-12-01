// The conversation: sending a request, streaming the answer, retry, copy and long-answer collapse.

import { logEvent, post, request } from "./api.js";
import { $, el, iconButton, svg } from "./dom.js";
import { showEffects } from "./effects.js";
import { state } from "./state.js";

const BLOCKS = "p, li, td, th, h1, h2, h3, h4";
const LONG_ANSWER_WORDS = 300;

/** Markdown to HTML. Model text is untrusted, so it is always sanitized. */
export const markdown = text => window.DOMPurify.sanitize(window.marked.parse(text));

/** Replace a turn's answer; with highlight, briefly mark the blocks that changed. */
export function showAnswer(turn, text, highlight = false) {
  const answer = turn.querySelector(".answer");
  const before = new Set([...answer.querySelectorAll(BLOCKS)].map(b => b.textContent.trim()));
  answer.innerHTML = markdown(text);
  turn.shown = text;
  turn.painted = null;  // the underlines went with the old markup (effects.js paint)
  if (!highlight) return;
  const changed = [...answer.querySelectorAll(BLOCKS)].filter(b => b.textContent.trim() && !before.has(b.textContent.trim()));
  changed.forEach(b => b.classList.add("changed"));
  setTimeout(() => changed.forEach(b => b.classList.remove("changed")), 2000);
}

/** Stream one answer into the turn. Retries once, then shows the error state. Returns the text or null. */
async function ask(text, turn, redo, retried = false) {
  const status = turn.querySelector(".status");
  status.textContent = "Writing your answer";
  status.hidden = false;
  turn.querySelector(".error")?.remove();
  let raw = "";
  try {
    const body = { text, task_id: state.taskId || null, redo };  // the study task this message belongs to
    const response = await request("/api/chat", { method: "POST", body: JSON.stringify(body) });
    if (!response.ok) throw new Error(String(response.status));
    turn.rn = Number(response.headers.get("X-Request-No"));
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      raw += decoder.decode(value, { stream: true });
      turn.querySelector(".answer").innerHTML = markdown(raw);
      $("#chat").scrollTop = $("#chat").scrollHeight;
    }
    status.hidden = true;
    turn.shown = raw;
    return raw;
  } catch (err) {
    if (!retried) return ask(text, turn, redo, true);
    status.hidden = true;
    const again = el("button", { textContent: "Try again" });
    again.onclick = () => {
      logEvent({ event: "error_shown", type: "model_call_failed", recovery_used: "try_again" });
      run(text, turn, redo);
    };
    turn.append(el("div", { className: "error" },
      el("span", { textContent: "I couldn't finish your answer: the connection or the model server failed. Your request is saved." }), again));
    logEvent({ event: "error_shown", type: "model_call_failed", recovery_used: "auto_retry_failed", detail: String(err) });
    return null;
  }
}

export function updateSend() {
  $("#send").disabled = state.busy || state.studyLock || !$("#input").value.trim();
}

export function autosize() {
  const input = $("#input");
  input.style.height = "auto";
  input.style.height = `${input.scrollHeight}px`;
  updateSend();
}

async function run(text, turn, redo = false) {
  state.onTurnStart?.(turn);
  state.busy = true;
  updateSend();
  $("#input").placeholder = "Please wait while I write the answer";
  const mode = state.mode;  // the version in force when the request was sent
  const answer = await ask(text, turn, redo);
  state.busy = false;
  updateSend();
  $("#input").placeholder = "Ask anything";
  if (!document.activeElement?.closest?.("#sidebar, .mem-card")) $("#input").focus();  // not out of an open edit
  if (answer === null) return;
  collapseIfLong(turn);
  addTools(turn);
  state.onAnswered?.(turn);  // memories unlock with the answer, so a card's Edit works while checks still run
  if (state.memories.length && mode !== "hidden") await showEffects(turn, answer, mode);
  // A redo or follow-up may have started while this answer's checks ran: only the newest answer can end the task.
  if (turn === [...$("#chat").querySelectorAll(".turn")].at(-1)) state.onTurnDone?.(turn);
}

function collapseIfLong(turn) {
  // Not during study tasks: a cut answer hid Scoped Memory's underlines below the fold (still tab stops), while Memory
  // List's "Used" line stays visible; both interfaces now show study answers in full (review, Nov 29).
  if (turn.taskId) return;
  const answer = turn.querySelector(".answer");
  if (answer.textContent.split(/\s+/).length <= LONG_ANSWER_WORDS) return;
  answer.classList.add("long");
  const showAll = el("button", { className: "link", textContent: "Show all" });
  showAll.onclick = () => { answer.classList.remove("long"); showAll.remove(); };
  answer.after(showAll);
}

function addTools(turn) {
  const copy = iconButton("copy", "Copy answer");
  copy.onclick = async () => {
    try { await navigator.clipboard.writeText(turn.shown); } catch { return; }
    copy.replaceChildren(svg("check"));
    setTimeout(() => copy.replaceChildren(svg("copy")), 1500);
  };
  turn.querySelector(".tools").replaceChildren(copy);
}

/** After a memory change: offer to answer the last message again, so the change shows without typing a reply. */
export function offerRedo() {
  const last = [...$("#chat").querySelectorAll(".turn")].at(-1);
  if (!last || last.rn === undefined || state.busy || state.studyLock || last.querySelector(".redo")) return;
  const redo = el("button", { className: "redo", textContent: "Answer again with your changes" });
  redo.onclick = () => {
    redo.remove();
    if (!state.busy && !state.studyLock) run(last.text, newTurn(last.text), true);
  };
  last.querySelector(".tools").append(redo);
}

function send(event) {
  event.preventDefault();
  const text = $("#input").value.trim();
  if (!text || state.busy || state.studyLock) return;
  $("#input").value = "";
  autosize();
  run(text, newTurn(text));
}

function newTurn(text) {
  $("main").classList.remove("empty");
  const turn = el("section", { className: "turn" },
    el("div", { className: "user", textContent: text }),
    el("div", { className: "banner", hidden: true }),
    el("div", { className: "answer" }),
    el("div", { className: "status" }),
    el("div", { className: "tools" }),
    el("div", { className: "effects", hidden: true }));
  turn.text = text;
  turn.taskId = state.taskId;  // the study task it was sent for
  $("#chat").append(turn);
  turn.scrollIntoView({ block: "start" });
  return turn;
}

/** Empty the conversation and show the start screen. */
export function clearChat() {
  $("#chat").replaceChildren();
  $("main").classList.add("empty");
}

export function initChat() {
  $("#composer").onsubmit = send;
  $("#input").oninput = autosize;
  $("#input").onkeydown = e => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("#composer").requestSubmit(); }
  };
  $("#new-chat").onclick = async () => {
    clearChat();
    await post("/api/chat/new");  // later answers no longer see this conversation
    $("#input").focus();
  };
  addEventListener("offline", () => { $("#offline").hidden = false; });
  addEventListener("online", () => { $("#offline").hidden = true; });
}
