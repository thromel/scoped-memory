// Memory details under an answer: the pill that shows or hides them, memory names with Edit and Remove (Version 2),
// and effect lines with the Use switch and Fix menu (Version 3).

import { getJSON, logEvent, post } from "./api.js";
import { announce, chevron, el, lowerFirst, quote, svg } from "./dom.js";
import { showAnswer } from "./chat.js";
import { editMemory, removeMemory } from "./memories.js";
import { openRuleEditor, saveRule } from "./rules.js";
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

const COLOURS = 6;  // .c0 to .c5 in app.css: one colour per memory, shared by its chip, highlight and line
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));

/** Wrap the part of the answer that a memory changed in <mark>. Returns false if the quote is not in the answer. */
function highlight(turn, effect) {
  const answer = turn.querySelector(".answer");
  const nodes = [];
  let full = "";
  const walker = document.createTreeWalker(answer, NodeFilter.SHOW_TEXT);
  for (let node; (node = walker.nextNode());) { nodes.push([node, full.length]); full += node.data; }
  const words = (effect.quote || "").replace(/[*_`]/g, "").trim().split(/\s+/).filter(Boolean);
  const find = list => list.length
    ? new RegExp(list.map(w => w.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).join("\\s+"), "i").exec(full) : null;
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
    const mark = el("mark", { className: `mem c${turn.colours.get(effect.memory_id)}`, title: quote(effect.memory_text), tabIndex: 0 });
    // The menu opens at the phrase, as a spelling menu does at a word.
    const open = () => {
      logEvent({ event: "highlight_opened", request_no: turn.rn, memory_id: effect.memory_id, source: "highlight" });
      toggleMenu(turn, effect, effect.row, effect.fix, mark);
    };
    mark.onclick = open;
    mark.onkeydown = e => { if (e.key === "Enter") open(); };
    range.surroundContents(mark);
  }
  return true;
}

/** Redo the highlights: only on the original answer, and only for memories that are switched on. */
function paint(turn) {
  const answer = turn.querySelector(".answer");
  answer.querySelectorAll("mark.mem").forEach(mark => mark.replaceWith(...mark.childNodes));
  answer.normalize();
  if (turn.shown !== turn.original) return;
  for (const effect of turn.effects) effect.marked = !turn.off.has(effect.memory_id) && highlight(turn, effect);
}

/** From a chip or a highlight to that memory's line and controls, and back to its place in the answer. */
function point(turn, effect, source) {
  logEvent({ event: "highlight_opened", request_no: turn.rn, memory_id: effect.memory_id, source });
  const targets = [effect.row, ...turn.querySelectorAll(`mark.c${turn.colours.get(effect.memory_id)}`)];
  (source === "chip" && targets[1] ? targets[1] : effect.row).scrollIntoView({ block: "nearest", behavior: "smooth" });
  targets.forEach(t => { t.classList.add("flash"); setTimeout(() => t.classList.remove("flash"), 1200); });
}

/** Version 3, live: a chip per memory being checked, then its highlight in the answer and its line, as each check
 * finishes. A change can show before its last check is done; it is withdrawn if that check fails. */
async function showChanged(turn, original) {
  const pill = memoryPill(turn, "Checking what your memories changed");
  pill.disabled = true;
  pill.append(el("span", { className: "bar" }));
  Object.assign(turn, { original, effects: [], unchanged: [], off: new Set(), colours: new Map() });
  const box = turn.querySelector(".effects");
  const chips = el("div", { className: "chips" });
  const heading = el("h3", { textContent: "What your memories changed", hidden: true });
  const changed = el("div"), same = el("div", { className: "unchanged", hidden: true }, el("h3", { textContent: "Used, no clear change" }));
  const note = el("div");
  box.replaceChildren(heading, changed, same, note);
  box.before(chips);
  const rows = new Map();  // memory id -> { effect, chip, kind: "checking" | "changed" | "same" }
  const chipFor = (id, text) => {
    if (!rows.has(id)) {
      turn.colours.set(id, rows.size % COLOURS);
      const chip = el("button", { className: `chip c${turn.colours.get(id)} checking`, disabled: true }, el("i"), text.replace(/\.$/, ""));
      chips.append(chip);
      rows.set(id, { chip, kind: "checking" });
    }
    return rows.get(id);
  };
  const place = (entry, effect, kind) => {
    if (entry.kind === kind) return;
    entry.effect?.row.remove();
    entry.kind = kind;
    entry.effect = effect;
    effect.row = effectLine(turn, effect);
    effect.row.classList.add(`c${turn.colours.get(effect.memory_id)}`);
    entry.chip.className = `chip c${turn.colours.get(effect.memory_id)} ${kind}`;
    entry.chip.disabled = false;
    entry.chip.onclick = () => point(turn, effect, "chip");
    if (kind === "same") same.append(effect.row);
    else if (effect.severity === "a_lot") changed.prepend(effect.row);  // "a lot" first
    else changed.append(effect.row);
  };
  let data;
  for (;;) {
    try {
      data = await getJSON(`/api/effects/${turn.rn}?partial=true`);
    } catch {
      chips.remove();
      box.hidden = true;
      pill.replaceChildren(svg("memory"), el("span", { textContent: "I couldn't check your memories this time" }));
      return;
    }
    for (const m of data.checking) chipFor(m.id, m.text);
    for (const e of data.effects) place(chipFor(e.memory_id, e.memory_text), e, "changed");
    for (const e of data.unchanged) place(chipFor(e.memory_id, e.memory_text), e, "same");
    const now = new Set([...data.effects, ...data.unchanged, ...data.checking].map(x => x.memory_id || x.id));
    for (const [id, entry] of rows) {  // a change that did not hold up, or a memory the answer did not use after all
      if (now.has(id) || (!data.done && entry.kind === "checking")) continue;
      entry.effect?.row.remove();
      entry.chip.remove();
      rows.delete(id);
    }
    turn.effects = [...rows.values()].filter(r => r.kind === "changed").map(r => r.effect);
    turn.unchanged = [...rows.values()].filter(r => r.kind === "same").map(r => r.effect);
    heading.hidden = !turn.effects.length;
    same.hidden = !turn.unchanged.length;
    box.hidden = !turn.effects.length && !turn.unchanged.length;
    paint(turn);
    if (data.done) break;
    await wait(700);
  }
  const byId = Object.fromEntries(state.memories.map(m => [m.id, m]));
  const leftOut = data.left_out.filter(id => byId[id]).map(id => quote(byId[id].text));
  const noLonger = (data.no_longer || []).map(m => quote(m.text));
  if (leftOut.length) note.append(el("p", { className: "label", textContent: `I left out ${leftOut.join(" and ")} because of your rules.` }));
  if (noLonger.length) note.append(el("p", { className: "label", textContent: `I no longer have ${noLonger.join(" and ")}.` }));
  const count = turn.effects.length;
  if (!count && !turn.unchanged.length && !leftOut.length && !noLonger.length) {
    box.hidden = true;
    pill.replaceChildren(svg("memory"), el("span", { textContent: "Your memories didn't change this answer" }));
    return;
  }
  if (!count) box.prepend(el("p", { className: "label", textContent: "I found no clear change from your memories in this answer." }));
  const label = count ? `${plural(count, "memory")} changed this answer` : "No clear change from your memories";
  pill.replaceChildren(svg("memory"), el("span", { textContent: label }), chevron());
  pill.disabled = false;
  pill.onclick = () => setDetails(turn, pill, pill.getAttribute("aria-expanded") !== "true");
  box.id = `effects-${turn.rn}`;
  pill.setAttribute("aria-controls", box.id);
  setDetails(turn, pill, true, false);
}

/** Fetch what each memory changed and show it under the answer. */
export async function showEffects(turn, original, mode) {
  if (mode === "changed") return showChanged(turn, original);
  const pill = memoryPill(turn, mode === "changed" ? "Checking what your memories changed" : "Checking which memories I used");
  pill.disabled = true;
  pill.append(el("span", { className: "bar" }));
  let data;
  turn.off = new Set();
  // Names appear as each check finishes, as fast as Scoped Memory's chips (fairness: neither interface waits longer).
  for (;;) {
    try {
      data = await getJSON(`/api/effects/${turn.rn}${mode === "used" ? "?partial=true" : ""}`);
    } catch {
      pill.replaceChildren(svg("memory"), el("span", { textContent: "I couldn't check your memories this time" }));
      return;
    }
    if (data.done || mode !== "used") break;
    turn.effects = data.effects;
    turn.unchanged = data.unchanged;
    const box = turn.querySelector(".effects");
    box.hidden = !turn.effects.length && !turn.unchanged.length;
    if (!box.hidden) renderUsed(turn, box, el("div"));
    await wait(700);
  }
  turn.original = original;
  turn.effects = data.effects;
  turn.unchanged = data.unchanged || [];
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
    : count ? `${plural(count, "memory")} changed this answer` : "No clear change from your memories";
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
  // In the order of the memory list, like product citations: listing changed memories first would hand the baseline
  // Scoped Memory's own analysis (the review before the pilot, Nov 26).
  const order = id => state.memories.findIndex(m => m.id === id);
  for (const effect of [...turn.effects, ...turn.unchanged].sort((x, y) => order(x.memory_id) - order(y.memory_id))) {
    const memory = state.memories.find(m => m.id === effect.memory_id);
    const edit = el("button", { textContent: "Edit", className: "ghost", onclick: () => memory && editMemory(memory) });
    const remove = el("button", { textContent: "Remove", className: "ghost remove", onclick: () => memory && removeMemory(memory) });
    // "Not relevant here", like ChatGPT's per-memory "Not relevant": this answer only, the same step as Scoped Memory's
    // Use switch (decision 6, Nov 26). It does not carry to later answers in either interface.
    const notHere = el("button", { textContent: "Not relevant here", className: "ghost" });
    effect.input = { set checked(on) { notHere.textContent = on ? "Not relevant here" : "Use it here"; } };
    notHere.onclick = () => setUse(turn, effect, turn.off.has(effect.memory_id), "not_relevant");
    edit.setAttribute("aria-label", `Edit ${quote(effect.memory_text)}`);
    remove.setAttribute("aria-label", `Remove ${quote(effect.memory_text)}`);
    notHere.setAttribute("aria-label", `${quote(effect.memory_text)} is not relevant to this answer`);
    list.append(el("li", {}, el("strong", {}, svg("memory"), quote(effect.memory_text)), notHere, edit, remove));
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
    box.replaceChildren(el("p", { className: "label", textContent: "I found no clear change from your memories in this answer." }), unchanged, note);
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
  effect.fix = fix;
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
  // The server continues a reply from the answer on screen. With one memory off that answer is already here.
  if (off.length < 2) post(`/api/regenerate/${turn.rn}`, { exclude: [...turn.off] }).catch(() => {});
  if (!off.length) {
    banner.hidden = true;
    showAnswer(turn, turn.original, true);
    if (turn.colours) paint(turn);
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

/** The Fix menu, under the memory's line or at its highlighted phrase (anchor): the same actions in the same order. */
function toggleMenu(turn, effect, line, fix, anchor) {
  if (effect.closeMenu) {
    effect.closeMenu();
    (anchor || fix).focus();
    return;
  }
  logEvent({ event: "fix_opened", request_no: turn.rn, memory_id: effect.memory_id, source: anchor ? "highlight" : "line" });
  const outside = e => { if (!menu.contains(e.target) && e.target !== fix && e.target !== anchor) effect.closeMenu(); };
  effect.closeMenu = () => {
    menu.remove();
    fix.setAttribute("aria-expanded", "false");
    document.removeEventListener("click", outside);
    effect.closeMenu = null;
  };
  const choose = (action, run) => () => {
    logEvent({ event: "fix_chosen", request_no: turn.rn, memory_id: effect.memory_id, action });
    effect.closeMenu();
    run();
  };
  // One click saves the first suggested rule; the hint says what else it would stop and keep (checked on the server).
  const quick = el("li", {}, el("button", { disabled: true }, "Finding a situation", el("small", { textContent: "One moment." })));
  post(`/api/memories/${effect.memory_id}/quick`, { text: turn.text, request_no: turn.rn }).then(({ rule, stops, keeps }) => {
    if (!rule) return quick.remove();
    const hint = [stops.length ? `Also stops: ${stops.slice(0, 2).join("; ")}` : "",
      keeps.length ? `Keeps: ${keeps.slice(0, 2).join("; ")}` : ""].filter(Boolean).join(" ");
    quick.replaceChildren(el("button", { onclick: choose("quick_rule", () => saveRule(turn, effect, rule)) },
      `Not for ${lowerFirst(rule)}`, el("small", { textContent: hint || "Saved as a rule." })));
  }).catch(() => quick.remove());
  const item = (label, hint, action, run) =>
    el("li", {}, el("button", { onclick: choose(action, run) }, label, el("small", { textContent: hint })));
  const menu = el("ul", { className: "menu" },
    item("It's right", "Keep using this memory like this.", "its_right", () => {
      if (!line.querySelector(".kept")) line.querySelector(".what").append(el("div", { className: "kept", textContent: "✓ Kept" }));
    }),
    item("Not for this answer", "Leave it out here only.", "not_this_answer", () => setUse(turn, effect, false, "fix")),
    quick,
    item("Not for things like this", "Choose or write the situation yourself.", "not_things_like_this", () => openRuleEditor(turn, effect)),
    item("It's out of date", "Edit or remove this memory.", "out_of_date", () => {
      const memory = state.memories.find(m => m.id === effect.memory_id);
      if (memory) editMemory(memory);
    }));
  if (anchor) {
    const box = turn.getBoundingClientRect(), at = anchor.getBoundingClientRect();
    menu.classList.add("at-phrase");
    menu.style.top = `${at.bottom - box.top + 4}px`;
    menu.style.left = `${Math.max(0, Math.min(at.left - box.left, box.width - 340))}px`;
    turn.append(menu);
  } else {
    line.append(menu);
  }
  fix.setAttribute("aria-expanded", "true");
  menu.querySelector("button").focus();
  menu.onkeydown = e => { if (e.key === "Escape") toggleMenu(turn, effect, line, fix, anchor); };
  setTimeout(() => document.addEventListener("click", outside));
}
