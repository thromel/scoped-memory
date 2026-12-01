// The sidebar: memory list, editing, removing with undo, and the rules under each memory.

import { del, getJSON, post, put } from "./api.js";
import { $, el, iconButton, lowerFirst, quote, toast } from "./dom.js";
import { offerRedo } from "./chat.js";
import { state } from "./state.js";

/** Phones and narrow windows: the sidebar opens over the chat instead of squeezing it (app.css). */
export const narrow = () => matchMedia("(max-width: 760px)").matches;

export function setSidebar(open) {
  $("#sidebar").hidden = !open;
  $("#open-sidebar").hidden = open;
  (open ? $("#close-sidebar") : $("#open-sidebar")).focus();
}

export async function renderMemories() {
  // The list is rebuilt, so a focused Save, trash or Restore button is gone: keep keyboard focus on the same memory.
  const focusedId = document.activeElement?.closest?.("#memories li[data-id]")?.dataset.id;
  const inSidebar = $("#sidebar").contains(document.activeElement);
  state.memories = await getJSON("/api/memories");
  $("#mem-count").textContent = state.memories.length || "";
  const list = $("#memories");
  list.replaceChildren();
  if (!state.memories.length) list.append(el("li", { className: "label", textContent: "No memories yet." }));
  for (const memory of state.memories) list.append(memoryItem(memory));
  await renderRemoved();
  if (inSidebar && !$("#sidebar").contains(document.activeElement)) {
    ($(`#memories li[data-id="${focusedId}"] button`) || $("#show-add")).focus();
  }
}

/** Removed memories, newest first, each with Restore: the same in both interfaces, so a removal can be undone later. */
async function renderRemoved() {
  const removed = (await getJSON("/api/memories/removed").catch(() => [])).reverse();
  const box = $("#removed");
  box.hidden = !removed.length;
  box.querySelector("summary").textContent = `Removed (${removed.length})`;
  box.querySelector("ul").replaceChildren(...removed.map(memory => {
    const restore = el("button", { className: "link", textContent: "Restore" });
    restore.setAttribute("aria-label", `Restore ${quote(memory.text)}`);
    restore.onclick = async () => {
      if (restore.dataset.busy) return;  // restored twice, it would come back twice
      restore.dataset.busy = "1";  // (not disabled: see remove)
      try { await post("/api/memories/restore", memory); } finally { delete restore.dataset.busy; }
      await renderMemories();
      offerRedo();
    };
    return el("li", {}, el("span", { textContent: memory.text }), restore);
  }));
}

function memoryItem(memory) {
  const item = el("li");
  item.dataset.id = memory.id;
  const edit = iconButton("edit", `Edit ${quote(memory.text)}`);
  const remove = iconButton("trash", `Remove ${quote(memory.text)}`);
  edit.onclick = () => editMemory(memory);
  remove.onclick = async () => {
    if (remove.dataset.busy) return;  // a second delete would fail and replace the toast that has Undo
    remove.dataset.busy = "1";  // not disabled: that blurs the focused button and keyboard focus fell to the page
    try { await removeMemory(memory); } finally { delete remove.dataset.busy; }
  };
  item.append(el("div", { className: "mrow" }, el("span", { textContent: memory.text }), edit, remove));
  const rules = memory.rules || [];
  if (rules.length && state.mode === "changed") {  // rules exist only in the effect-line version
    const list = el("ul", { className: "rules" });
    for (const rule of rules) {
      const removeRuleButton = el("button", { className: "link", textContent: "Remove" });
      removeRuleButton.setAttribute("aria-label", `Remove rule "${rule.text}"`);
      removeRuleButton.onclick = () => removeRule(memory, rule);
      list.append(el("li", {}, el("span", { textContent: `Rule: not for ${lowerFirst(rule.text)}` }), removeRuleButton));
    }
    item.append(list);
  }
  return item;
}

export function editMemory(memory) {
  setSidebar(true);
  const item = $(`#memories li[data-id="${memory.id}"]`);
  if (!item) return;
  const box = el("textarea", { value: memory.text, rows: 3, className: "box" });
  box.setAttribute("aria-label", "Memory text");
  const save = el("button", { textContent: "Save", className: "primary" });
  const cancel = el("button", { textContent: "Cancel", onclick: renderMemories });
  const remove = el("button", { textContent: "Remove", className: "remove", onclick: () => removeMemory(memory) });
  save.onclick = async () => {
    const text = box.value.trim();
    if (!text || text === memory.text) return renderMemories();
    await put(`/api/memories/${memory.id}`, { text });
    await renderMemories();
    offerRedo();
    toast("Memory updated. Changes apply from the next answer.", async () => {
      await put(`/api/memories/${memory.id}`, { text: memory.text });
      renderMemories();
    });
  };
  item.replaceChildren(box, el("div", { className: "row" }, save, cancel, remove));
  item.scrollIntoView({ block: "nearest" });
  box.select();
}

export async function removeMemory(memory) {
  const count = (memory.rules || []).length;
  const rules = count === 1 ? "1 rule" : `${count} rules`;
  if (count && state.mode === "changed" && !confirm(`Remove ${quote(memory.text)} and its ${rules}?`)) return;
  const removed = await del(`/api/memories/${memory.id}`);
  await renderMemories();
  offerRedo();
  toast(`Removed ${quote(memory.text)}.`, async () => {
    await post("/api/memories/restore", removed);
    renderMemories();
  });
}

async function removeRule(memory, rule) {
  await del(`/api/memories/${memory.id}/rules/${rule.id}`);
  await renderMemories();
  toast(`Rule removed. I'll use ${quote(memory.text)} again for ${lowerFirst(rule.text)}.`, async () => {
    await post(`/api/memories/${memory.id}/rules`, { text: rule.text });
    renderMemories();
  });
}

function showAddRow(open) {
  $("#add-row").hidden = !open;
  $("#show-add").hidden = open;
  $("#show-add").setAttribute("aria-expanded", String(open));
  (open ? $("#new-memory") : $("#show-add")).focus();
}

export function initMemories() {
  $("#close-sidebar").onclick = () => setSidebar(false);
  $("#open-sidebar").onclick = () => {
    // Locked until a task's first answer (study.js): on a phone it would open as an overlay nothing in it can close.
    if (narrow() && $("#sidebar").inert) return toast("Your memories open after the first answer.");
    setSidebar(true);
  };
  addEventListener("keydown", e => {  // the overlay on a phone also closes with Escape
    if (e.key === "Escape" && narrow() && !$("#sidebar").hidden && !document.querySelector("dialog[open]")) setSidebar(false);
  });
  $("#show-add").onclick = () => showAddRow(true);
  $("#cancel-add").onclick = () => { $("#new-memory").value = ""; showAddRow(false); };
  $("#add-memory").onclick = async () => {
    const text = $("#new-memory").value.trim();
    if (!text) return $("#new-memory").focus();
    $("#add-memory").disabled = true;  // a double click must not add it twice
    try { await post("/api/memories", { text }); } finally { $("#add-memory").disabled = false; }
    $("#new-memory").value = "";
    await renderMemories();
    $("#new-memory").focus();
  };
}
