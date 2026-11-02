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

const typeName = t => PAIR_TYPE_NAMES[t] || t;
const VERDICT = { yes: "Yes", no: "No", unsure: "Unsure" };

/** Where a failed pair selection stands: each run, what the participant is doing now, and why pairs are not
 * eligible. Shown while selection has failed, and afterwards when substitutes were used. */
function selectionBox(goTo) {
  const runs = study.selection_runs || [];
  const selection = study.selection || {};
  if (!runs.length || (runs.at(-1).ok && !runs.some(r => !r.ok) && !runs.at(-1).imbalance.length)) return "";
  const newPair = `p${(study.pairs || []).length}`;
  let now;
  if (study.phase === "add_pair") {
    now = `Waiting for the participant to write the new pair (${typeName(study.add_pair_type)}).`;
  } else if (study.phase === "judging" && !selection.ok) {
    const items = [`${newPair}-first`, `${newPair}-second`].flatMap(rid =>
      (study.candidates?.[rid] || []).map(mid => `${rid} ${mid}`));
    const done = new Set((study.judgments || []).filter(j => j.phase === "before").map(j => `${j.request_id} ${j.memory_id}`));
    now = `Waiting for the judgments of the new pair ${newPair}: ${items.filter(i => done.has(i)).length} of ${items.length} done.`;
  } else {
    now = `Selection run ${runs.length}: ${runs.at(-1).ok ? "passed" : "failed"}.`;
  }
  const history = el("ul", {}, ...runs.map((r, i) => el("li", { textContent: `Run ${i + 1} (${r.pairs} pairs): `
    + (r.ok ? "passed" : `failed, short of ${r.missing.map(typeName).join(", ")}`)
    + (r.imbalance.length ? `; substitutes: ${r.imbalance.map(x => `set ${x.set} uses ${x.substitute_pair_id} `
      + `(${typeName(x.substitute_type)}) for ${typeName(x.missing_type)}`).join("; ")}` : "") })));
  const box = el("div", { className: "warn selection", role: selection.ok ? "status" : "alert" },
    el("p", {}, el("strong", { textContent: now })), history);
  if (selection.ok) return box;

  const failing = selection.need_any_type ? null : new Set(selection.missing);
  // The failing types' pairs, or, when any type will do, every pair that is not eligible.
  const pairs = (selection.pairs || []).filter(p => (failing ? failing.has(p.pair_type) : !p.eligible));
  box.append(el("p", { textContent: selection.need_any_type
    ? "Even with eligible pairs of other types filling in, there are not 6 eligible pairs. Ask for one more pair of any type."
    : `Not enough eligible pairs of type ${selection.missing.map(typeName).join(", ")}. Ask for one more pair of that type. `
      + "If that pair is not eligible either, the next run fills the gap with an eligible pair of another type and records the imbalance." }),
  el("p", { className: "label", textContent: "A pair is eligible when its second request has a candidate judged No and one judged Yes." }),
  el("ul", { className: "pairs" }, ...pairs.map(p => el("li", {},
    el("strong", { textContent: `${p.pair_id} · ${typeName(p.pair_type)}` }),
    el("span", { textContent: `Second request: ${p.second_request}` }),
    el("span", { className: "label", textContent: p.eligible ? "Eligible" : `Not eligible: ${p.reason_not_selected}` }),
    p.second_candidates.length
      ? el("ul", {}, ...p.second_candidates.map(c => el("li", { textContent: `${c.text}: ${VERDICT[c.judgment] || "not judged"}` })))
      : el("span", { className: "label", textContent: "Retrieval picked no memory for this request." })))));
  if (study.phase === "waiting") {
    // Default to a short type that has not had an extra pair yet: the fallback starts once each short type has had one.
    const tried = new Set((study.pairs || []).slice(8).map(p => p.type));
    const short = [...selection.missing].sort((a, b) => tried.has(a) - tried.has(b));
    const types = selection.need_any_type ? Object.keys(PAIR_TYPE_NAMES) : [...short, ...Object.keys(PAIR_TYPE_NAMES)];
    const type = el("select", {}, ...[...new Set(types)].map(t => el("option", { value: t, textContent: typeName(t) })));
    box.append(row(el("label", { className: "check" }, "Type", type),
      el("button", { className: "primary", textContent: "Ask for one more pair",
        onclick: () => goTo({ phase: "add_pair", add_pair_type: type.value }) })));
  }
  return box;
}

async function openPanel() {
  if (study.participant) setStudy(await getJSON("/api/study"));  // judgments since the last screen change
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
      inStudy ? selectionBox(goTo) : "",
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
  code.focus({ preventScroll: true });  // keep the selection box, at the top, in view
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
