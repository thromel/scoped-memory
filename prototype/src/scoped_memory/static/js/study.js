// Study session: welcome, a questionnaire whose answers become memories, two interfaces (tutorial, practice, 12 tasks
// with fit ratings), an end-of-interface screen after each (the label check, for both, after the second), and a preference question.
// The researcher panel (researcher.js) starts, resumes and steers sessions. Participants only see "Assistant A" and
// "Assistant B".

import { getJSON, logEvent, patch, post, put } from "./api.js";
import { $, el, quote, toast } from "./dom.js";
import { autosize, clearChat, updateSend } from "./chat.js";
import { narrow, renderMemories } from "./memories.js";
import { applySettings } from "./settings.js";
import { state } from "./state.js";

// welcome, questionnaire, Assistant A, end of A, Assistant B, end of B, preference and thank you
export const STEPS = 7;
const STEP = { welcome: 0, questionnaire: 1, first: 2, firstEnd: 3, second: 4, secondEnd: 5, preference: 6 };
const PRACTICE_REQUEST = "Plan a Saturday evening for me this weekend.";
const NAMES = ["Assistant A", "Assistant B"];  // by position in the session, whichever interface it is

const CONSENT_BULLETS = [
  "This study is about how AI assistants use what they remember about you. It takes about 50 minutes.",
  "You'll answer a few questions, then try two versions of an AI assistant on everyday tasks.",
  "Your answers are stored under a code, not your name.",
  "You can stop at any time, and withdraw your data later.",
];
const AGREE = ["Strongly disagree", "Disagree", "Somewhat disagree", "Neither", "Somewhat agree", "Agree", "Strongly agree"];
const FIT = ["Not at all", "", "", "Somewhat", "", "", "Perfectly"];
const WILLING = ["Not at all willing", "", "", "Somewhat", "", "", "Very willing"];
// NASA-TLX (raw): name, standard definition, and the labels at 0 and 100.
const TLX = [
  ["Mental demand", "How mentally demanding was the task?", "Very low", "Very high"],
  ["Physical demand", "How physically demanding was the task?", "Very low", "Very high"],
  ["Temporal demand", "How hurried or rushed was the pace of the task?", "Very low", "Very high"],
  ["Performance", "How successful were you in accomplishing what you were asked to do?", "Perfect", "Failure"],
  ["Effort", "How hard did you have to work to accomplish your level of performance?", "Very low", "Very high"],
  ["Frustration", "How insecure, discouraged, irritated, stressed, and annoyed were you?", "Very low", "Very high"],
];
const COMFORT = [
  "I am comfortable with this assistant remembering these things about me.",
  "I feel in control of how this assistant uses what it remembers.",
  "I would leave memory turned on with this assistant.",
];
const REASONS = [
  ["fewer_wrong_answers", "It gave fewer wrong answers"], ["easier_to_fix", "It was easier to fix"],
  ["kept_useful_memories", "It kept useful memories"], ["simpler_to_use", "It was simpler to use"],
  ["more_in_control", "I felt more in control"], ["other", "Other"],
];
// The two tutorials have the same slides and about the same length; only this slide differs. Each shows every control
// once (section 16.5).
const TUTORIAL = {
  used: "Under each answer, it lists the memories it used. Click one to change it. Edit changes a memory's words, and "
    + "the words can say when it applies, for example \"Is on a tight budget, but not for gifts for Sam\". Not for this "
    + "answer leaves it out of that answer only. Remove deletes it, so it is not used again.",
  changed: "Under each answer, it lists the memories it used, and the parts of the answer a memory changed are underlined. "
    + "Click one to change it. It asks when not to use the memory, for example \"gifts for Sam\", and saves that as a "
    + "rule. Not for this answer leaves it out of that answer only. Edit and Remove change the memory itself.",
};
const KEEP_USING = "Treat this assistant as one that you will continue to use. If something is wrong, fix it in the way "
  + "that you want it to stay fixed.";

/** The participant's session as saved on the server: step, phase, answers, tasks. */
export let study = {};
export const setStudy = value => { study = value; };

/** Save progress to the participant's session. */
export async function patchStudy(changes) {
  study = await patch("/api/study", changes);
}
const counter = () => el("p", { className: "counter", textContent: `Step ${study.step + 1} of ${STEPS}` });
/** A primary button. If its action fails (server error, offline), the button comes back and says so; answers stay. */
const primary = (label, onclick, disabled = false) => {
  const button = el("button", { className: "primary", textContent: label, disabled });
  let running = false;  // a double click must not run a step twice (start a phase twice, build a task twice)
  button.onclick = async e => {
    if (running) return;
    running = true;
    try { await onclick(e); } catch {
      button.disabled = false;
      toast("That didn't save. Check your connection and try again.");
    } finally { running = false; }
  };
  return button;
};
const actions = (...buttons) => el("div", { className: "foot-actions" }, ...buttons);
const modeOf = version => ({ memory_list: "used", scoped_memory: "changed" })[study.order[version]];

/** A full-page study screen. Setup screens show no memories. */
function screen(title, ...children) {
  $("main").classList.add("screen-on");
  $("#sidebar").hidden = true;
  $("#open-sidebar").hidden = true;  // closed during a task, its button stayed and opened the memories here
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
  $("#sidebar").hidden = narrow();  // on a phone it opens over the chat when asked for
  $("#open-sidebar").hidden = !narrow();
  $("#screen").hidden = true;
  $("#studybar").hidden = false;
  $("#studybar").replaceChildren(...bar);
  if (clear) clearChat();
}

export async function next(changes = {}) {
  await patchStudy({ ...changes, step: study.step + 1, phase: "tutorial", task_i: 0 });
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
const chosen = node => node.querySelector("input:checked")?.value;

/** A required single choice from a list of [value, label] options. */
function choice(name, legend, options) {
  return el("fieldset", { className: "ticks" }, el("legend", { textContent: legend }),
    ...options.map(([value, label]) => el("label", {}, el("input", { type: "radio", name, value }), label)));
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

async function questionnaire() {
  const { intro, questions, answered_as: asked } = await getJSON("/api/study/questionnaire");
  const groups = questions.map(q =>
    ({ q, node: choice(`q-${q.question_id}`, q.text, q.options.map(o => [o.option_id, o.text])) }));
  // Asked after the last question; not a memory.
  const as = asked ? choice("answered-as", asked.text, asked.options.map(o => [o.option_id, o.text])) : null;
  const go = primary("Continue", async () => {
    go.disabled = true;
    study = await put("/api/study/answers", {
      answers: Object.fromEntries(groups.map(g => [g.q.question_id, chosen(g.node)])),
      answered_as: as ? chosen(as) : null,
    });
    if (study.assignment.ok) await next();
    else render();  // fewer than 8 task sets match: wait for the researcher
  }, true);
  const update = () => { go.disabled = groups.some(x => !chosen(x.node)) || (as && !chosen(as)); };
  for (const node of [...groups.map(g => g.node), as].filter(Boolean)) node.onchange = update;
  screen("About you",
    el("p", { className: "note", textContent: intro }),
    el("p", { textContent: "Choose the answer that fits best. The assistant will remember your answers." }),
    ...groups.map(g => g.node), as || "", actions(go));
}

function waiting() {
  screen("Thank you", el("p", { textContent: "Please let the researcher know that you have reached this point." }));
}

function thanks() {
  if (!study.completed) {
    logEvent({ event: "study_completed" });
    // Retried: a lost save would leave this participant without an end time and out of the cell counts.
    const completed = new Date().toISOString();
    const save = (n = 0) => patchStudy({ completed }).catch(() =>
      n < 5 ? setTimeout(() => save(n + 1), 2000) : toast("Your session end didn't save. Please tell the researcher."));
    save();
  }
  screen("Thank you", el("p", { textContent: "Thank you. The researcher will now ask you a few short questions." }));
}

// ---------- One interface: tutorial, practice, 12 tasks ----------
function tutorial(version) {
  const slides = [
    "In this part you'll use an assistant that remembers what you told it about yourself.",
    "Your memories are on the left. You can add, edit or remove them at any time.",
    TUTORIAL[modeOf(version)],
    "Each task shows a situation the assistant doesn't know about: it only knows your request. Send the request, "
      + "then reply or fix things if you want to. There is no right way to use it.",
    "The assistant doesn't learn from your replies in the chat. Each task starts a new chat, and only the memories "
      + "on the left carry over to later tasks.",
    KEEP_USING,
    "First, try one practice request. The practice uses an example person's memories, not yours.",
  ];
  let i = 0;
  const show = () => {
    const back = el("button", { textContent: "Back", disabled: i === 0, onclick: () => { i--; show(); } });
    const forward = i < slides.length - 1
      ? primary("Next", () => { i++; show(); })
      : primary("Continue", () => check(version));
    screen(NAMES[version],
      el("p", { className: "label", textContent: `${i + 1} of ${slides.length}` }),
      el("p", { style: "font-size: 20px", textContent: slides[i] }),
      actions(back, forward));
  };
  show();
}

// Two facts the researcher's own pilot got wrong (Nov 26), asked before any task. Asked before the tasks, the first
// interface's answers can be used to exclude without post-treatment bias (Kane, Velez and Barabas 2023, mock
// vignette checks). The first try is kept; a wrong answer is corrected on screen. One right answer is "yes", so
// answering "no" to everything does not pass. The right answers are also in export.py (CHECK_ANSWERS).
const CHECK = [
  ["knows_situation", "Does the assistant know the situation shown above each task?", "no",
    "The assistant only knows your request, not the situation."],
  ["chat_carries_over", "If you correct the assistant by replying in the chat, will it remember that in later tasks?",
    "no", "Each task starts a new chat. Only the memories on the left carry over."],
  ["memories_carry_over", "If you change a memory on the left, will the change apply in later tasks?", "yes",
    "Changes to your memories apply from the next answer, in this task and later ones."],
];

function check(version) {
  const items = CHECK.map(([id, question, right, why]) =>
    ({ id, right, why, node: choice(`check-${id}`, question, [["yes", "Yes"], ["no", "No"]]) }));
  const foot = actions();
  const go = primary("Check my answers", async () => {
    const answers = Object.fromEntries(items.map(x => [x.id, chosen(x.node)]));
    logEvent({ event: "comprehension_check", version, answers });
    await patchStudy({ comprehension: { [version]: answers, ...study.comprehension } });  // the first try wins
    for (const x of items) {
      x.node.disabled = true;
      x.node.append(el("p", { className: "note", textContent: `${answers[x.id] === x.right ? "Right." : "Not quite."} ${x.why}` }));
    }
    const start = primary("Start the practice", () => practice(version));
    foot.replaceChildren(start);
    start.focus();  // the focused button was replaced: keyboard users went back to the top of the page
  }, true);
  foot.append(go);
  for (const x of items) x.node.onchange = () => { go.disabled = items.some(y => !chosen(y.node)); };
  screen(NAMES[version], el("p", { textContent: "A quick check before the practice." }), ...items.map(x => x.node), foot);
}

/** Load the memories and mode for a phase, and show them. */
async function enterPhase(phase, version, fresh) {
  state.studyTitle = NAMES[version];
  $("#mem-title span").textContent = phase === "practice" ? "Example person's memories (practice)" : "Your memories";
  applySettings(await post("/api/study/phase", { phase, version, fresh }));
  await renderMemories();
}

function lockComposer(locked) {
  state.studyLock = locked;
  if (locked) document.querySelectorAll("#chat .redo").forEach(b => b.remove());  // it would do nothing now
  updateSend();
}

async function practice(version) {
  $("#input").readOnly = false;
  await patchStudy({ phase: "practice" });
  await enterPhase("practice", version, true);
  state.taskId = null;
  lockComposer(false);
  chatView(true, el("span", { className: "chip", textContent: "Practice" }),
    el("span", { className: "label grow", textContent: "Send the practice request and try the features." }));
  $("#input").value = PRACTICE_REQUEST;
  autosize();
  $("#input").focus();  // as on a task: the screen that had focus is gone
  state.onTurnDone = () => {
    lockComposer(true);
    if (!$("#studybar .primary")) $("#studybar").append(primary("I'm ready to start", () => tasks(version, true)));
  };
}

async function tasks(version, fresh = false) {
  if (fresh) await patchStudy({ phase: "tasks", task_i: 0 });
  await enterPhase("tasks", version, fresh);
  showTask(version);
}

function showTask(version) {
  const all = study.interface_tasks[version];
  const i = study.task_i;
  if (i >= all.length) return next();
  const task = all[i];
  // Kept across a page reload, so a reloaded task's time counts from when it was first shown (review, Nov 28).
  const key = `started-${study.participant}-${task.task_id}`;
  let started = Date.now();
  try { started = Number(sessionStorage.getItem(key)) || (sessionStorage.setItem(key, started), started); } catch { /* private mode */ }
  state.taskId = task.task_id;
  $("#toast").hidden = true;  // an Undo from the last task would change memories before this task's first answer
  lockComposer(false);
  chatView(true,  // every task starts a new conversation
    el("span", { className: "chip", textContent: `Task ${i + 1} of ${all.length}` }),
    el("span", { className: "label grow", textContent: "Send the request as written. After the answer, you can reply to "
      + "it or change your memories." }),
    el("div", { className: "situation" },
      el("strong", { textContent: "Situation (the assistant doesn't know this)" }), el("span", { textContent: task.situation })));
  $("#input").value = task.prompt;
  $("#input").readOnly = true;  // task prompts are sent exactly as written
  // Memories are locked until the first answer: changed after reading the card but before sending, a later or
  // should-apply task's first answer would measure card-reading, not whether an earlier fix carried over.
  $("#sidebar").inert = true;
  autosize();
  $("#input").focus();
  let turn;
  state.onTurnStart = () => $("#studybar .done")?.remove();  // not done while an answer is still being written
  state.onAnswered = latest => { if (latest.taskId === task.task_id) $("#sidebar").inert = false; };
  state.onTurnDone = latest => {
    if (latest.taskId !== task.task_id) return;  // a late answer from an earlier task
    turn = latest;
    $("#sidebar").inert = false;
    $("#input").readOnly = false;  // follow-ups are free text
    const done = el("button", { className: "primary done", textContent: "I'm done with this answer" });
    done.onclick = () => {
      done.remove();
      lockComposer(true);
      const fit = scale(`fit-${task.task_id}`, "How well does this answer fit the situation on the card?", FIT);
      let saved = false;  // a retry after a failure further on must not log the task again with a longer time
      const nextTask = primary(i + 1 < all.length ? "Next task" : "Continue", async () => {
        nextTask.disabled = true;
        if (!saved) {
          // The final answer: its request number, and its text as shown (without any memory switched off).
          logEvent({ event: "task_done", task_id: task.task_id, request_no: turn.rn, shown_text: turn.shown,
            time_on_task_ms: Date.now() - started });
          await patchStudy({ task_i: i + 1 });
          saved = true;
        }
        await showTask(version);  // a failing next() on the last task reaches primary's message
      }, true);
      const update = () => { nextTask.disabled = !chosen(fit); };
      fit.onchange = e => {
        logEvent({ event: "fit_rated", task_id: task.task_id, request_no: turn.rn, rating: Number(e.target.value) });
        update();
      };
      turn.append(el("div", { className: "rating" }, fit));
      $("#studybar").append(nextTask);
      fit.querySelector("input").focus();
    };
    $("#studybar").append(done);
  };
}

// ---------- End of an interface ----------
function slider([name, definition, low, high], i) {
  const input = el("input", { type: "range", min: 0, max: 100, step: 5, value: 50 });
  input.setAttribute("aria-label", name);
  const value = el("span", { className: "value", textContent: "not set" });
  const node = el("div", { className: "tlx" },
    el("strong", { textContent: name }), el("span", { className: "label", textContent: definition }),
    el("div", { className: "track" }, el("span", { textContent: low }), input, el("span", { textContent: high })), value);
  node.dataset.index = String(i);
  const mark = () => { node.dataset.set = "1"; value.textContent = input.value; };
  input.oninput = mark;
  // Clicked, or set with a key, at its starting point (50) fires no "input", so it stayed "not set" and people moved it
  // off 50 to answer (browser run, Dec 1): that counts as an answer too.
  const answered = () => { mark(); input.dispatchEvent(new Event("change")); };
  input.addEventListener("pointerup", answered);
  input.addEventListener("keyup", e => { if (/^(Arrow|Home|End|Page)/.test(e.key)) answered(); });
  return { node, input };
}

async function endOfInterface(version) {
  state.onTurnDone = null;
  state.onTurnStart = null;
  state.taskId = null;
  // This interface's memories, as the participant left them: switched to first, as after "Back one step" from the
  // other interface the server still has that one's list (chaos run, Nov 29).
  await enterPhase("tasks", version, false);
  const memories = await getJSON("/api/memories");
  const scoped = modeOf(version) === "changed";
  // Label check (section 16.4): for each task, should the assistant have used the set's memory? Descriptive only, not
  // used to exclude. The situation is shown again: without it the question tested recall (self-pilot, Nov 26). It
  // comes once, last, after the second interface, for both: shown after the first, it revealed the design (every
  // memory misfires twice and helps once) before period 2.
  const yesNo = [["yes", "Yes"], ["no", "No"]];
  const labels = version === 1 ? [0, 1].flatMap(v => study.interface_tasks[v].map(task => ({ task,
    node: choice(`label-${task.task_id}`, `${NAMES[v]}: "${task.prompt}" Situation: ${task.situation} In this request, `
      + `should the assistant have used ${quote(task.target_memory_text)}?`, yesNo) }))) : [];
  const decisions = memories.map(m => {
    const options = [["keep", "Keep"]];
    if (scoped && m.rules?.length) options.push(["keep_with_rules", "Keep, with its current rules"]);
    options.push(["delete", "Delete"]);
    const node = choice(`decide-${m.id}`, m.text, options);
    node.classList.add("inline");  // one line per memory: the form was two screens of stacked Keep / Delete
    return { m, node };
  });
  const comfort = COMFORT.map((text, k) => scale(`comfort-${version}-${k}`, text, AGREE));
  const willing = scale(`willing-${version}`, "If this assistant asked for more information about you to personalize "
    + "its answers, how willing would you be to share it?", WILLING);
  const sliders = TLX.map(slider);
  const go = primary("Continue", async () => {
    go.disabled = true;
    await post("/api/study/post-interface", {
      version,
      labels: Object.fromEntries(labels.map(l => [l.task.task_id, chosen(l.node)])),
      decisions: Object.fromEntries(decisions.map(d => [d.m.id, chosen(d.node)])),
      comfort: comfort.map(c => Number(chosen(c))),
      willingness: Number(chosen(willing)),
      tlx: sliders.map(s => Number(s.input.value)),
    });
    await next();
  }, true);
  const update = () => {
    go.disabled = labels.some(l => !chosen(l.node)) || decisions.some(d => !chosen(d.node)) || comfort.some(c => !chosen(c)) || !chosen(willing)
      || sliders.some(s => !s.node.dataset.set);
  };
  for (const node of [...labels.map(l => l.node), ...decisions.map(d => d.node), ...comfort, willing]) node.addEventListener("change", update);
  for (const s of sliders) for (const type of ["input", "change"]) s.input.addEventListener(type, update);
  screen(`You're done with ${NAMES[version]}`,
    el("p", { textContent: "From now on, what should it do with each memory?" }),
    ...decisions.map(d => d.node),
    el("p", { textContent: "How much do you agree with each statement?" }), ...comfort, willing,
    el("p", { textContent: "Think about the tasks you just did with this assistant. Move each slider to show how you "
      + "felt; every slider needs an answer." }),
    ...sliders.map(s => s.node),
    ...(labels.length ? [el("p", { textContent: "Last, think back to each request you made with both assistants." }),
      ...labels.map(l => l.node)] : []),
    actions(go));
}

function preference() {
  if (study.preference) return thanks();
  const which = choice("preferred", "Which assistant would you rather use?",
    [["A", "Assistant A"], ["B", "Assistant B"], ["none", "No preference"]]);
  const why = choice("reason", "What is the main reason?", REASONS);
  const go = primary("Continue", async () => {
    go.disabled = true;
    await post("/api/study/preference", { preferred: chosen(which), reason: chosen(why) });
    study.preference = true;
    thanks();
  }, true);
  for (const node of [which, why]) node.onchange = () => { go.disabled = !chosen(which) || !chosen(why); };
  screen("One last question", which, why, actions(go));
}

/** Show the screen for the participant's current step and phase. */
export function render() {
  $("#input").readOnly = false;
  state.onTurnDone = null;
  state.onTurnStart = null;
  const version = { [STEP.first]: 0, [STEP.second]: 1 }[study.step];
  if (version !== undefined) {
    // The tutorial comes before the phase sets the title: without this the header showed "Version 3" (unslop, Dec 1)
    state.studyTitle = NAMES[version];
    $("#version").textContent = NAMES[version];
    if (study.phase === "practice") return practice(version);
    if (study.phase === "tasks") return tasks(version);
    return tutorial(version);
  }
  state.studyTitle = "";
  $("#version").textContent = "Assistant";
  if (study.step === STEP.questionnaire) return study.phase === "waiting" ? waiting() : questionnaire();
  if (study.step === STEP.firstEnd) return endOfInterface(0);
  if (study.step === STEP.secondEnd) return endOfInterface(1);
  if (study.step === STEP.preference) return preference();
  return welcome();
}

/** Resume a session that is in progress when the page loads. */
export async function initStudy() {
  study = await getJSON("/api/study");
  if (!study.participant) return;
  document.body.classList.add("study");
  render();
}
