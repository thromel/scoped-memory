// Researcher panel (Ctrl+Shift+Y): start or resume a participant, counterbalancing, move between steps, the
// template pre-test, export, and edit prompts.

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

/** Shown when fewer than 8 task sets match the participant's answers. */
function assignmentAlert(goTo) {
  const matched = study.assignment?.matched?.length ?? 0;
  return el("div", { className: "warn", role: "alert" },
    el("p", { textContent: `Only ${matched} task sets match this participant's answers; 8 are needed (4 per assistant). `
      + "Check task_sets.json, or send the participant back to the questionnaire." }),
    row(el("button", { className: "primary", textContent: "Back to the questionnaire",
      onclick: () => goTo({ step: 1, phase: "tutorial" }) })));
}

/** The template pre-test: run it, follow its progress, download the results. */
function pretestBox() {
  const status = el("p", { className: "label" });
  status.setAttribute("aria-live", "polite");
  const file = (label, name) => el("button", { textContent: label, hidden: true,
    onclick: () => { location.href = `/api/pretest/${name}`; } });
  // The results, and the label sheet and its key for checking the outcome judge (section 16.2).
  const downloads = [file("Results", "results.csv"), file("Label sheet", "applied_label_sheet.csv"),
    file("Label key", "applied_label_key.csv")];
  const runButton = el("button", { textContent: "Run template pre-test" });
  const show = async () => {
    const p = await getJSON("/api/pretest");
    const noise = p.noise_rate === "" || p.noise_rate === undefined ? "" : ` Judge flip rate ${p.noise_rate}.`;
    status.textContent = p.running ? `Running: ${p.done} of ${p.total || "?"} runs.`
      : p.error ? `Failed: ${p.error}` : p.results ? `Results ready.${noise}` : "Every task set, 10 runs per task, no participants.";
    for (const d of downloads) d.hidden = !p.results || p.running;
    runButton.disabled = p.running;
    if (p.running && panel.open) setTimeout(show, 2000);
  };
  runButton.onclick = async () => { await post("/api/pretest"); show(); };
  show();
  return el("div", {}, row(runButton, ...downloads), status);
}

async function openPanel() {
  if (study.participant) setStudy(await getJSON("/api/study"));  // answers since the last screen change
  const inStudy = Boolean(study.participant);
  const code = el("input", { type: "text", value: study.participant || "" });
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
        participant: code.value.trim(), cell: Number(cell.value),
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
  const leave = async () => {
    await post("/api/study/end");
    location.reload();
  };
  const saveN = async () => { await put("/api/settings", { effect_sample_n: Number(sampleN.value) || 40 }); };

  panel.replaceChildren(
    dialogHead("Researcher panel", panel),
    el("div", { className: "body", style: "display: flex; flex-direction: column; gap: 10px" },
      inStudy && study.assignment && !study.assignment.ok ? assignmentAlert(goTo) : "",
      el("p", { className: "label", textContent: inStudy
        ? `Participant ${study.participant}: step ${study.step + 1} of ${STEPS}, ${study.phase}, task ${(study.task_i || 0) + 1}. `
          + `Cell ${study.cell}: ${INTERFACE_NAMES[study.first_interface]} first.`
        : "No study session. The app is in free use." }),
      el("label", { className: "check" }, "Participant code", code),
      el("label", { className: "check" }, "Counterbalancing cell", cell),
      el("p", { className: "label", textContent: note }),
      el("p", { className: "label", textContent: "The cell applies to new participants. An existing code resumes where it stopped." }),
      row(start), status,
      inStudy ? row(
        el("button", { textContent: "Back one step", onclick: () => goTo({ step: Math.max(0, study.step - 1), phase: "tutorial", task_i: 0 }) }),
        el("button", { textContent: "Repeat this step", onclick: () => goTo({ phase: "tutorial", task_i: 0 }) }),
        el("button", { textContent: "Skip this step", onclick: () => { panel.close(); next(); } })) : "",
      pretestBox(),
      el("label", { className: "check" }, "Effect-line sample size", sampleN),
      row(
        inStudy ? el("button", { textContent: "Export study data", onclick: async () => { await saveN(); location.href = "/api/export"; } }) : "",
        el("button", { textContent: "Export all participants", onclick: async () => { await saveN(); location.href = "/api/export/all"; } }),
        el("button", { textContent: "Model and display", onclick: () => { panel.close(); openSettings(); } }),
        el("button", { textContent: "Prompts", onclick: () => { panel.close(); openPrompts(); } }),
        inStudy ? el("button", { textContent: "Leave study mode", onclick: leave }) : "")));
  panel.showModal();
  code.focus({ preventScroll: true });  // keep an alert, at the top, in view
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
