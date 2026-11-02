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
| `MODEL` | `gpt-oss-120b` | Model when none is picked in Settings |
| `SCOPED_MEMORY_DATA_DIR` | `data` | Where memories, settings and logs are stored |
| `SCOPED_MEMORY_STUDY_DIR` | `study` | Identification items and consent text |
| `PARTICIPANT` | `P00` | Code written to the log outside study sessions |
| `HOST`, `PORT` | `127.0.0.1`, `8000` | Where the server listens |

## Versions (Settings, bottom of the sidebar)
| Version | Under each answer |
|---|---|
| 1 | Nothing: memory is used silently |
| 2 | "Memories used": memory names, with Edit and Remove |
| 3 | "What your memories changed": effect lines, a Use switch, Fix menu and rules |

Settings also picks the model (Qwen 3.5 122B was the fastest always-on Aleph model) and
hides the header model picker for participants.

## Study sessions (Study 2)
Press Ctrl+Shift+Y for the researcher panel: enter a participant code, choose the first
interface (`memory_list` = Version 2 or `scoped_memory` = Version 3), whether to swap request
sets and identification sets, and start. The panel suggests the counterbalancing cell for the
next participant (first interface x request-set swap) and counts completed participants per
cell. An existing code resumes where it stopped. Participants only ever see "Assistant A"
(the first interface in their session) and "Assistant B".

The participant goes through 9 steps and cannot go back (the researcher panel can):
1. Welcome and consent. 2. 10 to 15 facts. 3. 12 requests in 6 pairs (2 of each type), each
with a private note. 4. Identification task, set 1. 5 and 6. Each interface: tutorial, a
practice request, 6 requests (first requests of its 3 pairs, then the second ones) with fit
ratings, then NASA-TLX, control and trust. 7. Yes/No judgments of every candidate memory for
all 12 requests (no answers shown), then identification set 2. 8. Shared-facts questions:
5 given facts x 4 requests (Yes / No / It depends), in random order, and a closing question. 9. Thank you.

Each interface starts from its own fresh copy of the step-2 facts (`original_memories`, ids
`m01`...), with no rules and an empty conversation. Inside an interface the requests share one
conversation, so a correction typed in chat carries over. For every request the server logs
its candidate memories (retrieval over the original memories, before any rule, edit or removal),
what rules and removals excluded, and the exact memories and system prompt given to the model.

"Export study data" downloads the current participant as a zip of CSV tables (participants,
memories, requests, candidates, actions, judgments, identification, questionnaire, shared
facts, effect lines) plus `effect_line_sample.csv`, a random sample of N effect comparisons (N in the panel)
with empty columns for two raters. "Export all participants" does the same over everyone.
`analysis/compute_metrics.py` at the repository root turns either zip into
`metrics_by_participant.csv` (correct memory use on later requests and the other measures).

Study content the researcher edits without code changes, in `study/`:
- `identification_items.json`: the example user's 10 memories and 8 answers (two sets of 4),
  each with the memory ids that shaped it. The answers are placeholders until replaced.
- `shared_facts.json`: the step-8 facts, their four requests (one per request type) and the
  closing question.
- `consent.md`: the full consent form (placeholder until the final text).

Effect lines follow a fixed protocol: answers and the answers without each memory use the same
model and system prompt at temperature 0, and the comparison counts only a different
recommendation, plan, amount or constraint. Each comparison is logged with the answer without
the memory, the raw comparison output and the version of each prompt.

"Prompts" in the same panel shows every prompt the app sends (assistant instructions, memory
guidance, retrieval, effect lines, rule matching, suggestions and rewording). Edits are checked
before saving, stored in `data/prompts.json`, and each request logs a `prompts_version`.

Participant data lives in `data/participants/<code>/` (never committed). The server runs one
session at a time: anything done in another browser tab while a session runs is logged under
that participant.

## How it works
For each request the server:
1. Leaves out memories whose rules cover the request (Version 3 only).
2. Picks at most four relevant memories, as memory products do, and streams the answer. In a
   study request whose memories are unchanged, the prompt gets exactly the candidates minus
   what rules leave out, so the two interfaces never differ by a second, random retrieval.
3. In parallel, writes the answer without each of those memories, then compares each pair
   to write the effect lines. This runs in every version so answers arrive at the same speed.

## Code layout
```
src/scoped_memory/
  app.py          app factory: routes, static files, no-cache header
  config.py       environment variables, versions (modes) and models
  store.py        JSON files: settings, per-participant memories, study state, event log
  llm.py          Aleph client and a mock client
  prompts.py      every prompt, with researcher edits and validation
  memory.py       assistant prompt, memory retrieval, rule matching
  turns.py        messages in the session, the conversation, and the effect-line comparison
  study.py        Study 2 plan: original memories, request pairs and sets, judgment items
  export.py       Study 2 CSV tables and the zip export
  services.py     the shared objects routes depend on, and event logging
  schemas.py      request bodies
  routes/         chat, memories and rules, settings, prompts, study
  static/         index.html, css/app.css, js/ (ES modules)
study/            identification items and consent text, edited by the researcher
tests/            API and unit tests, run against the mock client
```

## Develop
```
uv run pytest           # tests
uv run ruff check .     # lint
uv run ruff format .    # format
```
