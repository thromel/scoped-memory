# Scoped Memory

Research on how AI assistants use what they remember about people, and on giving people
control over it: not just *whether* the assistant remembers something, but *when* it should use it.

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

## Development
Lint and format settings are shared in `ruff.toml`. CI (`.github/workflows/ci.yml`) runs the
prototype's lint and tests, lints and tests the analysis, and lints the base-rate scripts and
does a mock run, on every push. The screenshots and demos in `docs/media` are made by
`docs/capture.py` from a demo server with an invented person (see its docstring).

Never commit participant data: `prototype/data/` is ignored, as are the study's caches and results.
