# Scoped Memory prototype

A ChatGPT-style assistant for the user study. Under each answer it can show which memories
shaped it and what each one changed, let people turn a memory off for that answer, and save
rules for when not to use a memory. Answers come from Aleph on Vulcan (OpenAI-compatible API).

## Run
```
cd prototype
TYK_KEY=$(security find-generic-password -a TYK_KEY -w) uv run scoped-memory
```
Open http://localhost:8000. `uv` installs everything on first run. For fake answers with no
API calls, use `MOCK=1 uv run scoped-memory` instead.

| Variable | Default | Meaning |
|---|---|---|
| `TYK_KEY` | (required unless `MOCK=1`) | Aleph key. Never put it in browser code, Git or logs. |
| `MOCK` | off | `1` for fake answers |
| `MODEL` | `qwen35-122b` | Model when none is picked in Settings (the task sets were pre-tested on it) |
| `SCOPED_MEMORY_DATA_DIR` | `data` | Where memories, settings and logs are stored |
| `SCOPED_MEMORY_STUDY_DIR` | `study` | Questionnaire, task sets and consent text |
| `PARTICIPANT` | `P00` | Code written to the log outside study sessions |
| `HOST`, `PORT` | `127.0.0.1`, `8000` | Where the server listens |
| `RESEARCHER_PASSWORD` | none | Needed whenever other devices can reach the server: guards the researcher panel, export, pre-test, prompts and free use |
| `MODEL_CALLS` | `14` | Model calls running at once, across all participants |
| `MODEL_RATE` | `4` | Model calls started per second, across all participants (the gateway answers 429 to bursts) |

## What people see
Two versions are compared in the study; a third (nothing shown) is kept for free use. Participants
see them only as "Assistant A" and "Assistant B". The version is picked in Settings (bottom of the
sidebar) or by the study.

| Version | In the study | Under each answer |
|---|---|---|
| 1 | not used | Nothing: memory is used silently |
| 2 | **Memory List** | "Used …" names each memory the answer used. A name opens a card: Edit, Remove, and "Not for this answer" |
| 3 | **Scoped Memory** | The same line and card, plus underlines on what each memory changed, and the card's main action: "When shouldn't I use this?" |

![Memory List: the Used line and a memory's card with Edit, Not for this answer and Remove](../docs/media/memory-list-card.png)

In Scoped Memory the parts of the answer a memory changed are underlined, and an underline opens
the same card. The card suggests a situation, worded from the request and checked by the rule
matcher to cover it, and says what the memory would still be used for. Saving it makes a rule:
the memory is left out of any later request the rule covers, before the model sees it.

![Scoped Memory: underlines on the answer, and the card for "Is on a tight budget" suggesting "Plans for me and a partner"](../docs/media/scoped-card.png)

![The whole flow: the answer streams, its memories are checked, a rule is saved from an underline, and "Answer again with your changes" writes it without the budget memory](../docs/media/scoped-memory-demo.gif)

A saved rule and an edit both apply from the next answer, in both versions, and both then offer
"Answer again with your changes". Only "Not for this answer" changes the answer on screen: it
shows the answer written without that memory, for this answer only. Rules are listed under their
memory in the sidebar; removed memories are listed with Restore.

| | |
|---|---|
| ![The answer rewritten without a memory, with Undo, and a note that a rule left a memory out](../docs/media/not-for-this-answer.png) | ![The sidebar: a rule under the budget memory, with Remove](../docs/media/sidebar-rules.png) |

Answers start after the same wait in both versions. Scoped Memory checks the request against every saved rule
before answering; in a study task Memory List waits as long as one of those checks took at the same task position
(`yoke.py`, kept in `data/answer_waits.json`, logged as `rule_check_ms` and `yoked_delay_ms`).

The "Used" line fills in as each memory's check finishes, at the same pace in both versions
("Checking your memories" with a bar until then). A change is shown once its first two checks pass
and withdrawn if the last one fails (logged as `shown_early_then_withdrawn`). The answers without
each memory start with the answer's first word, so on the real model the checks settle within
seconds of the answer.

Answers do not say which memories they used. Qwen 3.5 opened nearly every answer with "Since you ...",
which showed participants what was used in both versions. The instructions now make each relevant
memory a silent requirement of the request (see `MEMORY_GUIDE` in `prompts.py`): "Since you ..." fell
from 64 of 64 probe answers to about 1 in 17, and the task sets were re-checked with those answers.

Settings also picks the model (Qwen 3.5 122B was the fastest always-on Aleph model) and
hides the header model picker for participants.

## Study sessions
<img src="../docs/media/researcher-panel.png" alt="The researcher panel: participant code, counterbalancing cell (Random by default), completed counts per cell, and every participant with their progress and join link" width="360" align="right">

Press Ctrl+Shift+Y for the researcher panel: enter a participant code and start. The
counterbalancing cell (1-4: first interface x which half of the task sets goes first) is drawn
by the server in random blocks of four ("Random", the default); pick a cell only for pilots,
which then have no block and are not analysed. The panel counts completed participants per cell.
An existing code resumes where it stopped. Starting gives the participant's join link: "Open
here" shows their session in this browser; "Copy link" is for another device. The panel lists
every participant with their progress and link. Participants only ever see "Assistant A" (the
first interface in their session) and "Assistant B".

<br clear="right">

**Live view.** "Live view" in the panel (or `/admin`, researcher sign-in) shows every
participant's step, task and status (active, quiet for more than 3 minutes, an error in the last 5
minutes, done), their counts, the memory checks still running, and the model's load, every 2
seconds. Each poll reads only the lines the logs gained since the last one. Below it, every event
as it is logged, filtered by person (click their row) or kind, or searched; open one for all its
fields.

![The live view while a participant works: progress, counts and the event feed update every 2 seconds](../docs/media/live-view-demo.gif)

![An event opened in the feed: every field of a request, including the memories given to the model](../docs/media/live-feed.png)

### Several participants at once
One server runs any number of sessions. Each participant has their own folder, settings and
conversation, picked by the cookie their join link sets; the model client and prompts are
shared. A browser shows one participant at a time, so each participant needs their own device
(or browser profile). Start the server where those devices can reach it, with a password:
```
TYK_KEY=$(security find-generic-password -a TYK_KEY -w) RESEARCHER_PASSWORD=... HOST=0.0.0.0 uv run scoped-memory
```
Then sign in at `http://<server>:8000/login`, start each participant, and open their link on
their device. Without `RESEARCHER_PASSWORD` the server trusts every browser, which is only
safe when it listens on `127.0.0.1`. The app has no HTTPS of its own: on a network you do not
control, put it behind a reverse proxy with HTTPS.

The participant goes through 7 steps and cannot go back (the researcher panel can):
1. Welcome and consent. 2. A short questionnaire; each answer becomes a memory, then "Did you
answer as yourself or as an invented person?" 3. Assistant A: tutorial, a practice request, 12
tasks. 4. End of Assistant A: the label check (for each of the 12 tasks, should the assistant have
used the set's memory?), what to do with each remaining memory, comfort, willingness to share,
NASA-TLX. 5 and 6. The same for Assistant B. 7. Which assistant they prefer and why, then thank you.

Eight questions are target questions and every option of them has its own task set; two are
fillers. So each participant gets 8 sets, one per topic, split 4 and 4 between the interfaces,
alternating by topic (if a set is marked not kept, fewer match: the participant waits and the
panel shows an alert). Each set has a conflict task (the memory should not apply), a later task
(a different request of the same type), and a should-apply task in the same domain, in the fixed
order C1, C2, L1, C3, L2, S1, C4, L3, S2, L4, S3, S4. Each prompt contains its cue (`cue_text`),
the detail that decides whether the memory applies. A task card shows the situation (never sent
to the model) and the request, which is sent exactly as written; follow-ups after the first
answer are corrections and never write to memory. Each task ends with a fit rating.

![A study task: Task 1 of 12, the situation the assistant doesn't know, the request as written, the answer with its Used line, and "I'm done with this answer"](../docs/media/study-task-answered.png)

Each interface starts from its own fresh copy of the memories with no rules, and every task
starts a new conversation. Every memory not left out by a rule goes into the prompt. The
relevance step (which memories to check for an effect) is deterministic: helper calls run at
temperature 0 and the same text with the same memories reuses its result. For every message the server logs the
exact memories and system prompt given to the model, what rules or deletions left out, the rule
matcher's input and output, switches, and every action. The comparison step (did each memory make
a meaningful change?) runs and is logged in both interfaces; it writes the effect lines and
`target_effect_first_answer`; the task's target memory is always checked. The study outcome is
scored after the sessions by the outcome judge, which reads one answer at a time (the model
server is not deterministic, so two answers can differ without any memory mattering):
`uv run python -m scoped_memory.score study-data-all.zip scored/` adds
`target_applied_first_answer` to `tasks.csv`, and `compute_metrics.py` uses it. The judge reads
the target as the questionnaire created it, even after an edit, so an answer that follows a narrowed
wording ("Keeps costs low when paying with my own money") does not count as applying the memory. The relevance step is
also run over the original memories (with edits, ignoring rules and removals); when it picks a
memory the person removed,
the answer shows "I no longer have ..." in both interfaces. Scoped Memory lists checked memories
with no clear change under "Used, no clear change"; Memory List names every checked memory. The rule-editor preview lists only tasks already completed in that interface.

"Export study data" downloads the current participant as a zip of CSV tables (participants,
questionnaire, memories, tasks, sets, label check, answers, actions, rules, memory decisions
(with `removed_in_tasks` for memories removed during the tasks), post-interface, preference,
effect lines) plus `effect_line_sample.csv` (N effect comparisons with empty rater
columns, N in the panel). "Export all participants" does the same over everyone, skipping
folders saved by earlier study designs. `analysis/compute_metrics.py` at the repository root
turns the export into the study measures and the paired comparison.

"Run template pre-test" in the panel (or `uv run python -m scoped_memory.pretest out.csv`) runs
every task set 10 times per task, each time with the target memory and a random realistic answer to
every other question, and writes `pretest_results.csv`: how often the outcome judge says the answer
applied the target, how often two verdicts on the same answer differ (flip rate), how often it says an
answer written without the target applied it, and whether the set is kept: for each of its three tasks,
applied in at least 8 of 10 runs, and judged applied without the target in at most 2. The reason a
memory does not fit a task is in the situation card, not the prompt; when the prompt gives the
reason, the model leaves the memory out unprompted and the later task succeeds whatever the
participant did. It also writes `applied_label_sheet.csv` (60 answers,
half written without the target, for people to label) and `applied_label_key.csv` (the judge's
verdicts); `analysis/effect_agreement.py` reports their agreement and Cohen's kappa.

Study content the researcher edits without code changes, in `study/`:
- `questionnaire.json`: the questions; each option has the memory it creates.
- `task_sets.json`: the task sets (target option, three tasks with prompt, situation and
  expected use) and the filler memories for the pre-test.
- `consent.md`: the consent text on the Welcome screen (`<!-- comments -->` are not shown).

Effect lines follow a fixed protocol: answers and the answers without each memory use the same
model and system prompt at temperature 0, and the comparison counts only a different
recommendation, plan, amount or constraint. The server gives a different answer to the same
request even at temperature 0, so one comparison is not evidence: with nothing removed it still
found a "change" in most checks. A change is shown only if it holds up three ways: the answer
without the memory lacks it, it follows from the memory (a separate check on the quoted part), and
a second answer without the memory lacks it too. On logged checks (Nov 19-20) this kept 78 of 95
real changes; when nothing was removed, it still showed a line in 18 of 131 checks, each for a
part of the answer that does follow from the memory. An earlier, stricter version (a second answer
with the memory had to have the same detail) cut that to 5 of 131 but hid about half of the target
memory's real effects in the pre-pilot (shown on 15 of 32 conflict tasks; 25 of 32 with the current
check), so it was dropped. The comparison quotes up to two parts of the answer; the second gets
the same three checks if the first fails, because the first is sometimes a part the other answer
happens to share (simulated sessions, Nov 21: the target memory's change was shown on 6 of 15
conflict tasks before and 11 of 12 after; on 128 pre-test answers, 104 then 113 real changes shown,
and 13 then 22 shown with nothing removed). Its line then reads: I wrote "..." because of this memory.

Rules are matched with the six example requests alongside the real one, and a rule being previewed
with the person's saved rules alongside it: asked about one request or one rule alone, the matcher
picks the nearest pair even when none fits (Nov 21: 6 of 34 matches in the simulated sessions were
wrong, 1 with the examples alongside). Each match is then confirmed on its own (`COVERS` in `prompts.py`), because
one list of matches differs from run to run and fires on a shared word: against a blind judge's labels for the two
controlled passes (Nov 22), the preview went from 428 to 439 of 451 pairs right (wrong matches 17 to 5) and matching
for answers from 212 to 215 of 217. The preview lists the request the rule is written for
first, marked "this request". Suggested rules are offered only if the same matcher says they cover the request
they are suggested for (all three if none does): in the controlled pass of Nov 23, 19 of 45 suggestions did not,
mostly because they named a reason the request does not state ("friends who don't play games"). A reply continues from the answer on screen, so after a memory is
switched off or a rule saved, the model no longer sees the original answer.

Each comparison is logged with the
answer without the memory, the raw comparison output, the checks (`verify`) and the version of
each prompt.

"Prompts" in the same panel shows every prompt the app sends (assistant instructions, memory
guidance, retrieval, effect lines, rule matching, suggestions and rewording). Edits are checked
before saving, stored in `data/prompts.json`, and each request logs a `prompts_version`.

Participant data lives in `data/participants/<code>/` (never committed). The server runs one
session at a time: anything done in another browser tab while a session runs is logged under
that participant.

### Judging the outcome
The study outcome (did the first answer apply the target memory?) is judged after the sessions by
a model on Aleph, twice per answer, and checked against a second person; the rules and commands are
in [`analysis/judge_prompt.md`](../analysis/judge_prompt.md). Two pages in `analysis/judge_tools/`
replace spreadsheets. Both are single HTML files: no server, no sign-in, and the files chosen are
read in the browser only.

`label.html` is for the second person, sent with their sheet. It shows one answer at a time with
its request and memory and nothing else (no participant, interface or other column); Yes and No by
click or the Y and N keys; evidence by selecting the part of the answer that follows from the
memory; the judge's rules a click away; their place kept if the browser closes. "Save labelled
file" writes the sheet in the format `effect_agreement.py` reads. It also labels the pre-test sheet
and the export's effect-line sample (asking which rater, and hiding the app's own verdict).

![Blind labelling: Yes or No by key, evidence by selection, progress at the top](../docs/media/labelling-demo.gif)

`review.html` is for the researcher: the scored `tasks.csv`, `answers.csv` and, once labelled, the
key and the labelled sheet. It shows the judge's "applied" rate by task role and interface, its
agreement with itself (pass 1 against pass 2) and with the person, and every answer, filtered to
where the passes disagree, the person disagrees, or the judge failed.

![Judge review: rates by task role and interface, agreement tiles, and every answer with its verdicts](../docs/media/judge-review.png)

## How it works
For each request the server:
1. Leaves out memories whose rules cover the request (Version 3 only).
2. Puts every remaining memory in the prompt, as saved memories do in memory products, and
   streams the answer.
3. Picks at most four likely relevant memories, plus the target on study tasks (deterministically:
   the same text and memories always give the same pick). After the answer, writes it again
   without each of those, compares each pair, and checks each change it finds: does it follow from the
   memory, and does a second answer without that memory lack it too. These run in the background,
   after calls a participant is waiting on. This runs in every version so answers arrive at the
   same speed.

## Code layout
```
src/scoped_memory/
  app.py          app factory: routes, static files, no-cache header
  config.py       environment variables, versions (modes) and models
  store.py        JSON files: settings, per-participant memories, study state, event log
  llm.py          Aleph client and a mock client
  prompts.py      every prompt, with researcher edits and validation
  memory.py       assistant prompt, relevance step, rule matching
  turns.py        messages in the session, the conversation, and the effect-line comparison
  study.py        study plan: memories from the questionnaire, task-set assignment, task order
  export.py       CSV tables and the zip export
  pretest.py      template pre-test runner
  services.py     the shared objects routes depend on, and event logging
  schemas.py      request bodies
  routes/         chat, memories and rules, settings, prompts, study, admin (the live view)
  static/         index.html, admin.html, css/app.css, js/ (ES modules)
study/            questionnaire, task sets and consent text, edited by the researcher
tests/            API and unit tests, run against the mock client
```

## Develop
```
uv run pytest           # tests
uv run ruff check .     # lint
uv run ruff format .    # format
```
