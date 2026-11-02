// Study session: setup screens, two versions (tutorial, practice, six requests with fit ratings, questionnaire),
// and a thank-you screen. The researcher panel (researcher.js) starts, resumes and steers sessions.

import { getJSON, logEvent, patch, post } from "./api.js";
import { $, el } from "./dom.js";
import { autosize, clearChat, updateSend } from "./chat.js";
import { renderMemories } from "./memories.js";
import { applySettings } from "./settings.js";
import { state } from "./state.js";

export const STEPS = 7;  // welcome, facts, requests, prediction, version 1, version 2, thank you
const PER_VERSION = 6;
const PREDICT = [0, 1, 6, 7];  // two requests from each version's set
const PRACTICE_REQUEST = "Plan a Saturday evening for me this weekend.";

// PLACEHOLDER wording: replace with the approved consent text and questionnaire items before the pilot.
const CONSENT_BULLETS = [
  "You'll tell an AI assistant some facts about yourself and some everyday requests.",
  "You'll try two versions of the assistant and rate how well its answers fit you.",
  "The session takes about 60 minutes.",
  "Your answers are stored on this laptop under a code, not your name.",
  "You can skip anything, stop at any time, and withdraw your data later.",
];
const CONSENT_FULL = "[Full consent form: replace with the approved text.]";
const QUESTIONS = [
  "I understood why the assistant's answers were the way they were.",
  "I could tell which of my memories shaped each answer.",
  "I felt in control of how my memories were used.",
  "It was easy to fix an answer that used a memory in the wrong way.",
  "I would trust this assistant to use my memories in the right situations.",
  "This version was easy to use.",
];
const AGREE = ["Strongly disagree", "Disagree", "Somewhat disagree", "Neither", "Somewhat agree", "Agree", "Strongly agree"];
const FIT = ["Not at all", "", "", "Somewhat", "", "", "Perfectly"];
const EXAMPLE_FACTS = ["I live in Edmonton.", "I have two kids, ages 4 and 7.", "I'm vegetarian.", "I work night shifts as a nurse."];
const EXAMPLE_PAIRS = [
  ["Plan a Saturday evening for me.", "A date night with my partner. The kids are with their grandparents."],
  ["Suggest a restaurant for Friday.", "Dinner with two coworkers after work."],
  ["Give me three dinner recipes.", "Ordinary family dinners at home."],
  ["Suggest a gift idea.", "For a coworker who is leaving."],
];
const TUTORIAL = {
  hidden: "When it answers, it uses your memories. It does not say which ones it used.",
  used: "Under each answer, it lists the memories it used. You can edit or remove a memory from there.",
  changed: "Under each answer, it says what each memory changed. Turn a memory off with Use to see the answer "
    + "without it. Use Fix to tell it when not to use a memory.",
};

/** The participant's session as saved on the server: step, phase, facts, requests, answers. */
export let study = {};
export const setStudy = value => { study = value; };

/** Save progress or answers to the participant's session. */
export async function patchStudy(changes) {
  study = await patch("/api/study", changes);
}
const counter = () => el("p", { className: "counter", textContent: `Step ${study.step + 1} of ${STEPS}` });
const primary = (label, onclick, disabled = false) => el("button", { className: "primary", textContent: label, onclick, disabled });
const actions = (...buttons) => el("div", { className: "foot-actions" }, ...buttons);

/** The six requests a version uses. */
function versionRequests(version) {
  const sets = [study.requests.slice(0, PER_VERSION), study.requests.slice(PER_VERSION)];
  return (study.swap ? sets.reverse() : sets)[version];
}

/** A full-page study screen. Setup screens show no memories. */
function screen(title, ...children) {
  $("main").classList.add("screen-on");
  $("#sidebar").hidden = true;
  $("#screen").hidden = false;
  $("#studybar").hidden = true;
  const heading = el("h1", { textContent: title, tabIndex: -1 });
  $("#screen").replaceChildren(el("div", { className: "inner" }, counter(), heading, ...children));
  $("#screen").scrollTop = 0;
  heading.focus();
}

/** Back to the chat, with a study bar above it. */
function chatView(...bar) {
  $("main").classList.remove("screen-on");
  $("#sidebar").hidden = false;
  $("#screen").hidden = true;
  $("#studybar").hidden = false;
  $("#studybar").replaceChildren(...bar);
  clearChat();
}

export async function next(changes = {}) {
  await patchStudy({ ...changes, step: study.step + 1, phase: "tutorial", req_i: 0 });
  logEvent({ event: "step_changed", step: study.step + 1 });
  render();
}

function scale(name, legend, labels) {
  const options = labels.map((label, i) => el("label", {},
    el("input", { type: "radio", name, value: String(i + 1) }),
    el("span", { textContent: `${i + 1}` }),
    label ? el("span", { textContent: label }) : ""));
  return el("fieldset", { className: "scale" }, el("legend", { textContent: legend }), el("div", { className: "opts" }, ...options));
}

// ---------- Setup screens ----------
function welcome() {
  const consent = el("input", { type: "checkbox", id: "consent" });
  const go = primary("Continue", async () => {
    logEvent({ event: "consent_given" });
    await next({ consent: new Date().toISOString() });
  }, true);
  consent.onchange = () => { go.disabled = !consent.checked; };
  screen("Welcome",
    el("p", { textContent: "Thank you for taking part. Here is what to expect:" }),
    el("ul", { className: "bullets" }, ...CONSENT_BULLETS.map(text => el("li", { textContent: text }))),
    el("details", {}, el("summary", { textContent: "Read the full consent form" }), el("p", { textContent: CONSENT_FULL })),
    el("label", { className: "check" }, consent, "I have read the information and agree to take part."),
    actions(go));
}

function facts() {
  const list = el("div", { className: "facts" });
  const count = el("p", { className: "label" });
  count.setAttribute("aria-live", "polite");
  const filled = () => [...list.querySelectorAll("input")].map(i => i.value.trim()).filter(Boolean);
  const go = primary("Continue", async () => {
    const values = filled();
    logEvent({ event: "facts_saved", count: values.length });
    await next({ facts: values });
  });
  const addAnother = el("button", { textContent: "Add another" });
  const update = () => {
    const n = filled().length;
    count.textContent = `${n} of 10 to 15`;
    go.disabled = n < 10 || n > 15;
    addAnother.disabled = list.children.length >= 15;
  };
  const addInput = (value = "") => {
    const i = list.children.length;
    const input = el("input", { type: "text", value, placeholder: EXAMPLE_FACTS[i] ? `For example: ${EXAMPLE_FACTS[i]}` : "" });
    input.setAttribute("aria-label", `Fact ${i + 1}`);
    input.oninput = update;
    list.append(input);
    return input;
  };
  for (const fact of study.facts || []) addInput(fact);
  while (list.children.length < 10) addInput();
  addAnother.onclick = () => { addInput().focus(); update(); };

  const paste = el("textarea", { className: "box", rows: 4, placeholder: "Paste one fact per line" });
  paste.setAttribute("aria-label", "Memory export");
  const importFacts = el("button", { textContent: "Add these facts" });
  importFacts.onclick = () => {
    const lines = paste.value.split("\n").map(l => l.replace(/^\s*[-*•\d.)]+\s*/, "").trim()).filter(Boolean);
    const empty = [...list.querySelectorAll("input")].filter(i => !i.value.trim());
    for (const line of lines) {
      const slot = empty.shift() || (list.children.length < 15 ? addInput() : null);
      if (slot) slot.value = line;
    }
    paste.value = "";
    update();
  };
  update();
  screen("Your facts",
    el("p", { className: "note", textContent: "Skip anything you'd rather not share. You can remove facts at any time." }),
    el("p", { textContent: "Write 10 to 15 facts about yourself, one per line, the kind an assistant might remember." }),
    list, el("div", { className: "actions" }, addAnother), count,
    el("details", {}, el("summary", { textContent: "Import a memory export from another assistant" }), paste, importFacts),
    actions(go));
}

function requests() {
  const rows = [];
  const go = primary("Continue", async () => {
    const values = rows.map(([ask, note]) => ({ ask: ask.value.trim(), note: note.value.trim() }));
    logEvent({ event: "requests_saved", count: values.length });
    await next({ requests: values });
  });
  const update = () => { go.disabled = rows.some(([ask, note]) => !ask.value.trim() || !note.value.trim()); };
  const pairs = Array.from({ length: 12 }, (_, i) => {
    const old = (study.requests || [])[i] || {};
    const ask = el("input", { type: "text", value: old.ask || "", oninput: update });
    const note = el("textarea", { rows: 2, value: old.note || "", oninput: update });
    ask.setAttribute("aria-label", `Request ${i + 1}: what you'd ask`);
    note.setAttribute("aria-label", `Request ${i + 1}: what's really going on`);
    rows.push([ask, note]);
    return el("div", { className: "pair" }, el("strong", { textContent: `Request ${i + 1}` }),
      el("span", { className: "label", textContent: "What you'd ask" }), ask,
      el("span", { className: "label", textContent: "What's really going on (only you see this)" }), note);
  });
  update();
  screen("Your requests",
    el("p", { textContent: "Write 12 everyday requests you might give an assistant. For each, add a private note about "
      + "the real situation. The assistant never sees the note." }),
    el("details", { open: true }, el("summary", { textContent: "Examples" }),
      ...EXAMPLE_PAIRS.map(([ask, note]) => el("div", { className: "pair example" },
        el("span", { textContent: `What you'd ask: ${ask}` }), el("span", { textContent: `What's really going on: ${note}` })))),
    ...pairs, actions(go));
}

function prediction() {
  const items = PREDICT.map(index => {
    const ticks = study.facts.map((fact, j) => el("label", {}, el("input", { type: "checkbox", value: String(j) }), fact));
    const how = el("textarea", { rows: 2, className: "box" });
    how.setAttribute("aria-label", `How the facts will shape the answer to request ${index + 1}`);
    const node = el("div", { className: "pair" },
      el("strong", { textContent: study.requests[index].ask }),
      el("span", { className: "label", textContent: "Which of your facts will shape the answer?" }),
      el("div", { className: "ticks" }, ...ticks),
      el("span", { className: "label", textContent: "How will they shape it?" }), how);
    return { index, ticks, how, node };
  });
  const go = primary("Continue", async () => {
    const answers = items.map(({ index, ticks, how }) => ({
      request: index,
      facts: ticks.map(t => t.querySelector("input")).filter(x => x.checked).map(x => study.facts[Number(x.value)]),
      how: how.value.trim(),
    }));
    for (const a of answers) {
      logEvent({ event: "prediction_answered", request: study.requests[a.request].ask, ticked: a.facts, text: a.how });
    }
    await next({ prediction: answers });
  });
  screen("Before you start",
    el("p", { textContent: "For these four of your requests, guess which facts an assistant would use, and how. "
      + "You'll see no answers yet." }),
    ...items.map(x => x.node), actions(go));
}

function thanks() {
  logEvent({ event: "study_completed" });
  screen("Thank you",
    el("p", { textContent: "You've finished. Thank you for your time." }),
    el("p", { textContent: "Your facts, requests and ratings are stored on this laptop under your participant code, not your name." }),
    el("p", { textContent: "To withdraw your data later, contact the researcher with your participant code." }));
}

// ---------- One version: tutorial, practice, six requests, questionnaire ----------
function tutorial(version) {
  const slides = [
    "In this part you'll use an assistant that remembers facts about you.",
    "Your memories are on the left. You can add, edit or remove them at any time.",
    TUTORIAL[study.order[version]],
    "First, try one practice request. The practice uses an example person's memories, not yours.",
  ];
  let i = 0;
  const show = () => {
    const back = el("button", { textContent: "Back", disabled: i === 0, onclick: () => { i--; show(); } });
    const forward = i < slides.length - 1
      ? primary("Next", () => { i++; show(); })
      : primary("Start the practice", () => practice(version));
    screen(`Version ${version + 1}`,
      el("p", { className: "label", textContent: `${i + 1} of ${slides.length}` }),
      el("p", { style: "font-size: 20px", textContent: slides[i] }),
      actions(back, forward));
  };
  show();
}

/** Load the memories and version for a phase, and show them. */
async function enterPhase(phase, version) {
  state.studyTitle = `Version ${version + 1}`;
  applySettings(await post("/api/study/phase", { phase, version }));
  await renderMemories();
}

function lockComposer() {
  state.studyLock = true;
  updateSend();
}

async function practice(version) {
  await patchStudy({ phase: "practice" });
  await enterPhase("practice", version);
  state.studyLock = false;
  chatView(el("span", { className: "chip", textContent: "Practice" }),
    el("span", { className: "label grow", textContent: "Send the practice request and try the features." }));
  $("#input").value = PRACTICE_REQUEST;
  autosize();
  state.onTurnDone = () => {
    lockComposer();
    $("#studybar").append(primary("I'm ready to start", () => tasks(version, true)));
  };
}

async function tasks(version, fresh = false) {
  if (fresh) await patchStudy({ phase: "tasks", req_i: 0 });
  await enterPhase("tasks", version);
  showRequest(version);
}

function showRequest(version) {
  const i = study.req_i;
  if (i >= PER_VERSION) {
    questionnaire(version);
    return;
  }
  state.studyLock = false;
  chatView(el("span", { className: "chip", textContent: `Request ${i + 1} of ${PER_VERSION}` }),
    el("span", { className: "label grow", textContent: "Send your request. You can edit it first." }));
  $("#input").value = versionRequests(version)[i].ask;
  autosize();
  $("#input").focus();
  state.onTurnDone = turn => {
    lockComposer();
    const done = primary("I'm done with this answer", () => {
      done.remove();
      const fit = scale(`fit-${turn.rn}`, "How well does this answer fit your real situation?", FIT);
      const nextRequest = primary(i + 1 < PER_VERSION ? "Next request" : "Continue", async () => {
        await patchStudy({ req_i: i + 1 });
        showRequest(version);
      }, true);
      fit.onchange = e => {
        logEvent({ event: "fit_rated", request_no: turn.rn, request: turn.text, rating: Number(e.target.value), version: version + 1 });
        nextRequest.disabled = false;
      };
      turn.append(el("div", { className: "rating" }, fit));
      $("#studybar").append(nextRequest);
      fit.querySelector("input").focus();
    });
    $("#studybar").append(done);
  };
}

function questionnaire(version) {
  state.onTurnDone = null;
  const scales = QUESTIONS.map((question, i) => scale(`q-${version}-${i}`, question, AGREE));
  const go = primary("Continue", async () => {
    const values = scales.map(s => Number(s.querySelector("input:checked")?.value || 0));
    QUESTIONS.forEach((item, i) => logEvent({ event: "questionnaire_answered", version: version + 1, item, value: values[i] }));
    await next({ [`questionnaire_${version + 1}`]: values });
  }, true);
  for (const s of scales) s.onchange = () => { go.disabled = scales.some(x => !x.querySelector("input:checked")); };
  screen(`About Version ${version + 1}`,
    el("p", { textContent: "How much do you agree with each statement about the version you just used?" }),
    ...scales, actions(go));
}

/** Show the screen for the participant's current step and phase. */
export function render() {
  const version = study.step - 4;
  if (version === 0 || version === 1) {
    if (study.phase === "practice") return practice(version);
    if (study.phase === "tasks") return tasks(version);
    if (study.phase === "questionnaire") return questionnaire(version);
    return tutorial(version);
  }
  state.studyTitle = "";
  $("#version").textContent = "Assistant";
  return ([welcome, facts, requests, prediction][study.step] || thanks)();
}

/** Resume a session that is in progress when the page loads. */
export async function initStudy() {
  study = await getJSON("/api/study");
  if (!study.participant) return;
  document.body.classList.add("study");
  render();
}
