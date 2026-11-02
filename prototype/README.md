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
Press Ctrl+Shift+Y for the researcher panel: enter a participant code, choose the two
versions and their order, and start. An existing code resumes where it stopped. Each
participant's facts, requests, ratings and event log live in `data/participants/<code>/`
(never committed). "Export log" downloads everything as one JSON file.

"Prompts" in the same panel shows every prompt the app sends (assistant instructions, memory
guidance, retrieval, effect lines, rule matching, suggestions and rewording). Edits are checked
before saving, stored in `data/prompts.json`, and each request logs a `prompts_version`.

The server runs one session at a time: anything done in another browser tab while a
session runs is logged under that participant.

Before the pilot, replace the placeholder consent text and questionnaire items at the top
of `src/scoped_memory/static/js/study.js`.

## How it works
For each request the server:
1. Leaves out memories whose rules cover the request (Version 3 only).
2. Picks at most four relevant memories, as memory products do, and streams the answer.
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
  turns.py        requests in the session and the effect-line comparison
  services.py     the shared objects routes depend on, and event logging
  schemas.py      request bodies
  routes/         chat, memories and rules, settings, prompts, study
  static/         index.html, css/app.css, js/ (ES modules)
tests/            API and unit tests, run against the mock client
```

## Develop
```
uv run pytest           # tests
uv run ruff check .     # lint
uv run ruff format .    # format
```
