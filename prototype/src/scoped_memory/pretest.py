"""Template pre-test: does each task set do what it is meant to, before any participant sees it?

For every set, the target memory and 5 neutral filler memories; each task runs 5 times at temperature 0 with no
corrections. A run records whether retrieval gave the target memory to the model and, if so, whether it shaped the
answer (the effect-line comparison against the answer written without it). A set is kept when, in at least 4 of 5
runs, its conflict and should-apply tasks give the target to the model and it shapes the answer, and its later task
gives it to the model.

Run from the researcher panel, or: uv run python -m scoped_memory.pretest [out.csv]
"""

from __future__ import annotations

import csv
import io
import json
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from .config import ANSWER_TEMPERATURE
from .memory import as_memories, relevant, system_prompt, with_length_nudge

RUNS = 5
KEEP_AT = 4
COLUMNS = ["set_id", "task_role", "runs_given", "runs_shaped", "kept"]


def _one_run(s, memories, target, prompt: str) -> tuple[bool, bool]:
    model = s.model()
    given = relevant(s.llm, s.prompts, memories, prompt, model)
    if target not in given:
        return False, False
    user = with_length_nudge(s.prompts, prompt)
    answer = s.llm.complete(system_prompt(s.prompts, given), user, model, temperature=ANSWER_TEMPERATURE)
    without = s.llm.complete(
        system_prompt(s.prompts, [m for m in given if m is not target]), user, model, temperature=ANSWER_TEMPERATURE
    )
    out = s.llm.complete_json(
        s.prompts.get("json_system"),
        s.prompts.get("compare").format(request=prompt, memory=target["text"], answer=answer, without=without),
        model,
    )
    return True, (out or {}).get("severity") in ("a_lot", "detail")


def run(s, task_sets: dict[str, Any], questionnaire: dict[str, Any],
        progress: Callable[[int, int], None] | None = None) -> list[dict[str, Any]]:  # fmt: skip
    """One row per (set, task role)."""
    memory_text = {o["option_id"]: o["memory_text"] for q in questionnaire["questions"] for o in q["options"]}
    fillers = task_sets.get("filler_memories", [])
    jobs = []
    for st in task_sets["sets"]:
        memories = as_memories([memory_text[st["target_option_id"]], *fillers])
        for task in st["tasks"]:
            jobs += [(st["set_id"], task["task_role"], memories, task["prompt"]) for _ in range(RUNS)]
    done = 0

    def one(job):
        nonlocal done
        set_id, role, memories, prompt = job
        result = _one_run(s, memories, memories[0], prompt)
        done += 1
        if progress:
            progress(done, len(jobs))
        return set_id, role, result

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(one, jobs))
    tally: dict[tuple[str, str], list[int]] = {}
    for set_id, role, (given, shaped) in results:
        counts = tally.setdefault((set_id, role), [0, 0])
        counts[0] += given
        counts[1] += shaped
    rows = [{"set_id": k[0], "task_role": k[1], "runs_given": v[0], "runs_shaped": v[1]} for k, v in tally.items()]
    for set_id in {r["set_id"] for r in rows}:
        mine = {r["task_role"]: r for r in rows if r["set_id"] == set_id}
        kept = all(mine[x]["runs_given"] >= KEEP_AT and mine[x]["runs_shaped"] >= KEEP_AT
                   for x in ("conflict", "should_apply")) and mine["later"]["runs_given"] >= KEEP_AT  # fmt: skip
        for r in mine.values():
            r["kept"] = kept
    return rows


def to_csv(rows: list[dict[str, Any]]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=COLUMNS)
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def main() -> None:
    """Command line: the pre-test with the app's configuration (TYK_KEY, MODEL, ...), written to a CSV file."""
    from .app import create_app

    app = create_app()
    s = app.state.services
    study_dir = s.config.study_dir
    rows = run(s, json.loads((study_dir / "task_sets.json").read_text()),
               json.loads((study_dir / "questionnaire.json").read_text()),
               progress=lambda d, n: print(f"\r{d}/{n}", end="", file=sys.stderr))  # fmt: skip
    path = sys.argv[1] if len(sys.argv) > 1 else "pretest_results.csv"
    with open(path, "w") as f:
        f.write(to_csv(rows))
    print(f"\n{len(rows)} rows -> {path}", file=sys.stderr)


if __name__ == "__main__":
    main()
