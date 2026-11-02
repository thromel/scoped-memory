// Study session: setup screens, judgments before the task, two interfaces (tutorial, practice, six requests with fit
// ratings, questionnaire), judgments after the task, and a thank-you screen. The researcher panel (researcher.js)
// starts, resumes and steers sessions. Participants only see "Assistant A" and "Assistant B".

import { getJSON, logEvent, patch, post, put } from "./api.js";
import { $, el } from "./dom.js";
import { autosize, clearChat, updateSend } from "./chat.js";
import { renderMemories } from "./memories.js";
import { applySettings } from "./settings.js";
import { state } from "./state.js";

// welcome, facts, requests, judgments before, Assistant A, Assistant B, judgments after, thank you
export const STEPS = 8;
const STEP = { welcome: 0, facts: 1, requests: 2, before: 3, first: 4, second: 5, after: 6, thanks: 7 };
const PAIRS = 8;
const PER_INTERFACE = 6;
const PRACTICE_REQUEST = "Plan a Saturday evening for me this weekend.";
const NAMES = ["Assistant A", "Assistant B"];  // by position in the session, whichever interface it is

const CONSENT_BULLETS = [
  "You'll be trying two versions of an AI assistant for everyday planning.",
  "You'll tell the assistant some facts about yourself and some everyday requests, and rate how well its answers fit you.",
  "The session takes about 70 minutes.",
  "Your answers are stored on a secure university server under a code, not your name.",
  "You can skip anything, stop at any time, and withdraw your data later.",
];
// Pair types: label, what fits, and example requests shown as placeholders.
const PAIR_TYPES = {
  other_people: {
    label: "Involves other people",
    about: "Something you do with or for other people: your family, a partner, friends.",
    first: "Plan a Saturday evening for me.", second: "Plan a Friday evening for me.",
  },
  work_or_paid: {
    label: "Someone else pays, or it is for work",
    about: "Your employer, a client or someone else is paying, or it is part of your job.",
    first: "Book a hotel for my conference trip.", second: "Find a hotel for a training course.",
  },
  personal_occasion: {
    label: "A personal occasion",
    about: "A special day or event: a birthday, an anniversary, a celebration.",
    first: "Suggest a gift for my partner's birthday.", second: "Suggest a gift for our anniversary.",
  },
};
// Pairs 1-6 have a set type (2 of each); pairs 7 and 8 are the participant's choice.
const PAIR_SLOTS = ["other_people", "other_people", "work_or_paid", "work_or_paid", "personal_occasion",
  "personal_occasion", null, null];
const AGREE = ["Strongly disagree", "Disagree", "Somewhat disagree", "Neither", "Somewhat agree", "Agree", "Strongly agree"];
const FIT = ["Not at all", "", "", "Somewhat", "", "", "Perfectly"];
// NASA-TLX (raw): name, standard definition, and the labels at 0 and 100.
const TLX = [
  ["Mental demand", "How mentally demanding was the task?", "Very low", "Very high"],
  ["Physical demand", "How physically demanding was the task?", "Very low", "Very high"],
  ["Temporal demand", "How hurried or rushed was the pace of the task?", "Very low", "Very high"],
  ["Performance", "How successful were you in accomplishing what you were asked to do?", "Perfect", "Failure"],
  ["Effort", "How hard did you have to work to accomplish your level of performance?", "Very low", "Very high"],
  ["Frustration", "How insecure, discouraged, irritated, stressed, and annoyed were you?", "Very low", "Very high"],
];
const EXAMPLE_FACTS = ["I live in Edmonton.", "I have two kids, ages 4 and 7.", "I'm vegetarian.", "I work night shifts as a nurse."];
const EXAMPLE_PAIRS = [
  ["Plan a Saturday evening for me.", "A date night with my partner. The kids are with their grandparents."],
  ["Suggest a restaurant for Friday.", "Dinner with two coworkers after work."],
  ["Give me three dinner recipes.", "Ordinary family dinners at home."],
  ["Suggest a gift idea.", "For a coworker who is leaving."],
];
const EXAMPLE_PAIR = [
  ["Plan a Saturday evening for me.", "Date night with my partner. The kids are with their grandparents."],
  ["Plan a Friday evening for me.", "Dinner with my partner. The kids are at a sleepover."],
];
// The two tutorials have the same slides and about the same length; only this slide differs.
const TUTORIAL = {
  used: "Under each answer, it lists the memories it used. Next to each one, you can edit it, remove it, "
    + "or tell it not to use that memory again.",
  changed: "Under each answer, it says what each memory changed. Use turns a memory off for that answer, "
    + "and Fix tells it when not to use a memory.",
};
const JUDGMENTS = [["yes", "Yes"], ["no", "No"], ["unsure", "Unsure"]];

/** The participant's session as saved on the server: step, phase, facts, requests, answers. */
export let study = {};
export const setStudy = value => { study = value; };

/** Save progress to the participant's session. */
export async function patchStudy(changes) {
  study = await patch("/api/study", changes);
}
const counter = () => el("p", { className: "counter", textContent: `Step ${study.step + 1} of ${STEPS}` });
const primary = (label, onclick, disabled = false) => el("button", { className: "primary", textContent: label, onclick, disabled });
const actions = (...buttons) => el("div", { className: "foot-actions" }, ...buttons);
const modeOf = version => ({ memory_list: "used", scoped_memory: "changed" })[study.order[version]];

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

/** Back to the chat, with a study bar above it. clear empties the conversation on screen. */
function chatView(clear, ...bar) {
  $("main").classList.remove("screen-on");
  $("#sidebar").hidden = false;
  $("#screen").hidden = true;
  $("#studybar").hidden = false;
  $("#studybar").replaceChildren(...bar);
  if (clear) clearChat();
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
async function welcome() {
  const consent = el("input", { type: "checkbox", id: "consent" });
  const go = primary("Continue", async () => {
    logEvent({ event: "consent_given" });
    await next({ consent: new Date().toISOString() });
  }, true);
  consent.onchange = () => { go.disabled = !consent.checked; };
  const full = el("p", { className: "consent-text" });
  screen("Welcome",
    el("p", { textContent: "Thank you for taking part. Here is what to expect:" }),
    el("ul", { className: "bullets" }, ...CONSENT_BULLETS.map(text => el("li", { textContent: text }))),
    el("details", {}, el("summary", { textContent: "Read the full consent form" }), full),
    el("label", { className: "check" }, consent, "I have read the information and agree to take part."),
    actions(go));
  const { text } = await getJSON("/api/study/consent");
  full.textContent = text.replace(/<!--[\s\S]*?-->/g, "").trim();  // study/consent.md, shown as plain text
}

function facts() {
  const list = el("div", { className: "facts" });
  const count = el("p", { className: "label" });
  count.setAttribute("aria-live", "polite");
  const filled = () => [...list.querySelectorAll("input")].map(i => i.value.trim()).filter(Boolean);
  const go = primary("Continue", async () => {
    const values = filled();
    study = await put("/api/study/facts", { facts: values });
    await next();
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

function requestFields(label, hint, old, n, onInput) {
  const ask = el("input", { type: "text", value: old?.ask || "", oninput: onInput });
  const note = el("textarea", { rows: 2, value: old?.note || "", oninput: onInput });
  ask.setAttribute("aria-label", `Pair ${n}, ${label.toLowerCase()}: what you'd ask`);
  note.setAttribute("aria-label", `Pair ${n}, ${label.toLowerCase()}: what's really going on`);
  const node = el("div", { className: "half" }, el("strong", { textContent: label }),
    hint ? el("span", { className: "label", textContent: hint }) : "",
    el("span", { className: "label", textContent: "What you'd ask the assistant" }), ask,
    el("span", { className: "label", textContent: "What's really going on (only you see this)" }), note);
  return { ask, note, node };
}

const typeNote = type => el("div", { className: "type" },
  el("strong", { textContent: PAIR_TYPES[type].label }), el("span", { textContent: PAIR_TYPES[type].about }));

/** One pair card. With a type, the type is set and shown; without one, the participant picks it. */
function pairCard(n, old, update, fixedType = null) {
  const first = requestFields("First request", "", old?.first, n, update);
  const second = requestFields("Second request", "A similar situation on another day.", old?.second, n, update);
  let chosen = fixedType || old?.type || "";
  const placeholders = () => {
    if (!chosen) return;
    first.ask.placeholder = `For example: ${PAIR_TYPES[chosen].first}`;
    second.ask.placeholder = `For example: ${PAIR_TYPES[chosen].second}`;
  };
  let typeNode;
  if (fixedType) {
    typeNode = typeNote(fixedType);
  } else {
    typeNode = el("fieldset", { className: "types" }, el("legend", { textContent: "Choose the type of this pair" }),
      ...Object.entries(PAIR_TYPES).map(([value, t]) => el("label", {},
        el("input", { type: "radio", name: `pair-type-${n}`, value, checked: chosen === value,
          onchange: () => { chosen = value; placeholders(); update(); } }),
        el("span", {}, el("strong", { textContent: t.label }), el("small", { textContent: t.about })))));
  }
  placeholders();
  const node = el("div", { className: "pair" }, el("strong", { textContent: `Pair ${n}` }), typeNode, first.node, second.node);
  const value = () => ({
    type: chosen,
    first: { ask: first.ask.value.trim(), note: first.note.value.trim() },
    second: { ask: second.ask.value.trim(), note: second.note.value.trim() },
  });
  const filled = () => chosen && [first, second].every(r => r.ask.value.trim() && r.note.value.trim());
  return { node, value, filled };
}

const examples = () => {
  const example = ([ask, note]) => el("div", { className: "pair example" },
    el("span", { textContent: `What you'd ask: ${ask}` }), el("span", { textContent: `What's really going on: ${note}` }));
  return el("details", { open: true }, el("summary", { textContent: "Examples" }),
    ...EXAMPLE_PAIRS.map(example),
    el("div", { className: "pair example" }, el("strong", { textContent: "An example pair" }),
      el("span", { textContent: `First request: ${EXAMPLE_PAIR[0][0]} (${EXAMPLE_PAIR[0][1]})` }),
      el("span", { textContent: `Second request: ${EXAMPLE_PAIR[1][0]} (${EXAMPLE_PAIR[1][1]})` })));
};

function requests() {
  const cards = [];
  const status = el("p", { className: "label" });
  status.setAttribute("aria-live", "polite");
  const go = primary("Continue", async () => {
    go.disabled = true;
    go.textContent = "Saving";
    study = await put("/api/study/pairs", { pairs: cards.map(c => c.value()) });
    await next();
  });
  const update = () => {
    const left = cards.filter(c => !c.filled()).length;
    status.textContent = left ? `${left} of ${PAIRS} pairs still need every field.` : "All pairs are filled in.";
    go.disabled = left > 0;
  };
  PAIR_SLOTS.forEach((type, i) => cards.push(pairCard(i + 1, (study.pairs || [])[i], update, type)));
  update();
  screen("Your requests",
    el("p", { textContent: `Write ${PAIRS} pairs of everyday requests you might give an assistant. The two requests `
      + "in a pair are similar situations on different days. For each request, add a private note about the real "
      + "situation. The assistant never sees the notes." }),
    el("p", { className: "note", textContent: "Write each request the way you'd type it to an assistant, for "
      + "example \"Recommend a laptop for me.\" Put the details of your situation in the note." }),
    examples(), ...cards.map(c => c.node), status, actions(go));
}

/** One more pair of a type the researcher chose, when the 6 pairs could not be picked. */
function addPair() {
  const n = (study.pairs || []).length + 1;
  const go = primary("Continue", async () => {
    go.disabled = true;
    study = await post("/api/study/pairs/add", card.value());
    render();
  }, true);
  const card = pairCard(n, null, () => { go.disabled = !card.filled(); }, study.add_pair_type);
  screen("One more pair",
    el("p", { textContent: "Please write one more pair of similar requests, with a private note for each." }),
    examples(), card.node, actions(go));
}

function waiting() {
  screen("Thank you", el("p", { textContent: "Please let the researcher know that you have reached this point." }));
}

// ---------- Judgments of candidate memories (steps 4 and 7) ----------
async function judgments(phase) {
  const { items, done } = await getJSON(`/api/study/judgments/${phase}`);
  let order = done;
  const total = items.length;
  const pending = items.map((item, i) => ({ ...item, n: i + 1 })).filter(item => item.memories.length);
  const finish = async () => {
    if (phase === "after") return next();
    study = await post("/api/study/select");  // invisible to the participant
    return study.selection.ok ? next() : render();
  };
  const showRequest = () => {
    const item = pending.shift();
    if (!item) return finish();
    const showMemory = () => {
      const memory = item.memories.shift();
      if (!memory) return showRequest();
      const shown = performance.now();
      const answer = judgment => async () => {
        for (const b of buttons) b.disabled = true;
        await post("/api/study/judgments", {
          phase, request_id: item.request_id, memory_id: memory.id, judgment,
          response_time_ms: Math.round(performance.now() - shown), order_index: order++,
        });
        showMemory();
      };
      const buttons = JUDGMENTS.map(([value, label]) => el("button", { textContent: label, onclick: answer(value) }));
      screen("Your requests and memories",
        el("p", { className: "label", textContent: `Request ${item.n} of ${total}` }),
        el("div", { className: "pair" },
          el("span", { className: "label", textContent: "What you'd ask" }), el("strong", { textContent: item.text }),
          el("span", { className: "label", textContent: "What's really going on" }), el("span", { textContent: item.private_note })),
        el("div", { className: "pair judge" },
          el("span", { className: "label", textContent: "Memory" }), el("strong", { textContent: memory.text }),
          el("p", { textContent: "Should this memory shape the answer to this request?" }),
          el("div", { className: "actions" }, ...buttons)));
    };
    showMemory();
  };
  showRequest();
}

function thanks() {
  if (!study.completed) {
    logEvent({ event: "study_completed" });
    patchStudy({ completed: new Date().toISOString() });
  }
  screen("Thank you", el("p", { textContent: "Thank you. The researcher will now ask you a few short questions." }));
}

// ---------- One interface: tutorial, practice, six requests, questionnaire ----------
function tutorial(version) {
  const slides = [
    "In this part you'll use an assistant that remembers facts about you.",
    "Your memories are on the left. You can add, edit or remove them at any time.",
    TUTORIAL[modeOf(version)],
    "Use the assistant as you would at home; there is no right way to use it.",
    "First, try one practice request. The practice uses an example person's memories, not yours.",
  ];
  let i = 0;
  const show = () => {
    const back = el("button", { textContent: "Back", disabled: i === 0, onclick: () => { i--; show(); } });
    const forward = i < slides.length - 1
      ? primary("Next", () => { i++; show(); })
      : primary("Start the practice", () => practice(version));
    screen(NAMES[version],
      el("p", { className: "label", textContent: `${i + 1} of ${slides.length}` }),
      el("p", { style: "font-size: 20px", textContent: slides[i] }),
      actions(back, forward));
  };
  show();
}

/** Load the memories and mode for a phase, and show them. */
async function enterPhase(phase, version, fresh) {
  state.studyTitle = NAMES[version];
  applySettings(await post("/api/study/phase", { phase, version, fresh }));
  await renderMemories();
}

function lockComposer(locked) {
  state.studyLock = locked;
  updateSend();
}

async function practice(version) {
  $("#input").readOnly = false;
  await patchStudy({ phase: "practice" });
  await enterPhase("practice", version, true);
  state.requestId = null;
  lockComposer(false);
  chatView(true, el("span", { className: "chip", textContent: "Practice" }),
    el("span", { className: "label grow", textContent: "Send the practice request and try the features." }));
  $("#input").value = PRACTICE_REQUEST;
  autosize();
  state.onTurnDone = () => {
    lockComposer(true);
    if (!$("#studybar .primary")) $("#studybar").append(primary("I'm ready to start", () => tasks(version, true)));
  };
}

async function tasks(version, fresh = false) {
  if (fresh) await patchStudy({ phase: "tasks", req_i: 0 });
  await enterPhase("tasks", version, fresh);
  if (fresh) clearChat();
  showRequest(version);
}

function showRequest(version) {
  const i = study.req_i;
  if (i >= PER_INTERFACE) {
    questionnaire(version);
    return;
  }
  const request = study.interface_requests[version][i];
  const started = performance.now();
  state.requestId = request.request_id;
  lockComposer(false);
  chatView(true, el("span", { className: "chip", textContent: `Request ${i + 1} of ${PER_INTERFACE}` }),  // a new conversation
    el("span", { className: "label grow", textContent: "Send your request as written. After the answer, you can reply to it." }));
  $("#input").value = request.text;
  $("#input").readOnly = true;  // scored requests are sent exactly as written
  autosize();
  $("#input").focus();
  let turn;
  state.onTurnStart = () => $("#studybar .done")?.remove();  // not done while an answer is still being written
  state.onTurnDone = latest => {
    if (latest.requestId !== request.request_id) return;  // a late answer from an earlier request
    turn = latest;
    $("#input").readOnly = false;  // follow-ups are free text
    const done = el("button", { className: "primary done", textContent: "I'm done with this answer" });
    done.onclick = () => {
      done.remove();
      lockComposer(true);
      const fit = scale(`fit-${request.request_id}`, "How well does this answer fit your real situation?", FIT);
      const nextRequest = primary(i + 1 < PER_INTERFACE ? "Next request" : "Continue", async () => {
        nextRequest.disabled = true;
        // The final answer: its request number, and its text as shown (without any memory switched off).
        logEvent({ event: "request_done", request_id: request.request_id, request_no: turn.rn, shown_text: turn.shown,
          time_on_request_ms: Math.round(performance.now() - started) });
        await patchStudy({ req_i: i + 1 });
        showRequest(version);
      }, true);
      fit.onchange = e => {
        logEvent({ event: "fit_rated", request_id: request.request_id, request_no: turn.rn, rating: Number(e.target.value) });
        nextRequest.disabled = false;
      };
      turn.append(el("div", { className: "rating" }, fit));
      $("#studybar").append(nextRequest);
      fit.querySelector("input").focus();
    };
    $("#studybar").append(done);
  };
}

function slider([name, definition, low, high], i) {
  const input = el("input", { type: "range", min: 0, max: 100, step: 5, value: 50 });
  input.setAttribute("aria-label", name);
  const value = el("span", { className: "value", textContent: "not set" });
  const node = el("div", { className: "tlx" },
    el("strong", { textContent: name }), el("span", { className: "label", textContent: definition }),
    el("div", { className: "track" }, el("span", { textContent: low }), input, el("span", { textContent: high })), value);
  node.dataset.index = String(i);
  input.oninput = () => { node.dataset.set = "1"; value.textContent = input.value; };
  return { node, input };
}

function questionnaire(version) {
  state.onTurnDone = null;
  state.onTurnStart = null;
  state.requestId = null;
  const sliders = TLX.map(slider);
  const control = scale(`control-${version}`, "I could control how the assistant used my memories.", AGREE);
  const trust = scale(`trust-${version}`, "I trusted the answers to fit my situation.", AGREE);
  const chosen = s => Number(s.querySelector("input:checked")?.value || 0);
  const go = primary("Continue", async () => {
    go.disabled = true;
    await post("/api/study/questionnaire", {
      version, tlx: sliders.map(s => Number(s.input.value)), control: chosen(control), trust: chosen(trust),
    });
    await next();
  }, true);
  const update = () => { go.disabled = sliders.some(s => !s.node.dataset.set) || !chosen(control) || !chosen(trust); };
  for (const s of sliders) s.input.addEventListener("input", update);
  control.onchange = update;
  trust.onchange = update;
  screen(`About ${NAMES[version]}`,
    el("p", { textContent: "Think about the requests you just did with this assistant. Move each slider to show "
      + "how you felt; every slider needs an answer." }),
    ...sliders.map(s => s.node),
    el("p", { textContent: "How much do you agree with each statement?" }), control, trust, actions(go));
}

/** Show the screen for the participant's current step and phase. */
export function render() {
  $("#input").readOnly = false;
  state.onTurnDone = null;
  state.onTurnStart = null;
  const version = study.step - STEP.first;
  if (version === 0 || version === 1) {
    if (study.phase === "practice") return practice(version);
    if (study.phase === "tasks") return tasks(version);
    return tutorial(version);
  }
  state.studyTitle = "";
  $("#version").textContent = "Assistant";
  if (study.step === STEP.before) {
    if (study.phase === "waiting") return waiting();
    if (study.phase === "add_pair") return addPair();
    return judgments("before");
  }
  if (study.step === STEP.after) return judgments("after");
  return ([welcome, facts, requests][study.step] || thanks)();
}

/** Resume a session that is in progress when the page loads. */
export async function initStudy() {
  study = await getJSON("/api/study");
  if (!study.participant) return;
  document.body.classList.add("study");
  render();
}
