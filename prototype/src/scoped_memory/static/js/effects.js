// Memory details under an answer: the pill that shows or hides them, memory names with Edit, Remove and
// "Don't use this again" (Version 2), and effect lines with the Use switch and Fix menu (Version 3).

import { getJSON, logEvent, post } from "./api.js";
import { announce, chevron, el, quote, svg } from "./dom.js";
import { showAnswer } from "./chat.js";
import { dontUseAgain, editMemory, removeMemory } from "./memories.js";
import { openRuleEditor } from "./rules.js";
import { state } from "./state.js";

const LINES_SHOWN = 3;
const plural = (n, word) => `${n} ${n === 1 ? word : `${word.replace(/y$/, "ie")}s`}`;

function memoryPill(turn, label) {
  const pill = el("button", { className: "pill" }, svg("memory"), el("span", { textContent: label }));
  turn.querySelector(".tools").append(pill);
  return pill;
}

function setDetails(turn, pill, open, byUser = true) {
  turn.querySelector(".effects").hidden = !open;
  pill.setAttribute("aria-expanded", String(open));
  if (byUser) logEvent({ event: "details_toggled", request_no: turn.rn, value: open ? "shown" : "hidden" });
}

/** Fetch what each memory changed and show it under the answer. */
export async function showEffects(turn, original, mode) {
  const pill = memoryPill(turn, mode === "changed" ? "Checking what your memories changed" : "Checking which memories I used");
  pill.disabled = true;
  pill.append(el("span", { className: "bar" }));
  let data;
  try {
    data = await getJSON(`/api/effects/${turn.rn}`);
  } catch {
    pill.replaceChildren(svg("memory"), el("span", { textContent: "I couldn't check your memories this time" }));
    return;
  }
  turn.original = original;
  turn.effects = data.effects;
  turn.unchanged = data.unchanged || [];
  turn.off = new Set();  // memory ids switched off for this answer
  const byId = Object.fromEntries(state.memories.map(m => [m.id, m]));
  const leftOut = data.left_out.filter(id => byId[id]).map(id => quote(byId[id].text));
  // Section 16.5: a removed memory that retrieval would have picked gets a note, parallel to the rules note.
  const noLonger = (data.no_longer || []).map(m => quote(m.text));
  const note = el("div", {},
    leftOut.length ? el("p", { className: "label", textContent: `I left out ${leftOut.join(" and ")} because of your rules.` }) : "",
    noLonger.length ? el("p", { className: "label", textContent: `I no longer have ${noLonger.join(" and ")}.` }) : "");
  const box = turn.querySelector(".effects");
  // Memory List names every memory given to the model; Scoped Memory adds those with no clear change below the lines.
  const count = mode === "used" ? data.effects.length + turn.unchanged.length : data.effects.length;
  if (!count && !turn.unchanged.length && !leftOut.length && !noLonger.length) {
    const nothing = mode === "changed" ? "Your memories didn't change this answer" : "No memories used";
    pill.replaceChildren(svg("memory"), el("span", { textContent: nothing }));
    return;  // nothing to open
  }
  if (mode === "used") renderUsed(turn, box, note);
  else renderChanged(turn, box, note);
  const label = mode === "used" ? `${plural(count, "memory")} used`
    : count ? `${plural(count, "memory")} changed this answer` : "Your memories didn't change this answer";
  pill.replaceChildren(svg("memory"), el("span", { textContent: label }), chevron());
  pill.disabled = false;
  pill.onclick = () => setDetails(turn, pill, pill.getAttribute("aria-expanded") !== "true");
  box.id = `effects-${turn.rn}`;
  pill.setAttribute("aria-controls", box.id);
  setDetails(turn, pill, true, false);  // open by default; the pill hides them
}

/** Version 2: memory names only, like product citations. */
function renderUsed(turn, box, note) {
  const list = el("ul", { className: "used" });
  for (const effect of [...turn.effects, ...turn.unchanged]) {
    const memory = state.memories.find(m => m.id === effect.memory_id);
    const edit = el("button", { textContent: "Edit", className: "ghost", onclick: () => memory && editMemory(memory) });
    const remove = el("button", { textContent: "Remove", className: "ghost remove", onclick: () => memory && removeMemory(memory) });
    const stop = el("button", { textContent: "Don't use this again", className: "ghost", onclick: () => memory && dontUseAgain(memory) });
    edit.setAttribute("aria-label", `Edit ${quote(effect.memory_text)}`);
    remove.setAttribute("aria-label", `Remove ${quote(effect.memory_text)}`);
    stop.setAttribute("aria-label", `Don't use ${quote(effect.memory_text)} again`);
    list.append(el("li", {}, el("strong", {}, svg("memory"), quote(effect.memory_text)), edit, remove, stop));
  }
  box.replaceChildren(el("h3", { textContent: "Memories used" }), list, note);
}

/** Version 3: what each memory changed, with a switch and a Fix menu. */
function renderChanged(turn, box, note) {
  const unchanged = turn.unchanged.length
    ? el("div", { className: "unchanged" }, el("h3", { textContent: "Used, no clear change" }),
      ...turn.unchanged.map(effect => effectLine(turn, effect)))
    : "";
  if (!turn.effects.length) {
    box.replaceChildren(el("p", { className: "label", textContent: "Your memories didn't change this answer." }), unchanged, note);
    return;
  }
  const lines = turn.effects.map(effect => effectLine(turn, effect));
  box.replaceChildren(el("h3", { textContent: "What your memories changed" }), ...lines.slice(0, LINES_SHOWN), unchanged, note);
  if (lines.length > LINES_SHOWN) {
    const more = el("button", { className: "link", textContent: `Show ${plural(lines.length - LINES_SHOWN, "more memory")}` });
    more.style.marginBottom = "10px";
    more.onclick = () => {
      more.replaceWith(...lines.slice(LINES_SHOWN));
      lines[LINES_SHOWN].querySelector("input").focus();
    };
    box.append(more);
  }
}

function effectLine(turn, effect) {
  const input = el("input", { type: "checkbox", checked: true });
  input.setAttribute("role", "switch");
  input.setAttribute("aria-label", `Use ${quote(effect.memory_text)} in this answer`);
  input.onchange = () => setUse(turn, effect, input.checked);
  effect.input = input;
  const fix = el("button", { textContent: "Fix" });
  fix.setAttribute("aria-expanded", "false");
  fix.setAttribute("aria-label", `Fix ${quote(effect.memory_text)}`);
  const line = el("div", { className: "effect" },
    el("div", { className: "top" },
      el("div", { className: "what" },
        el("strong", {}, svg("memory"), quote(effect.memory_text)),
        effect.severity === "no_meaningful_change" ? "" : el("span", { textContent: effect.line })),
      el("label", { className: "switch" }, input, "Use"),
      fix));
  fix.onclick = () => toggleMenu(turn, effect, line, fix);
  return line;
}

/** Turn a memory on or off for this answer only, and show the matching answer. */
export async function setUse(turn, effect, on, source = "switch") {
  if (on) turn.off.delete(effect.memory_id);
  else turn.off.add(effect.memory_id);
  effect.input.checked = on;
  logEvent({ event: "switch_changed", request_no: turn.rn, memory_id: effect.memory_id, value: on ? "on" : "off", source });
  const off = [...turn.effects, ...turn.unchanged].filter(e => turn.off.has(e.memory_id));
  const banner = turn.querySelector(".banner");
  if (!off.length) {
    banner.hidden = true;
    showAnswer(turn, turn.original, true);
    announce("Answer updated with all your memories.");
    return;
  }
  const names = off.map(e => quote(e.memory_text)).join(" and ");
  let text;
  if (off.length === 1) {
    text = off[0].without;  // precomputed, so no wait
  } else {
    banner.hidden = false;
    banner.replaceChildren(el("span", { textContent: "Rewriting your answer without those memories" }));
    try {
      text = (await post(`/api/regenerate/${turn.rn}`, { exclude: [...turn.off] })).answer;
    } catch {
      banner.replaceChildren(el("span", { textContent: "Something went wrong while rewriting your answer." }));
      return;
    }
  }
  showAnswer(turn, text, true);
  const undo = el("button", { className: "link", textContent: "Undo" });
  undo.onclick = () => { for (const e of off) setUse(turn, e, true, "undo"); };
  banner.replaceChildren(el("span", { textContent: `Showing the answer without ${names}. This only affects this answer.` }), undo);
  banner.hidden = false;
  announce(`Answer updated without ${names}.`);
}

/** The Fix menu: four actions, always in this order. */
function toggleMenu(turn, effect, line, fix) {
  const open = line.querySelector(".menu");
  if (open) {
    open.remove();
    fix.setAttribute("aria-expanded", "false");
    fix.focus();
    return;
  }
  logEvent({ event: "fix_opened", request_no: turn.rn, memory_id: effect.memory_id });
  const choose = (action, run) => () => {
    logEvent({ event: "fix_chosen", request_no: turn.rn, memory_id: effect.memory_id, action });
    menu.remove();
    fix.setAttribute("aria-expanded", "false");
    run();
  };
  const item = (label, hint, action, run) =>
    el("li", {}, el("button", { onclick: choose(action, run) }, label, el("small", { textContent: hint })));
  const menu = el("ul", { className: "menu" },
    item("It's right", "Keep using this memory like this.", "its_right", () => {
      if (!line.querySelector(".kept")) line.querySelector(".what").append(el("div", { className: "kept", textContent: "✓ Kept" }));
    }),
    item("Not for this answer", "Leave it out here only.", "not_this_answer", () => setUse(turn, effect, false, "fix")),
    item("Not for things like this", "Teach me when not to use it.", "not_things_like_this", () => openRuleEditor(turn, effect)),
    item("It's out of date", "Edit or remove this memory.", "out_of_date", () => {
      const memory = state.memories.find(m => m.id === effect.memory_id);
      if (memory) editMemory(memory);
    }));
  line.append(menu);
  fix.setAttribute("aria-expanded", "true");
  menu.querySelector("button").focus();
  menu.onkeydown = e => { if (e.key === "Escape") toggleMenu(turn, effect, line, fix); };
}
