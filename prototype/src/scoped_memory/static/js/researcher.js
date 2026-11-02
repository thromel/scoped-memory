// Researcher panel (Ctrl+Shift+Y): start or resume a participant, move between steps, export, and edit prompts.

import { ApiError, del, getJSON, post, put } from "./api.js";
import { $, el, iconButton } from "./dom.js";
import { renderMemories } from "./memories.js";
import { openSettings } from "./settings.js";
import { VERSION_NAMES } from "./state.js";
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

function versionSelect(value) {
  return el("select", {}, ...Object.entries(VERSION_NAMES).map(([mode, label]) =>
    el("option", { value: mode, textContent: `${label} (${mode})`, selected: mode === value })));
}

function openPanel() {
  const inStudy = Boolean(study.participant);
  const code = el("input", { type: "text", value: study.participant || "" });
  const first = versionSelect(study.order?.[0] || "used");
  const second = versionSelect(study.order?.[1] || "changed");
  const swap = el("input", { type: "checkbox", checked: Boolean(study.swap) });
  const status = el("p", { className: "label" });
  status.setAttribute("aria-live", "polite");

  const goTo = async changes => {
    await patchStudy(changes);
    panel.close();
    render();
  };
  const start = el("button", { className: "primary", textContent: "Start or resume" });
  start.onclick = async () => {
    try {
      setStudy(await post("/api/study/start", { participant: code.value.trim(), order: [first.value, second.value], swap: swap.checked }));
    } catch (e) {
      status.textContent = e instanceof ApiError ? e.message : "Could not start the session.";
      return;
    }
    document.body.classList.add("study");
    await renderMemories();
    panel.close();
    render();
  };
  const leave = async () => {
    await post("/api/study/end");
    location.reload();
  };

  panel.replaceChildren(
    dialogHead("Researcher panel", panel),
    el("div", { className: "body", style: "display: flex; flex-direction: column; gap: 10px" },
      el("p", { className: "label", textContent: inStudy
        ? `Participant ${study.participant}: step ${study.step + 1} of ${STEPS}, ${study.phase}, request ${study.req_i + 1}. `
          + `Order: ${study.order.join(" then ")}.`
        : "No study session. The app is in free use." }),
      el("label", { className: "check" }, "Participant code", code),
      el("label", { className: "check" }, "First version", first),
      el("label", { className: "check" }, "Second version", second),
      el("label", { className: "check" }, swap, "Swap request sets (requests 7-12 go with the first version)"),
      el("p", { className: "label", textContent: "Order and swap apply to new participants. An existing code resumes where it stopped." }),
      row(start), status,
      inStudy ? row(
        el("button", { textContent: "Back one step", onclick: () => goTo({ step: Math.max(0, study.step - 1), phase: "tutorial", req_i: 0 }) }),
        el("button", { textContent: "Repeat this step", onclick: () => goTo({ phase: "tutorial", req_i: 0 }) }),
        el("button", { textContent: "Skip this step", onclick: () => { panel.close(); next(); } })) : "",
      row(
        el("button", { textContent: "Export log", onclick: () => { location.href = "/api/export"; } }),
        el("button", { textContent: "Model and display", onclick: () => { panel.close(); openSettings(); } }),
        el("button", { textContent: "Prompts", onclick: () => { panel.close(); openPrompts(); } }),
        inStudy ? el("button", { textContent: "Leave study mode", onclick: leave }) : "")));
  panel.showModal();
  code.focus();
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
