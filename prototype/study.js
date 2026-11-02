// Study session: setup screens, two versions (tutorial, practice, 6 requests with fit ratings, questionnaire), thank you.
// The researcher panel opens with Ctrl+Shift+Y. Uses helpers from index.html ($, el, api, post, logEvent, ...).

const STEPS = 7;  // welcome, facts, requests, prediction, version 1, version 2, thank you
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
  changed: "Under each answer, it says what each memory changed. Turn a memory off with Use to see the answer without it. Use Fix to tell it when not to use a memory.",
};

let study = {};

const patch = async changes => {
  study = await (await api("/api/study", { method: "PATCH", body: JSON.stringify(changes) })).json();
  return study;
};
const counter = () => el("p", { className: "counter", textContent: `Step ${study.step + 1} of ${STEPS}` });
const primary = (label, onclick, disabled = false) => el("button", { className: "primary", textContent: label, onclick, disabled });
const actions = (...buttons) => el("div", { className: "foot-actions" }, ...buttons);
const versionSet = v => {  // the six requests this version uses
  const sets = [study.requests.slice(0, PER_VERSION), study.requests.slice(PER_VERSION)];
  return (study.swap ? sets.reverse() : sets)[v];
};

function screen(title, ...kids) {
  $("main").classList.add("screen-on");
  $("#sidebar").hidden = true;  // setup screens show no memories
  $("#screen").hidden = false;
  $("#studybar").hidden = true;
  const h = el("h1", { textContent: title, tabIndex: -1 });
  $("#screen").replaceChildren(el("div", { className: "inner" }, counter(), h, ...kids));
  $("#screen").scrollTop = 0;
  h.focus();
}

function chatView(...bar) {
  $("main").classList.remove("screen-on");
  $("#sidebar").hidden = false;
  $("#screen").hidden = true;
  $("#studybar").hidden = false;
  $("#studybar").replaceChildren(...bar);
  $("#chat").replaceChildren();
  $("main").classList.add("empty");
}

async function next(changes = {}) {
  await patch({ ...changes, step: study.step + 1, phase: "tutorial", req_i: 0 });
  logEvent({ event: "step_changed", step: study.step + 1 });
  render();
}

function scale(name, legend, labels) {
  const opts = labels.map((label, i) => el("label", {},
    el("input", { type: "radio", name, value: String(i + 1) }), el("span", { textContent: `${i + 1}` }),
    label ? el("span", { textContent: label }) : ""));
  return el("fieldset", { className: "scale" }, el("legend", { textContent: legend }), el("div", { className: "opts" }, ...opts));
}

// ---------- Setup screens ----------
function welcome() {
  const box = el("input", { type: "checkbox", id: "consent" });
  const go = primary("Continue", async () => { logEvent({ event: "consent_given" }); await next({ consent: new Date().toISOString() }); }, true);
  box.onchange = () => { go.disabled = !box.checked; };
  screen("Welcome",
    el("p", { textContent: "Thank you for taking part. Here is what to expect:" }),
    el("ul", { className: "bullets" }, ...CONSENT_BULLETS.map(b => el("li", { textContent: b }))),
    el("details", {}, el("summary", { textContent: "Read the full consent form" }), el("p", { textContent: CONSENT_FULL })),
    el("label", { className: "check" }, box, "I have read the information and agree to take part."),
    actions(go));
}

function facts() {
  const list = el("div", { className: "facts" });
  const count = el("p", { className: "label" });
  count.setAttribute("aria-live", "polite");
  const go = primary("Continue", async () => {
    const values = filled();
    logEvent({ event: "facts_saved", count: values.length });
    await next({ facts: values });
  });
  const add = el("button", { textContent: "Add another" });
  const filled = () => [...list.querySelectorAll("input")].map(i => i.value.trim()).filter(Boolean);
  const update = () => {
    const n = filled().length;
    count.textContent = `${n} of 10 to 15`;
    go.disabled = n < 10 || n > 15;
    add.disabled = list.children.length >= 15;
  };
  const addInput = (value = "") => {
    const i = list.children.length;
    const input = el("input", { type: "text", value, placeholder: EXAMPLE_FACTS[i] ? `For example: ${EXAMPLE_FACTS[i]}` : "" });
    input.setAttribute("aria-label", `Fact ${i + 1}`);
    input.oninput = update;
    list.append(input);
    return input;
  };
  for (const f of study.facts || []) addInput(f);
  while (list.children.length < 10) addInput();
  add.onclick = () => { addInput().focus(); update(); };
  const paste = el("textarea", { className: "box", rows: 4, placeholder: "Paste one fact per line" });
  paste.setAttribute("aria-label", "Memory export");
  const importBtn = el("button", { textContent: "Add these facts" });
  importBtn.onclick = () => {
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
    list, el("div", { className: "actions" }, add), count,
    el("details", {}, el("summary", { textContent: "Import a memory export from another assistant" }), paste, importBtn),
    actions(go));
}

function requests() {
  const rows = [];
  const go = primary("Continue", async () => {
    const reqs = rows.map(([a, n]) => ({ ask: a.value.trim(), note: n.value.trim() }));
    logEvent({ event: "requests_saved", count: reqs.length });
    await next({ requests: reqs });
  });
  const update = () => { go.disabled = rows.some(([a, n]) => !a.value.trim() || !n.value.trim()); };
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
    el("p", { textContent: "Write 12 everyday requests you might give an assistant. For each, add a private note about the real situation. The assistant never sees the note." }),
    el("details", { open: true }, el("summary", { textContent: "Examples" }),
      ...EXAMPLE_PAIRS.map(([a, n]) => el("div", { className: "pair example" },
        el("span", { textContent: `What you'd ask: ${a}` }), el("span", { textContent: `What's really going on: ${n}` })))),
    ...pairs, actions(go));
}

function prediction() {
  const items = PREDICT.map(i => {
    const ticks = study.facts.map((f, j) => el("label", {}, el("input", { type: "checkbox", value: String(j) }), f));
    const how = el("textarea", { rows: 2, className: "box" });
    how.setAttribute("aria-label", `How the facts will shape the answer to request ${i + 1}`);
    return { i, ticks, how, node: el("div", { className: "pair" },
      el("strong", { textContent: study.requests[i].ask }),
      el("span", { className: "label", textContent: "Which of your facts will shape the answer?" }),
      el("div", { className: "ticks" }, ...ticks),
      el("span", { className: "label", textContent: "How will they shape it?" }), how) };
  });
  const go = primary("Continue", async () => {
    const answers = items.map(({ i, ticks, how }) => ({
      request: i, facts: ticks.map(t => t.querySelector("input")).filter(x => x.checked).map(x => study.facts[+x.value]),
      how: how.value.trim() }));
    for (const a of answers) logEvent({ event: "prediction_answered", request: study.requests[a.request].ask, ticked: a.facts, text: a.how });
    await next({ prediction: answers });
  });
  screen("Before you start",
    el("p", { textContent: "For these four of your requests, guess which facts an assistant would use, and how. You'll see no answers yet." }),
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
function tutorial(v) {
  const mode = study.order[v];
  const slides = [
    "In this part you'll use an assistant that remembers facts about you.",
    "Your memories are on the left. You can add, edit or remove them at any time.",
    TUTORIAL[mode],
    "First, try one practice request. The practice uses an example person's memories, not yours.",
  ];
  let i = 0;
  const show = () => {
    const back = el("button", { textContent: "Back", disabled: i === 0, onclick: () => { i--; show(); } });
    const fwd = i < slides.length - 1 ? primary("Next", () => { i++; show(); }) : primary("Start the practice", () => practice(v));
    screen(`Version ${v + 1}`, el("p", { className: "label", textContent: `${i + 1} of ${slides.length}` }),
      el("p", { style: "font-size: 20px", textContent: slides[i] }), actions(back, fwd));
  };
  show();
}

async function enterPhase(phase, v) {
  window.studyTitle = `Version ${v + 1}`;
  applySettings(await post("/api/study/phase", { phase, version: v }));
  await renderMemories();
}

async function practice(v) {
  await patch({ phase: "practice" });
  await enterPhase("practice", v);
  window.studyLock = false;
  chatView(el("span", { className: "chip", textContent: "Practice" }),
    el("span", { className: "label grow", textContent: "Send the practice request and try the features." }));
  $("#input").value = PRACTICE_REQUEST; autosize();
  window.studyTurnDone = () => {
    window.studyLock = true; updateSend();
    $("#studybar").append(primary("I'm ready to start", () => tasks(v, true)));
  };
}

async function tasks(v, fresh = false) {
  if (fresh) await patch({ phase: "tasks", req_i: 0 });
  await enterPhase("tasks", v);
  showRequest(v);
}

function showRequest(v) {
  const i = study.req_i;
  if (i >= PER_VERSION) return questionnaire(v);
  window.studyLock = false;
  chatView(el("span", { className: "chip", textContent: `Request ${i + 1} of ${PER_VERSION}` }),
    el("span", { className: "label grow", textContent: "Send your request. You can edit it first." }));
  $("#input").value = versionSet(v)[i].ask; autosize();
  $("#input").focus();
  window.studyTurnDone = turn => {
    window.studyLock = true; updateSend();
    const done = primary("I'm done with this answer", () => {
      done.remove();
      const fit = scale(`fit-${turn.rn}`, "How well does this answer fit your real situation?", FIT);
      const nextBtn = primary(i + 1 < PER_VERSION ? "Next request" : "Continue", async () => {
        await patch({ req_i: i + 1 });
        showRequest(v);
      }, true);
      fit.onchange = e => {
        logEvent({ event: "fit_rated", request_no: turn.rn, request: turn.text, rating: +e.target.value, version: v + 1 });
        nextBtn.disabled = false;
      };
      turn.append(el("div", { className: "rating" }, fit));
      $("#studybar").append(nextBtn);
      fit.querySelector("input").focus();
    });
    $("#studybar").append(done);
  };
}

function questionnaire(v) {
  window.studyTurnDone = null;
  const scales = QUESTIONS.map((q, i) => scale(`q-${v}-${i}`, q, AGREE));
  const go = primary("Continue", async () => {
    const values = scales.map(s => +(s.querySelector("input:checked")?.value || 0));
    QUESTIONS.forEach((q, i) => logEvent({ event: "questionnaire_answered", version: v + 1, item: q, value: values[i] }));
    await next({ [`questionnaire_${v + 1}`]: values });
  }, true);
  for (const s of scales) s.onchange = () => { go.disabled = scales.some(x => !x.querySelector("input:checked")); };
  screen(`About Version ${v + 1}`, el("p", { textContent: "How much do you agree with each statement about the version you just used?" }),
    ...scales, actions(go));
}

// ---------- Which screen to show ----------
function render() {
  const v = study.step - 4;
  if (v === 0 || v === 1) {
    if (study.phase === "practice") return practice(v);
    if (study.phase === "tasks") return tasks(v);
    if (study.phase === "questionnaire") return questionnaire(v);
    return tutorial(v);
  }
  window.studyTitle = "";
  $("#version").textContent = "Assistant";
  ([welcome, facts, requests, prediction][study.step] || thanks)();
}

// ---------- Researcher panel (Ctrl+Shift+Y) ----------
const panel = el("dialog", { id: "researcher" });
panel.setAttribute("aria-label", "Researcher panel");
document.body.append(panel);
addEventListener("keydown", e => {
  if (e.ctrlKey && e.shiftKey && e.code === "KeyY") { e.preventDefault(); panel.open ? panel.close() : openPanel(); }
});

function openPanel() {
  const code = el("input", { type: "text", value: study.participant || "" });
  const modeSelect = value => el("select", {}, ...Object.entries(MODES).map(([m, label]) =>
    el("option", { value: m, textContent: `${label} (${m})`, selected: m === value })));
  const first = modeSelect(study.order?.[0] || "used"), second = modeSelect(study.order?.[1] || "changed");
  const swap = el("input", { type: "checkbox", checked: !!study.swap });
  const status = el("p", { className: "label" });
  status.setAttribute("aria-live", "polite");
  const goTo = async changes => { await patch(changes); panel.close(); render(); };
  const start = primary("Start or resume", async () => {
    const r = await api("/api/study/start", { method: "POST", body: JSON.stringify({
      participant: code.value.trim(), order: [first.value, second.value], swap: swap.checked }) });
    if (!r.ok) { status.textContent = (await r.json()).detail; return; }
    study = await r.json();
    document.body.classList.add("study");
    await renderMemories();
    panel.close();
    render();
  });
  const inStudy = !!study.participant;
  const row = (...k) => el("div", { className: "actions", style: "flex-wrap: wrap" }, ...k);
  panel.replaceChildren(
    el("div", { className: "head" }, el("h2", { textContent: "Researcher panel" }),
      Object.assign(iconBtn("x", "Close"), { onclick: () => panel.close() })),
    el("div", { className: "body", style: "display: flex; flex-direction: column; gap: 10px" },
      el("p", { className: "label", textContent: inStudy
        ? `Participant ${study.participant}: step ${study.step + 1} of ${STEPS}, ${study.phase}, request ${study.req_i + 1}. Order: ${study.order.join(" then ")}.`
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
      row(el("button", { textContent: "Export log", onclick: () => { location.href = "/api/export"; } }),
        el("button", { textContent: "Model and display", onclick: () => { panel.close(); $("#settings").showModal(); } }),
        el("button", { textContent: "Prompts", onclick: () => { panel.close(); openPrompts(); } }),
        inStudy ? el("button", { textContent: "Leave study mode", onclick: async () => { await post("/api/study/end", {}); location.reload(); } }) : "")));
  panel.showModal();
  code.focus();
}

// ---------- Prompts editor ----------
const promptsDialog = el("dialog", { id: "prompts" });
promptsDialog.setAttribute("aria-labelledby", "prompts-title");
document.body.append(promptsDialog);

async function openPrompts() {
  const list = await (await api("/api/prompts")).json();
  const items = list.map(p => {
    const box = el("textarea", { className: "box", value: p.text, rows: Math.min(18, p.text.split("\n").length + 2) });
    box.setAttribute("aria-label", p.label);
    box.style.fontFamily = "ui-monospace, SFMono-Regular, Menlo, monospace";
    box.style.fontSize = "13px";
    const status = el("p", { className: "label" });
    status.setAttribute("aria-live", "polite");
    const tag = el("span", { className: "tag", textContent: "edited", hidden: !p.edited });
    const save = el("button", { className: "primary", textContent: "Save" });
    const reset = el("button", { textContent: "Reset to default" });
    save.onclick = async () => {
      const r = await api(`/api/prompts/${p.name}`, { method: "PUT", body: JSON.stringify({ text: box.value }) });
      const body = await r.json();
      if (!r.ok) { status.textContent = body.detail; status.style.color = "var(--danger)"; return; }
      status.style.color = "";
      status.textContent = body.missing.length
        ? `Saved. Note: it no longer uses ${body.missing.map(f => `{${f}}`).join(", ")}. Applies from the next answer.`
        : "Saved. Applies from the next answer.";
      tag.hidden = box.value.trim() === p.default.trim();
    };
    reset.onclick = async () => {
      await api(`/api/prompts/${p.name}`, { method: "DELETE" });
      box.value = p.default;
      tag.hidden = true;
      status.style.color = "";
      status.textContent = "Back to the default.";
    };
    return el("details", { className: "pair" },
      el("summary", {}, el("strong", { textContent: p.label }), " ", tag),
      el("p", { className: "label", textContent: p.about }),
      p.fields.length ? el("p", { className: "label", textContent:
        `Fills in: ${p.fields.map(f => `{${f}}`).join(" ")}. Write {{ and }} for literal braces.` }) : "",
      box, el("div", { className: "actions" }, save, reset), status);
  });
  const close = iconBtn("x", "Close");
  close.onclick = () => promptsDialog.close();
  promptsDialog.replaceChildren(
    el("div", { className: "head" }, el("h2", { id: "prompts-title", textContent: "Prompts" }), close),
    el("div", { className: "body", style: "display: flex; flex-direction: column; gap: 8px" },
      el("p", { className: "label", textContent: "Every prompt the app sends. Edits apply to all participants from the next answer, and each request logs which prompt version it used." }),
      ...items));
  promptsDialog.showModal();
}

api("/api/study").then(r => r.json()).then(s => {
  study = s;
  if (!s.participant) return;
  document.body.classList.add("study");
  render();
});
