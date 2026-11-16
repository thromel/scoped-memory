// Boundary Cards (spec section 15.3): label a few requests "Use" or "Don't use", and I write the rule.

import { del, logEvent, post } from "./api.js";
import { $, el, iconButton, lowerFirst, quote, toast } from "./dom.js";
import { setUse } from "./effects.js";
import { renderMemories } from "./memories.js";
import { openRuleEditor } from "./rules.js";
import { state } from "./state.js";

export async function openCards(turn, effect, openedFrom) {
  const panel = $("#rule-editor");
  panel.hidden = false;
  const memoryId = effect.memory_id;
  const close = () => { panel.hidden = true; panel.replaceChildren(); };
  panel.onkeydown = e => { if (e.key === "Escape") close(); };

  const closeButton = iconButton("x", "Close");
  const body = el("div", { className: "cards-body" },
    el("p", { className: "status", textContent: "Making a few requests to sort" }), el("div", { className: "bar" }));
  panel.replaceChildren(
    el("div", { className: "actions", style: "justify-content: space-between; align-items: flex-start" },
      el("h2", { id: "rule-title", textContent: `Where else should I leave out ${quote(effect.memory_text)}?` }), closeButton),
    body);

  let sid = null;
  const skip = () => { if (sid) post(`/api/cards/${sid}/skip`); close(); };
  closeButton.onclick = skip;
  const writeOwn = el("button", { className: "link", textContent: "Write my own rule" });
  writeOwn.onclick = () => {
    logEvent({ event: "write_my_own_opened", request_no: turn.rn, memory_id: memoryId, cards_sid: sid });
    if (sid) post(`/api/cards/${sid}/skip`);
    openRuleEditor(turn, effect);
  };
  const skipLink = el("button", { className: "link", textContent: "Skip. Only this answer.", onclick: skip });

  let data;
  try {
    data = await post("/api/cards/start", { memory_id: memoryId, request_no: turn.rn, opened_from: openedFrom });
  } catch {
    body.replaceChildren(el("p", { className: "warn", textContent: "I couldn't make the cards right now." }),
      el("div", { className: "actions" }, writeOwn, skipLink));
    return;
  }
  sid = data.sid;

  const labels = {}, ms = {};
  const shownAt = performance.now();
  const list = el("ul", { className: "sort" });
  const cont = el("button", { className: "primary", textContent: "Continue", disabled: true });
  const ready = () => { cont.disabled = [...list.querySelectorAll("li[data-id]")].some(li => !labels[li.dataset.id]); };

  const row = (text, fixed) => {
    const li = el("li", {}, el("span", { textContent: text }));
    if (fixed) li.append(el("span", { className: "tag fixed", textContent: "Don't use" }));
    return li;
  };
  const addCards = cards => {
    for (const card of cards) {
      const li = row(card.text);
      li.dataset.id = card.id;
      const group = el("div", { className: "choice", role: "group" });
      group.setAttribute("aria-label", card.text);
      for (const [value, label] of [["use", "Use"], ["dont_use", "Don't use"]]) {
        const b = el("button", { textContent: label });
        b.setAttribute("aria-pressed", "false");
        b.onclick = () => {
          labels[card.id] = value;
          ms[card.id] = Math.round(performance.now() - shownAt);
          for (const x of group.children) x.setAttribute("aria-pressed", String(x === b));
          ready();
        };
        group.append(b);
      }
      li.append(group);
      list.append(li);
    }
    ready();
  };
  list.append(row(data.request, true));
  addCards(data.cards);
  const hint = el("p", { className: "label", textContent: `Should I use ${quote(effect.memory_text)} for these requests?` });
  body.replaceChildren(hint, list, el("div", { className: "actions" }, cont), el("div", { className: "actions" }, writeOwn, skipLink));

  cont.onclick = async () => {
    cont.disabled = true;
    cont.textContent = "Working";
    let out;
    try {
      out = await post(`/api/cards/${sid}/labels`, { labels, ms });
    } catch {
      cont.textContent = "Continue";
      ready();
      return;
    }
    if (out.extra) {
      hint.textContent = "Two more, to find the line:";
      addCards(out.extra);
      cont.textContent = "Continue";
      return;
    }
    showRule(out);
  };

  function showRule(out) {
    const listOf = items => {
      const ul = el("ul");
      for (const t of items) ul.append(el("li", {}, el("span", { textContent: t })));
      if (!items.length) ul.append(el("li", { className: "label", textContent: "Nothing yet." }));
      return ul;
    };
    const save = el("button", { className: "primary", textContent: "Save" });
    const edit = el("button", { textContent: "Edit wording" });
    const cancel = el("button", { textContent: "Cancel", onclick: skip });
    edit.onclick = () => {
      logEvent({ event: "write_my_own_opened", request_no: turn.rn, memory_id: memoryId, cards_sid: sid, from: "edit_wording" });
      openRuleEditor(turn, effect, out.rule);
    };
    save.onclick = async () => {
      await post(`/api/memories/${memoryId}/rules`, { text: out.rule, source: "cards", cards: out.cards });
      close();
      await renderMemories();
      if (!turn.off.has(memoryId)) setUse(turn, effect, false, "rule_saved");
      toast(`Rule saved. I won't use ${quote(effect.memory_text)} for ${lowerFirst(out.rule)}.`, async () => {
        const memory = state.memories.find(m => m.id === memoryId);
        const rule = memory?.rules?.find(r => r.text === out.rule);
        if (rule) {
          await del(`/api/memories/${memoryId}/rules/${rule.id}`);
          renderMemories();
        }
      });
    };
    body.replaceChildren(
      el("div", { className: "preview" },
        el("p", { className: "label", textContent: `Rule: not for ${lowerFirst(out.rule)}` }),
        out.labels_consistent ? "" : el("p", { className: "warn", textContent: "This rule may not fit all your answers. Check it, or edit the wording." }),
        el("h3", { textContent: "I'll stop using it for:" }), listOf(out.stop),
        el("h3", { textContent: "I'll keep using it for:" }), listOf(out.keep)),
      el("div", { className: "actions" }, save, edit, cancel));
    save.focus();
  }
}
