// The rule editor: choose a situation, check which requests it covers, save.

import { del, post } from "./api.js";
import { $, el, iconButton, lowerFirst, quote, toast } from "./dom.js";
import { setUse } from "./effects.js";
import { removeMemory, renderMemories } from "./memories.js";
import { state } from "./state.js";

const WHO = ["Just me", "Me and others", "Only others"];
const OWN_RULE = "__own";
const TOO_BROAD = 0.8;  // share of preview requests above which the rule probably means "remove the memory"

/** Save a rule on the memory, leave the memory out of this answer, and offer Undo. */
export async function saveRule(turn, effect, text) {
  const memoryId = effect.memory_id;
  await post(`/api/memories/${memoryId}/rules`, { text });
  await renderMemories();
  if (!turn.off.has(memoryId)) setUse(turn, effect, false, "rule_saved");
  toast(`Rule saved. I won't use ${quote(effect.memory_text)} for ${lowerFirst(text)}.`, async () => {
    const memory = state.memories.find(m => m.id === memoryId);
    const rule = memory?.rules?.find(r => r.text === text);
    if (rule) {
      await del(`/api/memories/${memoryId}/rules/${rule.id}`);
      renderMemories();
    }
  });
}

export async function openRuleEditor(turn, effect) {
  const panel = $("#rule-editor");
  panel.hidden = false;
  const memoryId = effect.memory_id;
  const draft = { rule: "", who: "", items: null };

  const cards = el("div", { className: "cards" }, el("p", { className: "status", textContent: "Writing suggestions" }));
  const own = el("textarea", { className: "box", rows: 2, placeholder: "For example: dinners with friends", hidden: true });
  own.setAttribute("aria-label", "Your own rule");
  const preview = el("div", { className: "preview" });
  preview.setAttribute("aria-live", "polite");
  const save = el("button", { className: "primary", textContent: "Save rule", disabled: true });
  const close = () => { panel.hidden = true; panel.replaceChildren(); };
  const cancel = el("button", { textContent: "Cancel", onclick: close });
  const who = el("div", { className: "choice", role: "group" });
  who.setAttribute("aria-label", "Who is this for?");
  panel.onkeydown = e => { if (e.key === "Escape") close(); };

  const ruleText = () => draft.rule + (draft.who ? ` (${draft.who})` : "");
  const pick = text => {
    draft.rule = text;
    for (const card of cards.querySelectorAll(".card")) card.setAttribute("aria-pressed", String(card.dataset.rule === text));
    check();
  };

  for (const label of WHO) {
    const choice = `for ${label.toLowerCase()}`;
    const button = el("button", { textContent: label });
    button.setAttribute("aria-pressed", "false");
    button.onclick = () => {
      draft.who = draft.who === choice ? "" : choice;
      for (const b of who.children) b.setAttribute("aria-pressed", String(draft.who === `for ${b.textContent.toLowerCase()}`));
      if (draft.rule) check();
    };
    who.append(button);
  }

  let latestCheck = 0;
  async function check() {
    const thisCheck = ++latestCheck;
    save.disabled = true;
    preview.replaceChildren(
      el("p", { className: "status", textContent: "Checking which requests this rule changes" }), el("div", { className: "bar" }));
    try {
      const { items } = await post(`/api/memories/${memoryId}/preview`, { text: ruleText(), request_no: turn.rn });
      if (thisCheck !== latestCheck) return;  // a newer check started
      draft.items = items;
      renderPreview();
    } catch {
      preview.replaceChildren(el("p", { className: "warn", textContent: "I couldn't check this rule right now. You can still save it." }));
      save.disabled = false;
    }
  }

  function previewList(stop) {
    const list = el("ul");
    for (const item of draft.items.filter(x => x.stop === stop)) {
      const wrong = el("button", { className: "link", textContent: "Wrong?", onclick: () => fixWrong(item) });
      wrong.setAttribute("aria-label", `Wrong? ${item.text}`);
      const tag = item.example || item.current
        ? el("span", { className: "tag", textContent: item.example ? "example" : "this request" }) : "";
      list.append(el("li", {}, el("span", { textContent: item.text }), tag, wrong));
    }
    if (!list.children.length) list.append(el("li", { className: "label", textContent: "Nothing yet." }));
    return list;
  }

  function renderPreview() {
    const items = draft.items;
    const ownStops = items.filter(x => x.stop && !x.example).length;
    const share = items.filter(x => x.stop).length / Math.max(items.length, 1);
    const parts = [
      el("p", { className: "label", textContent: `Rule: not for ${lowerFirst(ruleText())}` }),
      el("h3", { textContent: "I'll stop using it for:" }), previewList(true),
      el("h3", { textContent: "I'll keep using it for:" }), previewList(false),
    ];
    if (share >= TOO_BROAD) {
      const remove = el("button", { className: "remove", textContent: "Remove the memory" });
      remove.onclick = () => {
        close();
        const memory = state.memories.find(m => m.id === memoryId);
        if (memory) removeMemory(memory);
      };
      parts.unshift(el("div", { className: "warn" },
        el("p", { textContent: "This rule would stop using the memory for most requests. Did you mean to remove the memory?" }),
        el("div", { className: "actions" }, remove)));
    } else if (items.some(x => x.current && !x.stop)) {
      parts.unshift(el("p", { className: "warn",
        textContent: "This rule doesn't cover this request. You can save it anyway or edit it." }));
    } else if (!ownStops) {
      parts.unshift(el("p", { className: "warn",
        textContent: "This rule wouldn't change any of your requests yet. You can save it anyway or edit it." }));
    }
    preview.replaceChildren(...parts);
    save.disabled = false;
    save.textContent = !ownStops && share < TOO_BROAD ? "Save anyway" : "Save rule";
  }

  /** The person says a request is on the wrong side: reword the rule, then check again. */
  async function fixWrong(item) {
    preview.prepend(el("p", { className: "status", textContent: "Adjusting the rule" }));
    try {
      const { rule } = await post(`/api/memories/${memoryId}/fix-rule`,
        { text: draft.rule, request: item.text, should_stop: !item.stop });
      draft.rule = rule;
      const selected = cards.querySelector('.card[aria-pressed="true"]');
      if (selected && selected.dataset.rule !== OWN_RULE) {
        selected.dataset.rule = rule;
        selected.textContent = rule;
      } else {
        own.value = rule;
      }
    } catch { /* keep the wording; the preview still updates */ }
    check();
  }

  save.onclick = async () => {
    const text = ruleText();
    close();
    await saveRule(turn, effect, text);
  };

  const closeButton = iconButton("x", "Close");
  closeButton.onclick = close;
  panel.replaceChildren(
    el("div", { className: "actions", style: "justify-content: space-between; align-items: flex-start" },
      el("h2", { id: "rule-title", textContent: `When should I not use ${quote(effect.memory_text)}?` }), closeButton),
    el("p", { className: "label", textContent: "Choose the situations." }), cards, own,
    el("p", { className: "label", textContent: "Who is this for? (optional)" }), who,
    preview, el("div", { className: "actions" }, save, cancel));

  let suggestions = [];
  try {
    ({ rules: suggestions } = await post(`/api/memories/${memoryId}/suggest`, { text: turn.text, request_no: turn.rn }));
  } catch { /* the editor still works with "Write my own" */ }
  cards.replaceChildren();
  if (!suggestions.length) cards.append(el("p", { className: "label", textContent: "Suggestions aren't available right now." }));
  for (const suggestion of suggestions) {
    const card = el("button", { className: "card", textContent: suggestion });
    card.dataset.rule = suggestion;
    card.setAttribute("aria-pressed", "false");
    card.onclick = () => { own.hidden = true; pick(card.dataset.rule); };
    cards.append(card);
  }
  const ownCard = el("button", { className: "card", textContent: "Write my own" });
  ownCard.dataset.rule = OWN_RULE;
  ownCard.setAttribute("aria-pressed", "false");
  ownCard.onclick = () => {
    for (const card of cards.querySelectorAll(".card")) card.setAttribute("aria-pressed", String(card === ownCard));
    own.hidden = false;
    own.focus();
  };
  own.onchange = () => {
    if (own.value.trim()) {
      draft.rule = own.value.trim();
      check();
    }
  };
  cards.append(ownCard);
  (cards.querySelector(".card") || own).focus();
}
