# Scoped Memory

Research on how AI assistants use what they remember about people, and on giving people
control over it.

| Folder | What it is |
|---|---|
| [`baserate/`](baserate/README.md) | **Base-rate study.** How often stored memories change an assistant's everyday answers, and how often that change is wrong for the person's situation today. Standard-library Python scripts; answers via OpenRouter. |
| [`prototype/`](prototype/README.md) | **Scoped Memory prototype.** A ChatGPT-style assistant for the user study that shows what each memory changed, lets people turn a memory off for one answer, and saves rules for when not to use a memory. FastAPI app; answers via Aleph on Vulcan. |

## Quick start
```
cd prototype
MOCK=1 uv run scoped-memory          # fake answers, no API key needed
```
Then open http://localhost:8000. See each folder's README for real runs.

## Development
Lint and format settings are shared in `ruff.toml`. CI (`.github/workflows/ci.yml`) runs the
prototype's lint and tests, and lints the base-rate scripts and does a mock run, on every push.

Never commit participant data: `prototype/data/` is ignored, as are the study's caches and results.
