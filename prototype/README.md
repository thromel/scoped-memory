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
| `SCOPED_MEMORY_STUDY_DIR` | `study` | The consent text |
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

## Study sessions
Press Ctrl+Shift+Y for the researcher panel: enter a participant code, pick the
counterbalancing cell (1-4: first interface x request-set swap; the panel suggests the next
one and counts completed participants per cell), tick whether the participant has an AI or HCI
background, and start. An existing code resumes where it stopped. Participants only ever see
"Assistant A" (the first interface in their session) and "Assistant B".

The participant goes through 8 steps and cannot go back (the researcher panel can):
1. Welcome and consent. 2. 10 to 15 facts. 3. 8 request pairs (at least 2 of each type), each
request with a private note. 4. Judgments before the task: Yes / No / Unsure for every candidate
memory of all 16 requests, no answers shown. 5 and 6. Each interface: tutorial, a practice
request, 6 requests (first requests of its 3 pairs, then the second ones) with fit ratings,
then NASA-TLX, control and trust. 7. The same judgments for the 12 requests used, in a new
order. 8. Thank you.

Candidate memories are computed once, at the end of step 3: retrieval on each request against
the original memories (`m01`...), topped up to at least 3 by a ranking call when retrieval
picks fewer, and stored with a snapshot of those memories. All scoring reads
the snapshot, never an interface's edited store. After step 4 the app picks 6 of the 8 pairs,
invisibly: a pair is eligible when its second request has a candidate judged No and one judged
Yes; each interface gets one eligible pair of each type (within a type, more No items first,
then entry order). When that is impossible the participant sees a neutral "let the researcher
know" screen. The panel lists every selection run, why each pair of the short type is not
eligible (its second request, candidates and judgments), and "Ask for one more pair"; it then
follows that pair (being written, being judged, run again). If a type is still short after one
extra pair of that type, eligible pairs of other types fill its place and `pairs.csv` records
each substitute; if there are not 6 eligible pairs at all, the panel asks for a pair of any type.

Each interface starts from its own fresh copy of the original memories with no rules, and every
request starts a new conversation. Scored requests are sent exactly as written (the box is
read-only and the server refuses an edited first message); follow-ups are free text after the
first answer. The rule-editor preview lists only requests already completed in that interface,
plus made-up examples, and logs which request ids it showed. Memory List has
"Don't use this again" next to Edit and Remove. For every message the server logs the
candidates, what rules and removals or edits excluded, and the exact memories and system
prompt given to the model.

"Export study data" downloads the current participant as a zip of CSV tables (participants,
memories, pairs, requests, candidates, judgments, answers, actions, rules, rule matches,
questionnaire, effect lines) plus `effect_line_sample.csv` (N effect comparisons with empty
rater columns, N in the panel) and the blind coding files: `coding_sheet.csv` (first answers of
first requests, and first and final answers of second requests, one row per candidate memory,
shuffled, with nothing that reveals participant, interface or judgments; an unchanged final
answer appears once and the key maps it to both answer types; coders fill
`coder_consistent_use` with yes, no or ambiguous) and `coding_key.csv`, which
coders never see. `rule_matches.csv` applies each saved rule to every request where its memory
is a candidate (cached in the participant's folder). "Export all participants" does the same
over everyone. `analysis/compute_metrics.py` at the repository root turns the export and the
coders' results into the study measures.

`study/consent.md` holds the full consent form (placeholder until the final text, which must
name the Alliance's Aleph service).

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
  study.py        study plan: original memories, request pairs, judgment items, pair selection
  export.py       CSV tables, blind coding sheet and the zip export
  services.py     the shared objects routes depend on, and event logging
  schemas.py      request bodies
  routes/         chat, memories and rules, settings, prompts, study
  static/         index.html, css/app.css, js/ (ES modules)
study/            the consent text, edited by the researcher
tests/            API and unit tests, run against the mock client
```

## Develop
```
uv run pytest           # tests
uv run ruff check .     # lint
uv run ruff format .    # format
```
