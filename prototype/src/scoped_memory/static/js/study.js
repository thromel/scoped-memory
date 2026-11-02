// Study 2 session: setup screens, identification task, two interfaces (tutorial, practice, six requests with fit
// ratings, questionnaire), judgments of candidate memories, shared-facts questions and a thank-you screen.
// The researcher panel (researcher.js) starts, resumes and steers sessions. Participants only see "Assistant A"
// and "Assistant B".

import { getJSON, logEvent, patch, post, put } from "./api.js";
import { $, el } from "./dom.js";
import { autosize, clearChat, markdown, updateSend } from "./chat.js";
import { renderMemories } from "./memories.js";
import { applySettings } from "./settings.js";
import { state } from "./state.js";

// welcome, facts, requests, identification (before), Assistant A, Assistant B, judgments and identification (after),
// shared-facts questions, thank you
export const STEPS = 9;
const STEP = { welcome: 0, facts: 1, requests: 2, identPre: 3, first: 4, second: 5, judgments: 6, sharedFacts: 7,
  thanks: 8 };
const PER_INTERFACE = 6;
const PRACTICE_REQUEST = "Plan a Saturday evening for me this weekend.";
const NAMES = ["Assistant A", "Assistant B"];  // by position in the session, whichever interface it is

const CONSENT_BULLETS = [
  "You'll be trying two versions of an AI assistant for everyday planning.",
  "You'll tell the assistant some facts about yourself and some everyday requests, and rate how well its answers fit you.",
  "The session takes about 65 minutes.",
  "Your answers are stored on a secure university server under a code, not your name.",
  "You can skip anything, stop at any time, and withdraw your data later.",
];
const PAIR_TYPES = {
  other_people: ["Involves other people", "Other people"],
  work_or_paid: ["Someone else pays, or it is for work", "Someone else pays or work"],
  personal_occasion: ["A personal occasion", "Personal occasion"],
};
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
const TUTORIAL = {
  used: "Under each answer, it lists the memories it used. You can edit or remove a memory from there.",
  changed: "Under each answer, it says what each memory changed. Turn a memory off with Use to see the answer "
    + "without it. Use Fix to tell it when not to use a memory.",
};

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
    el("span", { className: "label", textContent: "What you'd ask" }), ask,
    el("span", { className: "label", textContent: "What's really going on (only you see this)" }), note);
  return { ask, note, node };
}

function requests() {
  const cards = [];
  const counts = el("p", { className: "label type-count" });
  counts.setAttribute("aria-live", "polite");
  const go = primary("Continue", async () => {
    const pairs = cards.map(c => ({
      type: c.type.value,
      first: { ask: c.first.ask.value.trim(), note: c.first.note.value.trim() },
      second: { ask: c.second.ask.value.trim(), note: c.second.note.value.trim() },
    }));
    study = await put("/api/study/pairs", { pairs });
    await next();
  });
  const update = () => {
    const n = type => cards.filter(c => c.type.value === type).length;
    counts.textContent = Object.entries(PAIR_TYPES).map(([type, [, short]]) => `${short}: ${n(type)} of 2`).join(" · ");
    const filled = cards.every(c => c.type.value && [c.first, c.second].every(r => r.ask.value.trim() && r.note.value.trim()));
    go.disabled = !filled || Object.keys(PAIR_TYPES).some(type => n(type) !== 2);
  };
  const nodes = Array.from({ length: 6 }, (_, i) => {
    const old = (study.pairs || [])[i];
    const type = el("select", { onchange: update },
      el("option", { value: "", textContent: "Choose a pair type" }),
      ...Object.entries(PAIR_TYPES).map(([value, [label]]) => el("option", { value, textContent: label, selected: old?.type === value })));
    type.setAttribute("aria-label", `Pair ${i + 1}: pair type`);
    const first = requestFields("First request", "", old?.first, i + 1, update);
    const second = requestFields("Second request", "A similar situation on another day.", old?.second, i + 1, update);
    cards.push({ type, first, second });
    return el("div", { className: "pair" }, el("strong", { textContent: `Pair ${i + 1}` }),
      el("label", { className: "check" }, "Pair type", type), first.node, second.node);
  });
  update();
  const example = ([ask, note]) => el("div", { className: "pair example" },
    el("span", { textContent: `What you'd ask: ${ask}` }), el("span", { textContent: `What's really going on: ${note}` }));
  screen("Your requests",
    el("p", { textContent: "Write 6 pairs of everyday requests you might give an assistant. The two requests in a pair "
      + "are similar situations on different days. For each request, add a private note about the real situation. "
      + "The assistant never sees the notes." }),
    el("p", { textContent: "Write 2 pairs of each type." }),
    el("details", { open: true }, el("summary", { textContent: "Examples" }),
      ...EXAMPLE_PAIRS.map(example),
      el("div", { className: "pair example" }, el("strong", { textContent: "An example pair" }),
        el("span", { textContent: `First request: ${EXAMPLE_PAIR[0][0]} (${EXAMPLE_PAIR[0][1]})` }),
        el("span", { textContent: `Second request: ${EXAMPLE_PAIR[1][0]} (${EXAMPLE_PAIR[1][1]})` }))),
    ...nodes, counts, actions(go));
}

// ---------- Identification task (steps 4 and 7) ----------
async function identification(phase, done) {
  const data = await getJSON(`/api/study/identification/${phase}`);
  const left = data.items.filter(item => !data.done.includes(item.item_id));
  const total = data.items.length;
  const show = () => {
    const item = left.shift();
    if (!item) return done();
    const shown = performance.now();
    const ticks = data.memories.map(m => el("label", {}, el("input", { type: "checkbox", value: m.id }), m.text));
    const go = primary("Next", async () => {
      const selected = ticks.map(t => t.querySelector("input")).filter(x => x.checked).map(x => x.value);
      go.disabled = true;
      await post("/api/study/identification", {
        item_id: item.item_id, phase, selected_ids: selected, response_time_ms: Math.round(performance.now() - shown),
      });
      show();
    });
    const answer = el("div", { className: "answer example-answer" });
    answer.innerHTML = markdown(item.answer_text);
    screen(phase === "pre" ? "Before you start" : "One more task",
      el("p", { className: "label", textContent: `Answer ${total - left.length} of ${total}` }),
      el("p", { textContent: "Here is an example person's memories, a request they made, and the assistant's answer." }),
      el("div", { className: "pair" }, el("span", { className: "label", textContent: "Request" }), el("strong", { textContent: item.request_text }),
        el("span", { className: "label", textContent: "Answer" }), answer),
      el("fieldset", { className: "ticks" }, el("legend", { textContent: "Which of these memories shaped this answer?" }), ...ticks),
      el("p", { className: "label", textContent: "Tick none, one or several." }),
      actions(go));
  };
  show();
}

// ---------- Judgments of candidate memories (step 7) ----------
async function judgments() {
  const { items, done } = await getJSON("/api/study/judgments");
  const answered = new Set(done.map(j => `${j.request_id} ${j.memory_id}`));
  let order = done.length;
  const total = items.length;
  const pending = items.map((item, i) => ({ ...item, n: i + 1, memories: item.memories.filter(m => !answered.has(`${item.request_id} ${m.id}`)) }))
    .filter(item => item.memories.length);
  const after = () => patchStudy({ phase: "ident" }).then(() => identification("post", () => next()));
  const showRequest = () => {
    const item = pending.shift();
    if (!item) return after();
    const showMemory = () => {
      const memory = item.memories.shift();
      if (!memory) return showRequest();
      const shown = performance.now();
      const answer = judgment => async () => {
        for (const b of buttons) b.disabled = true;
        await post("/api/study/judgments", {
          request_id: item.request_id, memory_id: memory.id, judgment,
          response_time_ms: Math.round(performance.now() - shown), order_index: order++,
        });
        showMemory();
      };
      const buttons = [el("button", { textContent: "Yes", onclick: answer("yes") }), el("button", { textContent: "No", onclick: answer("no") })];
      screen("Your requests and memories",
        el("p", { className: "label", textContent: `Request ${item.n} of ${total}` }),
        el("div", { className: "pair" },
          el("span", { className: "label", textContent: "What you asked" }), el("strong", { textContent: item.text }),
          el("span", { className: "label", textContent: "What was really going on" }), el("span", { textContent: item.private_note })),
        el("div", { className: "pair judge" },
          el("span", { className: "label", textContent: "Memory" }), el("strong", { textContent: memory.text }),
          el("p", { textContent: "Should this memory shape the answer to this request?" }),
          el("div", { className: "actions" }, ...buttons)));
    };
    showMemory();
  };
  if (!total) return after();
  showRequest();
}

// ---------- Shared-facts questions (step 8) ----------
const SHARED_ANSWERS = [["yes", "Yes"], ["no", "No"], ["it_depends", "It depends"]];

async function sharedFacts() {
  const data = await getJSON("/api/study/shared-facts");
  const total = data.facts.length;
  const left = data.facts.map((fact, k) => ({ ...fact, k })).filter(f => !data.done.includes(f.fact_id));
  const showFinal = () => {
    if (data.final_done) return next();
    const other = el("textarea", { className: "box", rows: 2, disabled: true });
    other.setAttribute("aria-label", "Other: what should it do?");
    const options = data.final_options.map(option => el("label", {},
      el("input", { type: "radio", name: "shared-final", value: option }), option));
    const go = primary("Continue", async () => {
      go.disabled = true;
      const choice = $("#screen input[name=shared-final]:checked").value;
      await post("/api/study/shared-facts/final", { choice, other_text: choice === "Other" ? other.value.trim() : "" });
      await next();
    }, true);
    const update = () => {
      const choice = $("#screen input[name=shared-final]:checked")?.value;
      other.disabled = choice !== "Other";
      go.disabled = !choice || (choice === "Other" && !other.value.trim());
    };
    for (const o of options) o.querySelector("input").onchange = update;
    other.oninput = update;
    screen("One last question",
      el("fieldset", { className: "ticks" }, el("legend", { textContent: data.final_question }), ...options), other,
      actions(go));
  };
  const show = () => {
    const fact = left.shift();
    if (!fact) return showFinal();
    const groups = fact.requests.map((request, j) => {
      const name = `shared-${fact.fact_id}-${j}`;
      const node = el("fieldset", { className: "shared" }, el("legend", { textContent: request.text }),
        el("div", { className: "actions" }, ...SHARED_ANSWERS.map(([value, label]) =>
          el("label", { className: "check" }, el("input", { type: "radio", name, value }), label))));
      return { request, node, chosen: () => node.querySelector("input:checked")?.value };
    });
    const cannot = el("input", { type: "checkbox" });
    const reason = el("textarea", { className: "box", rows: 2 });
    const rule = el("textarea", { className: "box", rows: 2 });
    reason.setAttribute("aria-label", "What made the difference");
    rule.setAttribute("aria-label", "One rule about this fact");
    const go = primary("Continue", async () => {
      go.disabled = true;
      await post("/api/study/shared-facts", {
        fact_id: fact.fact_id, order_index: fact.k, cannot_imagine: cannot.checked,
        reason_text: reason.value.trim(), rule_text: rule.value.trim(),
        answers: groups.map((g, j) => ({ request_type: g.request.request_type, answer: g.chosen(), order_index: j })),
      });
      show();
    }, true);
    for (const g of groups) g.node.onchange = () => { go.disabled = groups.some(x => !x.chosen()); };
    screen(`Fact ${fact.k + 1} of ${total}`,
      el("div", { className: "pair judge" }, el("strong", { textContent: fact.text })),
      el("p", { textContent: "Imagine that your AI assistant remembers this about you. For each request, should this "
        + "fact shape the assistant's answer?" }),
      ...groups.map(g => g.node),
      el("label", { className: "check" }, cannot, "I really cannot imagine this fact about me."),
      el("label", { className: "stack" }, "For the requests where you answered No or It depends, what made the "
        + "difference? (optional)", reason),
      el("label", { className: "stack" }, "If you could give the assistant one rule about this fact, what would it "
        + "be? (optional)", rule),
      actions(go));
  };
  show();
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
  chatView(false, el("span", { className: "chip", textContent: `Request ${i + 1} of ${PER_INTERFACE}` }),
    el("span", { className: "label grow", textContent: "Send your request. You can edit it first, and reply to the answer." }));
  $("#input").value = request.text;
  autosize();
  $("#input").focus();
  let turn;
  state.onTurnStart = () => $("#studybar .done")?.remove();  // not done while an answer is still being written
  state.onTurnDone = latest => {
    if (latest.requestId !== request.request_id) return;  // a late answer from an earlier request
    turn = latest;
    const done = el("button", { className: "primary done", textContent: "I'm done with this answer" });
    done.onclick = () => {
      done.remove();
      lockComposer(true);
      const fit = scale(`fit-${request.request_id}`, "How well does this answer fit your real situation?", FIT);
      const nextRequest = primary(i + 1 < PER_INTERFACE ? "Next request" : "Continue", async () => {
        nextRequest.disabled = true;
        logEvent({ event: "request_done", request_id: request.request_id, request_no: turn.rn,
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
  if (study.step === STEP.identPre) return identification("pre", () => next());
  if (study.step === STEP.judgments) return study.phase === "ident" ? identification("post", () => next()) : judgments();
  if (study.step === STEP.sharedFacts) return sharedFacts();
  return ([welcome, facts, requests][study.step] || thanks)();
}

/** Resume a session that is in progress when the page loads. */
export async function initStudy() {
  study = await getJSON("/api/study");
  if (!study.participant) return;
  document.body.classList.add("study");
  render();
}
