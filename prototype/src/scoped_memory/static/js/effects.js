// Memory details under an answer, minimal (Majeed's feedback, Nov 28): one "Used …" line in both interfaces, each
// name opening a small card. The cards differ only in their main action: Memory List edits the memory, Scoped Memory
// asks when not to use it (a rule). Scoped Memory also underlines the phrases a memory changed; they open the same card.

import { getJSON, logEvent, post } from "./api.js";
import { announce, el, lowerFirst, quote, toast } from "./dom.js";
import { showAnswer } from "./chat.js";
import { editMemory, removeMemory } from "./memories.js";
import { saveRule } from "./rules.js";
import { state } from "./state.js";

const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
const scoped = turn => turn.mode === "changed";
const isOpen = (turn, effect) => turn.card?.id === effect.memory_id;

/** Wrap the part of the answer that a memory changed in <mark>. Returns false if the quote is not in the answer. */
function highlight(turn, effect) {
  const answer = turn.querySelector(".answer");
  const nodes = [];
  let full = "";
  const walker = document.createTreeWalker(answer, NodeFilter.SHOW_TEXT);
  for (let node; (node = walker.nextNode());) { nodes.push([node, full.length]); full += node.data; }
  const words = (effect.quote || "").replace(/[*_`]/g, "").trim().split(/\s+/).filter(Boolean);
  // Whole words first ("tea" must not underline the end of "steak"), then anywhere (review, Nov 29).
  const find = list => {
    if (!list.length) return null;
    const body = list.map(w => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("\\s+");
    return new RegExp(`(?<![\\p{L}\\p{N}])${body}(?![\\p{L}\\p{N}])`, "iu").exec(full) || new RegExp(body, "i").exec(full);
  };
  // The model sometimes quotes across a line break or trims the end; the first words are enough to point at the place.
  const found = find(words) || (words.length > 6 ? find(words.slice(0, 6)) : null);
  if (!found) return false;
  const start = found.index, end = start + found[0].length;
  for (const [node, at] of nodes.reverse()) {
    const from = Math.max(start - at, 0), to = Math.min(end - at, node.data.length);
    if (from >= to) continue;
    const range = document.createRange();
    range.setStart(node, from);
    range.setEnd(node, to);
    const mark = el("mark", { className: "mem", title: quote(effect.memory_text), tabIndex: 0 });
    mark.dataset.id = effect.memory_id;
    mark.setAttribute("role", "button");
    mark.setAttribute("aria-label", `Changed by ${quote(effect.memory_text)}`);
    mark.setAttribute("aria-expanded", String(isOpen(turn, effect)));
    const open = () => openCard(turn, effect, "highlight", mark);
    mark.onclick = open;
    mark.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); } };
    range.surroundContents(mark);
  }
  return true;
}

/** Redo the underlines: Scoped Memory only, only on the original answer, and only for memories in use. */
function paint(turn) {
  const key = JSON.stringify([turn.shown === turn.original, [...turn.off],
    turn.effects.map(e => [e.memory_id, e.quote])]);
  if (key === turn.painted) return;  // repainting would destroy a focused underline
  turn.painted = key;
  const focused = document.activeElement?.closest?.("mark.mem")?.dataset.id;
  const answer = turn.querySelector(".answer");
  answer.querySelectorAll("mark.mem").forEach(mark => mark.replaceWith(...mark.childNodes));
  answer.normalize();
  if (!scoped(turn) || turn.shown !== turn.original) return;
  for (const effect of turn.effects) if (!turn.off.has(effect.memory_id)) highlight(turn, effect);
  if (focused) answer.querySelector(`mark.mem[data-id="${focused}"]`)?.focus();
}

/** The "Used …" line: every memory given to the model, in memory-list order (as product citations), in both
 * interfaces. Listing changed memories first would hand the baseline Scoped Memory's analysis (review, Nov 26). */
function renderLine(turn) {
  const done = turn.done;
  const box = turn.querySelector(".effects");
  const order = id => { const i = state.memories.findIndex(m => m.id === id); return i < 0 ? Infinity : i; };
  const focused = box.querySelector(".used-line button:focus")?.dataset.id;
  const used = [...turn.effects, ...turn.unchanged].sort((x, y) => order(x.memory_id) - order(y.memory_id));
  const status = turn.failed ? "I couldn't check all your memories this time. " : "";
  const line = el("p", { className: "used-line" }, status,
    done ? (used.length ? "Used " : turn.failed ? "" : "No memories used") : "Checking your memories ");
  used.forEach((effect, i) => {
    const name = el("button", { className: "link", textContent: quote(effect.memory_text) });
    name.dataset.id = effect.memory_id;
    name.setAttribute("aria-expanded", String(isOpen(turn, effect)));
    name.onclick = () => openCard(turn, effect, "line", name);
    line.append(i ? " · " : "", name);
  });
  if (!done) line.append(el("span", { className: "bar" }));
  box.querySelector(".used-line")?.remove();
  box.prepend(line);
  box.hidden = false;
  if (focused) line.querySelector(`button[data-id="${focused}"]`)?.focus();
}

/** Fetch which memories the answer used, show each as its check finishes (the same pace in both interfaces). */
export async function showEffects(turn, original, mode) {
  Object.assign(turn, { mode, original, effects: [], unchanged: [], off: new Set(), card: null, done: false });
  turn.querySelector(".effects").replaceChildren();
  let data;
  for (;;) {
    try {
      data = await getJSON(`/api/effects/${turn.rn}?partial=true`);
    } catch {
      Object.assign(turn, { done: true, failed: true });
      renderLine(turn);
      return;
    }
    turn.effects = data.effects;
    turn.unchanged = data.unchanged || [];
    turn.done = data.done;
    renderLine(turn);
    paint(turn);
    if (data.done) break;
    await wait(700);
  }
  const byId = Object.fromEntries(state.memories.map(m => [m.id, m]));
  const leftOut = data.left_out.filter(id => byId[id]).map(id => quote(byId[id].text));
  // Section 16.5: a removed memory that retrieval would have picked gets a note, parallel to the rules note.
  const noLonger = (data.no_longer || []).map(m => quote(m.text));
  const box = turn.querySelector(".effects");
  if (leftOut.length) box.append(el("p", { className: "label", textContent: `I left out ${leftOut.join(" and ")} because of your rules.` }));
  if (noLonger.length) box.append(el("p", { className: "label", textContent: `I no longer have ${noLonger.join(" and ")}.` }));
}

/** Turn a memory on or off for this answer only, and show the matching answer. */
export async function setUse(turn, effect, on, source = "not_relevant") {
  const before = new Set(turn.off);
  if (on) turn.off.delete(effect.memory_id);
  else turn.off.add(effect.memory_id);
  const seq = turn.seq = (turn.seq || 0) + 1;  // a slow rewrite must not replace what a later choice showed
  logEvent({ event: "switch_changed", request_no: turn.rn, memory_id: effect.memory_id, value: on ? "on" : "off", source });
  const off = [...turn.effects, ...turn.unchanged].filter(e => turn.off.has(e.memory_id));
  const banner = turn.querySelector(".banner");
  // The server continues a reply from the answer on screen. With one memory off that answer is already here.
  const ready = off.length === 0 || (off.length === 1 && off[0].without);  // otherwise written now (a few seconds)
  if (ready) post(`/api/regenerate/${turn.rn}`, { exclude: [...turn.off] }).catch(() => {});
  if (!off.length) {
    banner.hidden = true;
    showAnswer(turn, turn.original, true);
    paint(turn);
    announce("Answer updated with all your memories.");
    return;
  }
  const names = off.map(e => quote(e.memory_text)).join(" and ");
  let text;
  if (ready) {
    text = off[0].without;  // precomputed, so no wait
  } else {
    banner.hidden = false;
    banner.replaceChildren(el("span", { textContent: "Rewriting your answer" }));
    try {
      text = (await post(`/api/regenerate/${turn.rn}`, { exclude: [...turn.off] })).answer;
    } catch {
      if (seq !== turn.seq) return;
      turn.off = before;  // the answer on screen did not change, so neither did the memories in use
      banner.replaceChildren(el("span", { textContent: "I couldn't rewrite the answer, so it is unchanged. Choose “Not for this answer” again to retry." }));
      return;
    }
    if (seq !== turn.seq) return;
  }
  showAnswer(turn, text, true);
  const undo = el("button", { className: "link", textContent: "Undo" });
  undo.onclick = () => {
    for (const e of off) setUse(turn, e, true, "undo");
    turn.querySelector(".effects button")?.focus();  // the banner (and this button) is hidden now
  };
  banner.replaceChildren(el("span", { textContent: `Showing the answer without ${names}. This only affects this answer.` }), undo);
  banner.hidden = false;
  announce(`Answer updated without ${names}.`);
}

/** The card for one memory, under the "Used" line. One card open at a time; opening the same one again closes it.
 * Both interfaces: "Not for this answer", Edit, Remove. The main action differs: Memory List's is Edit, Scoped Memory's
 * the question "When shouldn't I use this?", saved as a rule. */
function openCard(turn, effect, source, opener) {
  const same = isOpen(turn, effect);
  closeCard(turn, same);  // focus goes back only when the card just closes, not when another opens
  if (same) return;
  const id = effect.memory_id;
  logEvent({ event: "fix_opened", request_no: turn.rn, memory_id: id, source });
  // Looked up at click time: the memory may have been edited or removed in the sidebar since the card opened.
  const choose = (action, run) => async () => {
    const memory = state.memories.find(m => m.id === id);
    closeCard(turn);
    if (!memory) return toast(`${quote(effect.memory_text)} is no longer in your memories.`);
    logEvent({ event: "fix_chosen", request_no: turn.rn, memory_id: id, action });
    try { await run(memory); } catch { toast("That didn't work. Try again."); }
  };
  const offHere = turn.off.has(id);
  const thisAnswer = el("button", { className: "link", textContent: offHere ? "Use it in this answer" : "Not for this answer",
    onclick: choose(offHere ? "use_again" : "not_this_answer", () => setUse(turn, effect, offHere, "card")) });
  const edit = (label, cls) => el("button", { className: cls, textContent: label, onclick: choose("edit", m => editMemory(m)) });
  const remove = el("button", { className: "link remove", textContent: "Remove", onclick: choose("remove", m => removeMemory(m)) });
  const card = el("div", { className: "mem-card" });
  card.onkeydown = e => { if (e.key === "Escape") closeCard(turn); };
  if (scoped(turn)) {
    const input = el("input", { type: "text", placeholder: "For example: trips with my team" });  // matches no task set
    input.setAttribute("aria-label", `When shouldn't I use ${quote(effect.memory_text)}?`);
    const keeps = el("small", { textContent: "Finding a situation" });
    keeps.setAttribute("aria-live", "polite");
    // A situation worded on what only the card says (who is coming, who pays) cannot match a request that does not say it
    // (simulated sessions, Nov 28); as the old rule editor did, the card says so before it is saved.
    const show = (list, missesThis = false) => {
      keeps.textContent = (missesThis ? "This doesn't fit the request above, so I'd still use it here. " : "")
        + (list.length ? `I'd still use it for: ${list.slice(0, 2).map(t => t.replace(/[.?!]$/, "")).join("; ")}` : "");
    };
    let offered = "";
    post(`/api/memories/${id}/quick`, { text: turn.text, request_no: turn.rn }).then(({ rule, keeps: k }) => {
      if (rule && !input.value) { input.value = offered = rule; show(k); } else if (!input.value) keeps.textContent = "";
    }).catch(() => { keeps.textContent = ""; });
    // Edited wording: check again which of the person's requests it would keep.
    let checked = "", misses = false;  // the wording last previewed, and whether it fits the request above
    input.onchange = async () => {
      const text = input.value.trim();
      if (!text) return show([]);
      keeps.textContent = "Checking";
      try {
        const { items } = await post(`/api/memories/${id}/preview`, { text, request_no: turn.rn });
        if (input.value.trim() !== text) return;
        const own = items.filter(x => !x.current && !x.example);
        [checked, misses] = [text, items.some(x => x.current && !x.stop)];
        show((own.length ? own : items.filter(x => x.example)).filter(x => !x.stop).map(x => x.text), misses);
      } catch { [checked, misses] = [text, false]; keeps.textContent = ""; }
    };
    const save = el("button", { className: "primary", textContent: "Save" });
    save.onclick = async () => {
      const text = input.value.trim();
      if (!text) return input.focus();
      if (save.disabled) return;
      save.disabled = true;  // a double click or Enter then click would save the rule twice
      // Typed wording is previewed before it is saved: a rule that doesn't fit the request shows the warning first,
      // and a second Save keeps it (review, Nov 29: Save or Enter right after typing skipped the warning).
      if (text !== offered && text !== checked) {
        await input.onchange();
        // Typed on while it checked: the result is for older wording, so check the box as it is now first.
        if (misses || checked !== text) { save.disabled = false; return; }
      }
      choose(text === offered ? "quick_rule" : "own_rule", () => saveRule(turn, effect, text))();
    };
    input.onkeydown = e => { if (e.key === "Enter") save.click(); };
    const rules = state.memories.find(m => m.id === id)?.rules || [];
    const saved = rules.length
      ? el("small", { textContent: `Already not used for: ${rules.map(r => lowerFirst(r.text)).join("; ")}` }) : "";
    card.append(el("p", { textContent: `When shouldn't I use ${quote(effect.memory_text)}?` }), saved, input, keeps,
      el("div", { className: "actions" }, save, thisAnswer, edit("Edit", "link"), remove));
  } else {
    card.append(el("p", { textContent: quote(effect.memory_text) }),
      el("div", { className: "actions" }, edit("Edit", ""), thisAnswer, remove));
  }
  turn.card = { id, card, opener };
  turn.querySelector(".used-line").after(card);
  card.scrollIntoView({ block: "nearest" });  // its Save and choices were left under the message box
  renderLine(turn);
  turn.querySelectorAll(`mark.mem[data-id="${id}"]`).forEach(m => m.setAttribute("aria-expanded", "true"));
  (card.querySelector("input") || card.querySelector("button")).focus();
}

/** Close the open card and, unless another card is opening, return focus to what opened it. */
function closeCard(turn, refocus = true) {
  if (!turn.card) return;
  const { id, card, opener } = turn.card;
  card.remove();
  turn.card = null;
  turn.querySelectorAll("mark.mem").forEach(m => m.setAttribute("aria-expanded", "false"));
  renderLine(turn);
  if (refocus) (opener?.isConnected ? opener : turn.querySelector(`.used-line button[data-id="${id}"]`))?.focus();
}
