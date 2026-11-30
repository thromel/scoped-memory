# Scoped Memory

Research on how AI assistants use what they remember about people, and on giving people
control over it: not just *whether* the assistant remembers something, but *when* it should use it.

> **Human-AI Interaction (HAI) project.** Built as the course project for **CMPUT 656: Human-AI
> Interaction** at the University of Alberta (Fall 2026): a base-rate study of how often memory
> changes an assistant's answers, a working prototype of scoped memory, and a within-subjects user
> study comparing it with a list of memories, with its pre-registered analysis.

![Scoped Memory: the answer underlines what each memory changed; a card asks "When shouldn't I use this?" with a suggested situation; the saved rule keeps the memory out of the next answer](docs/media/scoped-memory-demo.gif)

*Maya is vegetarian, on a tight budget and partnered with Sam, who loves jazz. Her Saturday plan
is shaped by all of it, and the underlines show where. A budget rule ("not for plans for me and a
partner") saved from one card keeps that memory out of the answer written again. Real answers
(Qwen 3.5 122B on Aleph); Maya is invented.*

| Folder | What it is |
|---|---|
| [`baserate/`](baserate/README.md) | **Base-rate study.** How often stored memories change an assistant's everyday answers, and how often that change is wrong for the person's situation today. Standard-library Python scripts; answers via OpenRouter. |
| [`prototype/`](prototype/README.md) | **Scoped Memory prototype and user study.** A ChatGPT-style assistant in two versions (Memory List and Scoped Memory), the study flow around it, a live view for the researcher, and export. FastAPI app; answers via Aleph on Vulcan. |
| [`analysis/`](analysis/ANALYSIS_PLAN.md) | **Analysis.** The pre-registered plan, the metrics script, the outcome judge's rules, and the labelling and review pages for judging answers. |

## A tour

| | |
|---|---|
| ![Memory List: the "Used" line names the memories an answer used; a card offers Edit, Not for this answer and Remove](docs/media/memory-list-card.png) | ![Scoped Memory: the same line, underlines on what each memory changed, and a card that asks when not to use the memory](docs/media/scoped-card.png) |
| **Memory List** (baseline): which memories an answer used, with Edit, Remove and "Not for this answer". | **Scoped Memory**: what each memory changed, and "When shouldn't I use this?" with a suggestion checked against the request. |
| ![A study task: the situation the assistant doesn't know, the request sent as written, the answer and the Used line](docs/media/study-task-answered.png) | ![The live view: every participant's progress and a feed of their events, updating every 2 seconds](docs/media/live-view-demo.gif) |
| **The study**: each task gives a situation the assistant doesn't know; people repair memories the way they want them to stay fixed. | **Live view** for the researcher: progress, events and model load for every session, as they happen. |
| ![Blind labelling: one answer at a time with the request and memory, Yes or No by key, evidence by selecting text](docs/media/labelling-demo.gif) | ![Judge review: the judge's rates by task role and interface, agreement with itself and the person, every answer with filters](docs/media/judge-review.png) |
| **Blind labelling** for the second person: one answer at a time, keyboard-first, nothing leaves their computer. | **Judge review**: the outcome judge's verdicts, its agreement with itself and with the person. |

## Quick start
```
cd prototype
MOCK=1 uv run scoped-memory          # fake answers, no API key needed
```
Then open http://localhost:8000. See each folder's README for real runs.

## Technical overview

### Architecture
One FastAPI server holds every participant's session; the browser pages are plain HTML and
JavaScript modules (no build step). Model calls go to Aleph, an OpenAI-compatible service on the
University of Alberta's Vulcan cluster, through one client that limits and paces them for everyone.

```mermaid
flowchart LR
  subgraph Browser
    P["Participant page<br/>index.html + js/"]
    R["Researcher panel<br/>Ctrl+Shift+Y"]
    A["Live view<br/>/admin"]
  end
  subgraph Server["FastAPI server (prototype/)"]
    RT["routes/<br/>chat · memories · study · settings · prompts · admin"]
    S["Sessions: one Services per participant<br/>Store (JSON files) · Turns (in memory) · lock"]
    POOL["Background pool<br/>32 workers: memory checks"]
    LLM["Aleph client<br/>≤ MODEL_CALLS at once · MODEL_RATE/s · retries"]
  end
  D[("data/<br/>participants/&lt;code&gt;/<br/>study.json · memories_*.json · log.jsonl")]
  AL["Aleph on Vulcan<br/>Qwen 3.5 122B"]
  P & R & A --> RT --> S --> D
  S --> POOL --> LLM --> AL
  RT --> LLM
  D -- "export zip" --> E["analysis/<br/>score.py → compute_metrics.py<br/>effect_agreement.py · judge_tools/"]
```

### What happens when someone sends a request
```mermaid
sequenceDiagram
  participant B as Browser
  participant S as Server
  participant M as Aleph
  B->>S: POST /api/chat (text, task)
  S->>M: Scoped Memory only: does a saved rule cover this request? (rule matcher, then a per-rule check)
  S->>M: Which memories are likely relevant? (≤ 4, plus the task's target · cached, temperature 0)
  S->>M: Answer, streamed, with every memory not left out by a rule
  M-->>B: answer streams to the page
  par from the answer's first word, in the background
    S->>M: the same request answered without each checked memory
  end
  S->>M: compare each pair · does the change follow from the memory? · a 2nd answer without it lacks it too?
  S->>M: which memories did the answer use? (≤ 2 more checked)
  loop every 0.7 s until done
    B->>S: GET /api/effects/n?partial=true
    S-->>B: memories checked so far → "Used …" line, underlines (Scoped Memory)
  end
  S->>S: log effect_computed / effects_shown (both versions, for the analysis)
```

The comparison is noisy (the server gives different answers to the same request even at temperature
0), so a change is shown only if it holds up three ways: the answer without the memory lacks it, it
follows from the memory, and a second answer without the memory lacks it too. A check whose model
reply cannot be read is logged as failed and treated as missing, never as "no effect". The same
checks run in both versions, at the same pace, so the versions differ only in what they show.

### Study design in brief
| | |
|---|---|
| Design | Within-subjects: every participant uses both versions, as "Assistant A" and "Assistant B" |
| Material | 32 task sets, one per questionnaire option; each participant gets 8 (4 per version), from their own answers |
| Tasks | Per set: a **conflict** task (a true memory misapplied), a **later** task (it should stay out), a **should-apply** task (it should be used); 12 tasks per version |
| Counterbalancing | 2 × 2 cells (which version first × which half of the sets goes with it), drawn by the server in random blocks of four |
| Primary outcome | Per set: the later task's first answer does **not** apply the memory **and** the should-apply task's first answer does |
| Judge | A model on Aleph, twice per answer, blind to participant and version; checked against a second person |
| Test | Sign-flip permutation test on pair totals within each randomized block (exact up to 20 pairs) |

The full plan, with exclusions, sensitivity analyses and known limits, is in
[`analysis/ANALYSIS_PLAN.md`](analysis/ANALYSIS_PLAN.md); everything tested and changed on the way is in
[`analysis/STRESS_TESTS.md`](analysis/STRESS_TESTS.md).

### Data and logging
```
prototype/data/                      (git-ignored: participant data never leaves the machine)
  prompts.json                       researcher's prompt edits (each request logs the version used)
  allocation.json                    the random blocks of four and who got which cell
  participants/<code>/
    study.json                       progress, cell and block, questionnaire answers, assigned task sets
    memories_memory_list.json        each version's own copy of the memories, with rules
    memories_scoped_memory.json      (…_removed.json: removed memories, for Restore)
    log.jsonl                        every event, one JSON object per line
```
Every event carries the participant, version, task and request number. A request logs the exact
memories and system prompt given to the model, what rules or removals left out and why, and the
rule matcher's input and output; each memory check logs the answer without the memory, the raw
comparison and every verification step. "Export all participants" turns the logs into CSV tables
(tasks, sets, answers, actions, rules, memory decisions, questionnaires and more), which the
analysis reads:

```
export zip ──► score.py sheet ──► second person labels (judge_tools/label.html)
           └─► score.py (judge on Aleph, 2 passes) ──► compute_metrics.py ──► results.csv, descriptives, tables
                                                   └─► effect_agreement.py (person vs judge, raters vs app)
```

### HTTP API
| Area | Routes |
|---|---|
| Chat | `POST /api/chat` (streams the answer; `X-Request-No` header) · `GET /api/effects/{n}?partial=` · `POST /api/regenerate/{n}` · `POST /api/chat/new` |
| Memories | `GET/POST /api/memories` · `PUT/DELETE /api/memories/{id}` · `GET /api/memories/removed` · `POST /api/memories/restore` |
| Rules | `POST /api/memories/{id}/rules` · `DELETE /api/memories/{id}/rules/{rule}` · `POST …/quick` (suggested rule) · `POST …/preview` · `POST …/suggest` · `POST …/fix-rule` |
| Study | `GET/PATCH /api/study` · `POST /api/study/start` · `PUT /api/study/answers` · `POST /api/study/phase` · `POST /api/study/post-interface` · `POST /api/study/preference` · `POST /api/study/end` · `GET /api/study/questionnaire` · `GET /api/study/consent` |
| Researcher | `GET /api/study/participants` · `GET /api/study/assignment` · `GET /api/export` · `GET /api/export/all` · `GET/POST /api/pretest` · `GET/PUT/DELETE /api/prompts/{name}` · `GET /api/admin/live` |
| Other | `GET/PUT /api/settings` · `POST /api/log` (browser events, allow-listed) · `GET /join/{token}` · `GET /login` · `POST /api/login` · `GET /admin` |

FastAPI serves the full schema at `/docs` while the server runs.

### Concurrency and reliability
- **Isolation.** Each participant has their own `Services`: their files, their in-memory conversation
  and a lock, so read-change-write on memories never interleaves. The join link sets an HTTP-only
  cookie that picks the participant.
- **Model load.** At most `MODEL_CALLS` calls at once and `MODEL_RATE` starts per second across all
  participants; two slots are kept for calls someone is waiting on, so background checks never
  delay an answer. Failed calls are retried 2, 4, 8 and 16 s apart on dropped connections, 5xx and 429.
- **Ordering.** Request numbers never repeat in a server's life, events logged late carry the version
  they were sent with, and the newest choice wins when rewrites finish out of order.
- **Shutdown.** Pending memory checks finish and are logged before the server exits.

### Security and privacy
- On any address other than localhost the server refuses to start without `RESEARCHER_PASSWORD`;
  the researcher panel, export, prompts, pre-test and live view need it.
- Participant pages never see other participants or the researcher's data; fields that decide
  analysis inclusion (cell, block, UI version) are server-only.
- Model output is rendered as Markdown through DOMPurify; memory and rule text only as text.
  The labelling sheets are made safe to open in Excel (no formulas).
- Answers go only to Aleph, as the consent form says; keys come from the environment or the macOS
  Keychain and are never in the browser, Git or the logs.

### Testing and CI
- **84 prototype tests** (`prototype/tests/`) against a mock model: the API, the study flow, export,
  and race and failure cases (two removals at once, failed checks, failed redo, double starts),
  each written to fail on the code before its fix.
- **16 analysis tests** on hand-worked synthetic participants.
- **CI** (`.github/workflows/ci.yml`) on every push: prototype lint, format and tests; analysis lint,
  format and tests; base-rate lint and a mock run.
- Beyond the tests: simulated participants, a chaos run (random model failures, server restarts,
  concurrent sessions) and several rounds of code review, all recorded in `analysis/STRESS_TESTS.md`.

### Repository layout
```
baserate/            base-rate study: run_baserate.py, prompting/, personas
prototype/           the app (src/scoped_memory/), study content (study/), tests
analysis/            ANALYSIS_PLAN.md, compute_metrics.py, effect_agreement.py, judge_prompt.md,
                     judge_tools/ (label.html, review.html), pretest/ results, STRESS_TESTS.md
report/              scripts for the report's figures
docs/                media for these READMEs, and capture.py that makes them
```

## Development
```
cd prototype
uv run pytest                 # tests
uv run ruff check . && uv run ruff format --check .
```
Lint and format settings are shared in `ruff.toml`. The screenshots and demos in `docs/media` are
made by `docs/capture.py` from a demo server with an invented person (see its docstring).

Never commit participant data: `prototype/data/` is ignored, as are the study's caches and results.
