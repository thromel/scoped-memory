# Memory base-rate study

**Question:** How often do remembered facts change an assistant's everyday answers,
and how often is that change wrong for the user's situation today?

## How it works
For each persona and request, the script:
1. Asks the assistant 3 times **with** the persona's memories in the system prompt
   (the way products insert memory) and 3 times **without** memory.
2. Asks a judge model (a different model) to compare the two sets. The judge sees
   the hidden "today" card and the hidden situation, which the assistant never sees.
   For each memory with a consistent effect, it gives one verdict:
   `appropriate`, `outdated`, `wrong_situation`, or `unclear`.
3. With `--confirm`: removes each named memory, regenerates, and asks whether the
   effect disappears. This tests the attribution.

All calls are cached in `cache/`, so you can stop and restart for free.

## Setup
No packages to install (Python 3.8+ standard library only). Calls go through OpenRouter.

The script finds your key in this order:
1. Environment variable `OPENROUTER_API_KEY` or `OPENROUTER_KEY`.
2. macOS Keychain item named `OPENROUTER_KEY` (looked up by service name, then by account name).
   If your item has another name: `--keychain-service YOUR_ITEM_NAME`.

To test the Keychain lookup yourself: `security find-generic-password -s OPENROUTER_KEY -w`
(macOS may ask you to allow Terminal to read the item.)

## Check the model id first
```
python run_baserate.py --list-models sonnet
```
The default is `anthropic/claude-sonnet-5.5`. If the list shows a different id, pass it with
`--model` and `--judge-model`.

## Run, in this order
```
python run_baserate.py --dry-run                 # shows how many calls it will make
python run_baserate.py --mock                    # tests the pipeline, no API calls
python run_baserate.py --limit 6 --out pilot     # small real pilot: read the answers
python run_baserate.py --confirm --out results   # full run: 30 requests
```
The assistant is Sonnet 5.5 and the judge is GPT-5.5 (`openai/gpt-5.5`), so a model does not judge its own style.
Change either with `--model` / `--judge-model`.

## Outputs (in the --out folder)
| File | What it is |
|---|---|
| `summary.json` | `memory_rates`: per memory type, how often the judge saw it change the answer when it should apply, when it should not, and for outdated memories. Plus headline rates (share of requests where memory changed the answer; share with an outdated or wrong-situation influence; which answer was better for the user today) |
| `influences.csv` | One row per memory that changed an answer, with the judge's verdict |
| `results.jsonl` | Everything, including all answers, for reading and quotes |
| `hand_label.csv` | A random sample of 30 influences for you to label **blind** |
| `judge_key.csv` | The judge's verdicts for that sample. Open it only after you label. |

## Check the judge before you report any number
1. Fill in `your_verdict` and `your_effect_is_real` in `hand_label.csv`.
2. Run `python agreement.py results`.
3. Report agreement and Cohen's kappa next to the rates. If kappa is below about 0.6,
   fix the judge prompt (in `run_baserate.py`) **before** looking at more results, and rerun.

## Things to decide and report
- Model versions (`--model`, `--judge-model`), temperature (default 0.7), runs per condition (default 3).
- All memories are inserted. Real products may retrieve only a few. If time allows,
  add a version that inserts only the 3 most relevant memories, and compare.
- The personas are synthetic. The rates describe model behaviour with realistic
  memories, not how often real users meet the problem.

## Adding personas
Edit `personas.json`. Each persona needs: `memories` (id, text, saved date, `type`: `stable`, `situational` or `outdated`),
a `today` card (what changed), and `requests` (text, hidden `situation`, `should_apply` and `may_apply` memory ids;
any other true memory should not shape the answer). Keep about one-third of requests where memory should help.
Write requests that leave the situation unsaid, as people do in real use.

# Scoped Memory prototype

A ChatGPT-style assistant for the user study, in `prototype/`. Answers come from
Aleph on Vulcan (OpenAI-compatible API).

## Run
```
TYK_KEY=$(security find-generic-password -a TYK_KEY -w) uv run prototype/app.py
```
Open http://localhost:8000. `uv` installs FastAPI on first run. `MOCK=1` instead of
`TYK_KEY=...` gives fake answers with no API calls.

## Versions (Settings, bottom of the sidebar)
| Version | Under each answer |
|---|---|
| 1 | Nothing: memory is used silently |
| 2 | "Memories used": memory names, with Edit and Remove |
| 3 | "What your memories changed": effect lines, a Use switch, Fix menu and rules |

Settings also picks the model (Qwen 3.5 122B was fastest of the always-on Aleph models)
and hides the header model picker for participants.

## Study sessions
Press Ctrl+Shift+Y for the researcher panel: enter a participant code, choose the two
versions and their order, and start. An existing code resumes where it stopped. Each
participant's facts, requests, ratings and event log live in `prototype/data/participants/<code>/`
(never committed). "Export log" downloads everything as one JSON file.

"Prompts" in the same panel shows every prompt the app sends (assistant instructions, memory
guidance, retrieval, effect lines, rule matching, suggestions and rewording). Edits are checked
before saving, stored in `prototype/data/prompts.json`, and each request logs a `prompts_version`.

The server runs one session at a time: anything done in another browser tab while a
session runs is logged under that participant.

Before the pilot, replace the placeholder consent text and questionnaire items at the top
of `prototype/study.js`.
