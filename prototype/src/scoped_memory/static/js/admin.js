// The researcher's live view (/admin): polls /api/admin/live and shows every participant's progress, the events
// they log, and the load on the model server. All text goes in with textContent (it is participants' and the model's).

import { getJSON } from "./api.js";
import { $, el } from "./dom.js";

const POLL_MS = 2000;
const KEEP = 1500;  // events kept on the page
const QUIET_S = 180;  // a participant mid-session with no event for this long is flagged
const STEPS = 7;
const NAMES = { memory_list: "Memory List", scoped_memory: "Scoped Memory" };
const SHORT = { memory_list: "List", scoped_memory: "Scoped" };

// Which filter group each event belongs to.
const GROUPS = {
  Messages: ["request_sent", "answer_shown", "answer_regenerated", "new_chat"],
  "Memories and rules": ["memory_added", "memory_edited", "memory_removed", "memory_restored", "rule_saved",
    "rule_removed", "dont_use_again"],
  "Cards": ["fix_opened", "fix_chosen", "switch_changed", "rule_suggested", "quick_rule_offered", "rule_preview_changed"],
  "Memory checks": ["effect_computed", "effects_shown", "rule_match"],
  "Study steps": ["study_started", "study_resumed", "study_left", "step_changed", "phase_started", "task_done",
    "fit_rated", "comprehension_check", "consent_given", "answers_saved", "post_interface_answered",
    "preference_answered", "study_completed"],
  Errors: ["error_shown"],
};
const GROUP_OF = Object.fromEntries(Object.entries(GROUPS).flatMap(([g, names]) => names.map(n => [n, g])));
const groupOf = e => GROUP_OF[e.event] || "Other";

const memoryText = {};  // "participant/memory id" -> text, learned from the events
const mem = (e, id = e.memory_id) => memoryText[`${e.participant}/${id}`] || id || "";
function learn(e) {
  const put = (id, text) => { if (id && text) memoryText[`${e.participant}/${id}`] = text; };
  put(e.memory_id, e.memory_text || e.new_text);
  for (const m of e.given_to_model || []) put(m.id, m.text);
}

const SUMMARY = {
  request_sent: e => `→ ${e.request_text}${e.redo ? "  (answer again)" : e.repeat_of_request ? "  (sent again)" : ""}`,
  answer_shown: e => `← ${e.answer_text}  (${e.total_time} s)`,
  answer_regenerated: e => `Answer rewritten with ${(e.given_to_model || []).length} memories`,
  effect_computed: e => `${e.failed ? "CHECK FAILED" : e.severity}: ${e.memory_text}`,
  effects_shown: e => `Checks done: ${(e.memory_ids || []).length} changed, used ${(e.used_in_answer || []).length}`,
  rule_match: e => `Rules kept out ${Object.keys(e.output_excluded || {}).length} memories`,
  memory_added: e => `Added "${e.new_text}"`,
  memory_edited: e => `Edited "${e.old_text}" → "${e.new_text}"`,
  memory_removed: e => `Removed "${mem(e)}"`,
  memory_restored: e => `Restored "${mem(e)}"`,
  rule_saved: e => `Rule on "${mem(e)}": not for ${e.rule_text}`,
  rule_removed: e => `Rule removed from "${mem(e)}": ${e.rule_text}`,
  fix_opened: e => `Opened card "${mem(e)}" (${e.source})`,
  fix_chosen: e => `Card choice ${e.action} on "${mem(e)}"`,
  switch_changed: e => `${e.value === "off" ? "Not for this answer" : "Use again"}: "${mem(e)}"`,
  error_shown: e => `${e.type}${e.detail ? `: ${e.detail}` : ""}`,
  task_done: e => `Task done in ${Math.round((e.time_on_task_ms || 0) / 1000)} s`,
  fit_rated: e => `Fit rating ${e.rating}`,
  step_changed: e => `Step ${e.step} of ${STEPS}`,
  phase_started: e => `${e.phase}, assistant ${e.version}${e.fresh ? "" : " (resumed)"}`,
  study_started: e => `Started: cell ${e.cell}, block ${e.block ?? "none (pilot)"}`,
};
// One line: whitespace folded and Markdown markers (answers' **bold**, # headings) dropped.
const summary = e => (SUMMARY[e.event]?.(e) ?? "").replace(/\*\*|__|^#+\s*/gm, "").replace(/\s+/g, " ").slice(0, 400);

const state = { since: 0, events: [], people: [], now: Date.now(), paused: false, picked: "",
  groups: new Set([...Object.keys(GROUPS), "Other"]), search: "" };

const time = ts => {
  if (!ts) return "";
  const d = new Date(ts), clock = d.toLocaleTimeString([], { hour12: false });
  return d.toDateString() === new Date(state.now).toDateString() ? clock : `${d.toLocaleDateString()} ${clock}`;
};
const ago = ts => {
  if (!ts) return "";
  const s = Math.max(0, Math.round((state.now - new Date(ts)) / 1000));
  return s < 60 ? `${s} s ago` : s < 3600 ? `${Math.floor(s / 60)} min ago` : `${Math.floor(s / 3600)} h ago`;
};

function renderHealth(h) {
  const tile = (label, value, warn = false, text = false) =>
    el("div", { className: `tile${warn ? " warn" : ""}${text ? " text" : ""}` }, el("b", { textContent: String(value) }),
      el("span", { className: "label", textContent: label }));
  const calls = h.model_calls_max ? `${h.model_calls_running} / ${h.model_calls_max}` : "n/a";
  $("#health").replaceChildren(
    tile("participants", state.people.length),
    tile("in progress", state.people.filter(p => p.created && !p.completed).length),
    tile("model calls now", calls, h.model_calls_max && h.model_calls_running >= h.model_calls_max),
    tile("memory checks queued", h.checks_queued, h.checks_queued > 50),
    tile("errors, last 5 min", h.errors_last_5_min, h.errors_last_5_min > 0),
    tile("model", h.mock ? `${h.model} (mock)` : h.model, h.mock, true),
  );
}

function status(p) {
  const recentError = state.events.some(e => e.participant === p.participant && e.event === "error_shown"
    && state.now - new Date(e.ts) < 5 * 60 * 1000);
  if (p.completed) return ["done", "done"];
  if (recentError) return ["error", "error in last 5 min"];
  if (!p.last_ts) return ["", "not started"];
  const quiet = (state.now - new Date(p.last_ts)) / 1000;
  return quiet > QUIET_S ? ["quiet", `no events for ${ago(p.last_ts).replace(" ago", "")}`] : ["active", "active"];
}

function renderPeople() {
  const head = el("tr", {}, ...["Participant", "Status", "Where", "Assistant now", "Order", "Cell / block", "Tasks done",
    "Messages", "Memory changes", "Errors", "Checks running", "Last event"].map(t => el("th", { textContent: t,
    className: ["Tasks done", "Messages", "Memory changes", "Errors", "Checks running"].includes(t) ? "num" : "" })));
  const rows = state.people.map(p => {
    const [cls, text] = status(p);
    const total = (p.tasks || []).reduce((a, b) => a + b, 0);
    const where = p.completed ? "finished" : p.phase === "tasks"
      ? `step ${p.step + 1}/${STEPS}, task ${p.task_i + 1} of ${(p.tasks || [])[0] || "?"}` : `step ${p.step + 1}/${STEPS}, ${p.phase || ""}`;
    const pilot = p.block == null ? " (pilot)" : "";
    const row = el("tr", { className: `pick${state.picked === p.participant ? " on" : ""}`, tabIndex: 0 },
      el("td", {}, el("strong", { textContent: p.participant })),
      el("td", {}, el("span", { className: `badge ${cls}`, textContent: text })),
      el("td", { textContent: where }),
      el("td", { textContent: NAMES[p.interface] || "" }),
      // short names keep the column to one line; the full names on hover
      el("td", { textContent: (p.order || []).map(i => SHORT[i]).join(" → "), title: (p.order || []).map(i => NAMES[i]).join(" → "),
        className: "nowrap" }),
      el("td", { textContent: `${p.cell ?? ""} / ${p.block ?? "none"}${pilot}` }),
      el("td", { className: "num", textContent: total ? `${p.tasks_done || 0} / ${total}` : String(p.tasks_done || 0) }),
      el("td", { className: "num", textContent: String(p.messages || 0) }),
      el("td", { className: "num", textContent: String(p.memory_changes || 0) }),
      el("td", { className: "num", textContent: String(p.errors || 0) }),
      el("td", { className: "num", textContent: String(p.checking || 0) }),
      el("td", { textContent: p.last_event ? `${p.last_event}, ${ago(p.last_ts)}` : "" }));
    const pick = () => { state.picked = state.picked === p.participant ? "" : p.participant; renderFilters(); render(); };
    row.onclick = pick;
    row.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } };
    return row;
  });
  $("#people").replaceChildren(el("thead", {}, head),
    el("tbody", {}, ...(rows.length ? rows : [el("tr", {}, el("td", { colSpan: 12, className: "muted", textContent: "No participants yet." }))])));
}

function renderFilters() {
  const who = el("select", {}, el("option", { value: "", textContent: "Everyone" }),
    ...state.people.map(p => el("option", { value: p.participant, textContent: p.participant, selected: p.participant === state.picked })));
  who.setAttribute("aria-label", "Participant");
  who.onchange = () => { state.picked = who.value; render(); };
  const boxes = [...Object.keys(GROUPS), "Other"].map(g => {
    const box = el("input", { type: "checkbox", checked: state.groups.has(g) });
    box.onchange = () => { box.checked ? state.groups.add(g) : state.groups.delete(g); render(); };
    return el("label", {}, box, g);
  });
  const search = el("input", { type: "search", placeholder: "Search events", value: state.search });
  search.setAttribute("aria-label", "Search events");
  search.oninput = () => { state.search = search.value.toLowerCase(); renderFeed(); };
  $("#filters").replaceChildren(who, ...boxes, search);
}

const shown = e => (!state.picked || e.participant === state.picked) && state.groups.has(groupOf(e))
  && (!state.search || JSON.stringify(e).toLowerCase().includes(state.search));

let drawn = 0;  // the newest seq already on the page, to flash only new rows
function renderFeed() {
  const open = new Set([...document.querySelectorAll("#feed li")].filter(li => li.querySelector("details[open]"))
    .map(li => li.dataset.seq));  // rows the researcher opened stay open across refreshes
  const items = state.events.filter(shown).slice(-400).reverse().map(e => {
    const details = el("details", {},
      el("summary", {},
        el("span", { className: "label", textContent: time(e.ts) }),
        el("strong", { className: "who", textContent: e.participant }),
        el("span", { className: "ev label", textContent: e.event }),
        el("span", { className: "what", textContent: summary(e) || (e.task_id ? `task ${e.task_id}` : "") })));
    // The full event only when opened: some carry whole answers.
    details.ontoggle = () => {
      if (details.open && !details.querySelector("pre")) details.append(el("pre", { textContent: JSON.stringify(e, null, 2) }));
    };
    const cls = [groupOf(e) === "Errors" || e.failed ? "error" : "", e.seq > drawn && drawn ? "new" : ""].join(" ").trim();
    const li = el("li", { className: cls }, details);
    li.dataset.seq = String(e.seq);
    if (open.has(li.dataset.seq)) { details.open = true; details.ontoggle(); }
    return li;
  });
  $("#feed").replaceChildren(...(items.length ? items : [el("li", { className: "muted", textContent: "No events match." })]));
  drawn = state.events.at(-1)?.seq || drawn;
}

function render() {
  renderPeople();
  renderFeed();
}

async function poll() {
  if (!state.paused) {
    try {
      const data = await getJSON(`/api/admin/live?since=${state.since}`);
      if (data.seq < state.since) { state.events = []; drawn = 0; }  // the server restarted: its numbering did too
      state.since = data.seq;
      state.now = new Date(data.now).getTime();
      data.events.forEach(learn);
      state.events = [...state.events, ...data.events].slice(-KEEP);
      const before = state.people.map(p => p.participant).join();
      state.people = data.participants;
      if (before !== state.people.map(p => p.participant).join()) renderFilters();
      renderHealth(data.health);
      // Only redraw the feed if something new came in, so an open row or a selection is not disturbed for nothing.
      renderPeople();
      if (data.events.length) renderFeed();
      $("#status").textContent = `Updated ${time(data.now)}`;
    } catch (err) {
      $("#status").textContent = err.status === 401 ? "Signed out: reload to sign in" : `Not updating: ${err.message}`;
    }
  }
  setTimeout(poll, POLL_MS);
}

$("#pause").onclick = () => {
  state.paused = !state.paused;
  $("#pause").textContent = state.paused ? "Resume" : "Pause";
  $("#pause").setAttribute("aria-pressed", String(state.paused));
  $("#status").textContent = state.paused ? "Paused" : "Resuming";
};
renderFilters();
poll();
