// Researcher panel (Ctrl+Shift+Y): start or resume a participant, counterbalancing, move between steps, export,
// and edit prompts.

import { ApiError, del, getJSON, post, put } from "./api.js";
import { $, el, iconButton } from "./dom.js";
import { renderMemories } from "./memories.js";
import { openSettings } from "./settings.js";
import { STEPS, next, patchStudy, render, setStudy, study } from "./study.js";

const panel = el("dialog", { id: "researcher" });
panel.setAttribute("aria-label", "Researcher panel");
const promptsDialog = el("dialog", { id: "prompts" });
promptsDialog.setAttribute("aria-labelledby", "prompts-title");

const row = (...children) => el("div", { className: "actions", style: "flex-wrap: wrap" }, ...children);

function dialogHead(title, dialog, id) {
  const close = iconButton("x", "Close");
  close.onclick = () => dialog.close();
  return el("div", { className: "head" }, el("h2", { id, textContent: title }), close);
}

const INTERFACE_NAMES = { memory_list: "Memory List", scoped_memory: "Scoped Memory" };
const PAIR_TYPE_NAMES = { other_people: "Involves other people", work_or_paid: "Someone else pays, or it is for work",
  personal_occasion: "A personal occasion" };

/** The counterbalancing cell picker, preset to the suggested next cell, and the completed counts per cell. */
async function cellPicker() {
  const { counts, cells, next: suggested } = await getJSON("/api/study/assignment");
  const select = el("select", {}, ...Object.entries(cells).map(([n, c]) => el("option", {
    value: n, selected: Number(n) === (study.cell || suggested),
    textContent: `${n}: ${INTERFACE_NAMES[c.first_interface]} first, ${c.swap ? "sets swapped" : "sets not swapped"}`,
  })));
  const listed = Object.entries(counts).map(([n, k]) => `cell ${n}: ${k}`).join(" · ");
  return { select, note: `Suggested next cell: ${suggested}. Completed participants per cell: ${listed}.` };
}

/** Shown when the 6 pairs could not be picked: ask the participant for one more pair of a missing type. */
function selectionAlert(goTo) {
  const missing = study.selection?.missing || [];
  const type = el("select", {}, ...missing.map(t => el("option", { value: t, textContent: PAIR_TYPE_NAMES[t] })));
  return el("div", { className: "warn", role: "alert" },
    el("p", { textContent: `Pair selection failed: not enough eligible pairs of type ${missing.map(t => PAIR_TYPE_NAMES[t]).join(", ")}. `
      + "Ask the participant to write one more pair of that type (no reason given); its two requests are then judged "
      + "and selection runs again." }),
    row(el("label", { className: "check" }, "Type", type),
      el("button", { className: "primary", textContent: "Ask for one more pair",
        onclick: () => goTo({ phase: "add_pair", add_pair_type: type.value }) })));
}

async function openPanel() {
  const inStudy = Boolean(study.participant);
  const code = el("input", { type: "text", value: study.participant || "" });
  const background = el("input", { type: "checkbox", checked: Boolean(study.ai_hci_background) });
  const sampleN = el("input", { type: "number", min: 1, value: 40, style: "width: 6em" });
  const status = el("p", { className: "label" });
  status.setAttribute("aria-live", "polite");
  const { select: cell, note } = await cellPicker();
  cell.disabled = inStudy;

  const goTo = async changes => {
    await patchStudy(changes);
    panel.close();
    render();
  };
  const start = el("button", { className: "primary", textContent: "Start or resume" });
  start.onclick = async () => {
    try {
      setStudy(await post("/api/study/start", {
        participant: code.value.trim(), cell: Number(cell.value), ai_hci_background: background.checked,
      }));
    } catch (e) {
      status.textContent = e instanceof ApiError ? e.message : "Could not start the session.";
      return;
    }
    document.body.classList.add("study");
    await renderMemories();
    panel.close();
    render();
  };
  background.onchange = () => { if (inStudy) patchStudy({ ai_hci_background: background.checked }); };
  const leave = async () => {
    await post("/api/study/end");
    location.reload();
  };
  const saveN = async () => { await put("/api/settings", { effect_sample_n: Number(sampleN.value) || 40 }); };

  panel.replaceChildren(
    dialogHead("Researcher panel", panel),
    el("div", { className: "body", style: "display: flex; flex-direction: column; gap: 10px" },
      inStudy && study.selection && !study.selection.ok ? selectionAlert(goTo) : "",
      el("p", { className: "label", textContent: inStudy
        ? `Participant ${study.participant}: step ${study.step + 1} of ${STEPS}, ${study.phase}, request ${study.req_i + 1}. `
          + `Cell ${study.cell}: ${INTERFACE_NAMES[study.first_interface]} first.`
        : "No study session. The app is in free use." }),
      el("label", { className: "check" }, "Participant code", code),
      el("label", { className: "check" }, "Counterbalancing cell", cell),
      el("p", { className: "label", textContent: note }),
      el("label", { className: "check" }, background, "Participant has an AI or HCI background"),
      el("p", { className: "label", textContent: "The cell applies to new participants. An existing code resumes where it stopped." }),
      row(start), status,
      inStudy ? row(
        el("button", { textContent: "Back one step", onclick: () => goTo({ step: Math.max(0, study.step - 1), phase: "tutorial", req_i: 0 }) }),
        el("button", { textContent: "Repeat this step", onclick: () => goTo({ phase: "tutorial", req_i: 0 }) }),
        el("button", { textContent: "Skip this step", onclick: () => { panel.close(); next(); } })) : "",
      el("label", { className: "check" }, "Effect-line sample size", sampleN),
      row(
        inStudy ? el("button", { textContent: "Export study data", onclick: async () => { await saveN(); location.href = "/api/export"; } }) : "",
        el("button", { textContent: "Export all participants", onclick: async () => { await saveN(); location.href = "/api/export/all"; } }),
        el("button", { textContent: "Model and display", onclick: () => { panel.close(); openSettings(); } }),
        el("button", { textContent: "Prompts", onclick: () => { panel.close(); openPrompts(); } }),
        inStudy ? el("button", { textContent: "Leave study mode", onclick: leave }) : "")));
  panel.showModal();
  code.focus();
  sampleN.value = (await getJSON("/api/settings")).effect_sample_n;
}

// ---------- Prompts editor ----------
function promptItem(prompt) {
  const box = el("textarea", { className: "box mono", value: prompt.text, rows: Math.min(18, prompt.text.split("\n").length + 2) });
  box.setAttribute("aria-label", prompt.label);
  const status = el("p", { className: "label" });
  status.setAttribute("aria-live", "polite");
  const tag = el("span", { className: "tag", textContent: "edited", hidden: !prompt.edited });
  const say = (text, isError = false) => {
    status.textContent = text;
    status.classList.toggle("error-text", isError);
  };
  const save = el("button", { className: "primary", textContent: "Save" });
  save.onclick = async () => {
    try {
      const { missing } = await put(`/api/prompts/${prompt.name}`, { text: box.value });
      const unused = missing.map(f => `{${f}}`).join(", ");
      say(missing.length ? `Saved. Note: it no longer uses ${unused}. Applies from the next answer.` : "Saved. Applies from the next answer.");
      tag.hidden = box.value.trim() === prompt.default.trim();
    } catch (e) {
      say(e.message, true);
    }
  };
  const reset = el("button", { textContent: "Reset to default" });
  reset.onclick = async () => {
    await del(`/api/prompts/${prompt.name}`);
    box.value = prompt.default;
    tag.hidden = true;
    say("Back to the default.");
  };
  const fields = prompt.fields.length
    ? el("p", { className: "label", textContent: `Fills in: ${prompt.fields.map(f => `{${f}}`).join(" ")}. Write {{ and }} for literal braces.` })
    : "";
  return el("details", { className: "pair" },
    el("summary", {}, el("strong", { textContent: prompt.label }), " ", tag),
    el("p", { className: "label", textContent: prompt.about }),
    fields, box, el("div", { className: "actions" }, save, reset), status);
}

async function openPrompts() {
  const prompts = await getJSON("/api/prompts");
  promptsDialog.replaceChildren(
    dialogHead("Prompts", promptsDialog, "prompts-title"),
    el("div", { className: "body", style: "display: flex; flex-direction: column; gap: 8px" },
      el("p", { className: "label", textContent: "Every prompt the app sends. Edits apply to all participants from the next "
        + "answer, and each request logs which prompt version it used." }),
      ...prompts.map(promptItem)));
  promptsDialog.showModal();
}

export function initResearcher() {
  document.body.append(panel, promptsDialog);
  addEventListener("keydown", e => {
    if (e.ctrlKey && e.shiftKey && e.code === "KeyY") {
      e.preventDefault();
      if (panel.open) panel.close();
      else openPanel();
    }
  });
}
