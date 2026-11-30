"""Template pre-test: does each task set do what it is meant to, before any participant sees it?

For every set, 10 realistic memory lists: the target memory plus one answer to each other question of the
questionnaire, as a participant who chose the target would have (a different random mix for each of the 10 runs, the
same mix for the 3 tasks of a run). All of them go into the prompt, as in a session, so the target has to shape the
answer among other, often relevant, memories. Each task runs at temperature 0 with no corrections. A run records
whether the outcome judge says the answer applied the target (the study outcome, section 16.1). A set is kept when,
for each of its three tasks, the answer applied the target in at least 8 of 10 runs and the answer written without
the target was judged to apply it in at most 2. The later task counts too: if the model leaves the target out of
its answer unprompted, the later task succeeds whatever the participant did; and if the answer without the target
still looks like it applied it, no fix can succeed.

Why a judge of one answer, not a comparison with the answer written without the memory: since Nov 17 the shared model
server gives a different answer to the same request even at temperature 0, so two answers differ whether or not the
memory mattered. Checks on the judge (section 16.2): each answer is judged twice (runs_flip, flip_rate: how often the
two verdicts differ); the answer written without the target is judged too (runs_false_applied: how often the judge
says an answer that never saw the memory applied it); and 60 random answers, half written with the target and half
without, go to applied_label_sheet.csv for people to label, with the judge's verdicts in applied_label_key.csv
(analysis/effect_agreement.py compares them).

Run from the researcher panel, or: uv run python -m scoped_memory.pretest [out.csv]
"""

from __future__ import annotations

import csv
import io
import itertools
import json
import random
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from .config import ANSWER_TEMPERATURE
from .export import to_csv as people_csv
from .llm import mark_background
from .memory import applied, as_memories, system_prompt, with_length_nudge

RUNS = 10
KEEP_AT = 8  # runs (of 10) whose answer must apply the target
MAX_FALSE = 2  # runs whose answer without the target may still be judged to apply it
COLUMNS = ["set_id", "task_role", "runs_given", "runs_shaped", "runs_flip", "flip_rate", "runs_false_applied", "kept"]
SHEET_COLUMNS = ["pair_id", "request", "memory_text", "answer", "applies_memory"]
KEY_COLUMNS = ["pair_id", "set_id", "task_role", "memory_text", "written_with_memory", "judge_applied"]
SHEET_PAIRS = 60


def _one_run(s, memories, target, prompt: str) -> dict[str, Any]:
    model = s.model()
    user = with_length_nudge(s.prompts, prompt)
    answer = s.llm.complete(system_prompt(s.prompts, memories), user, model, temperature=ANSWER_TEMPERATURE)
    without = s.llm.complete(
        system_prompt(s.prompts, [m for m in memories if m is not target]), user, model, temperature=ANSWER_TEMPERATURE
    )
    judge = s.config.judge_model
    verdicts = [applied(s.llm, s.prompts, target["text"], prompt, a, judge) for a in (answer, answer, without)]
    return {
        "given": True,
        "shaped": verdicts[0] is True,
        "flip": verdicts[0] != verdicts[1],
        "false_applied": verdicts[2] is True,
        "pair": {"request": prompt, "memory_text": target["text"], "with": answer, "without": without,
                 "with_applied": verdicts[0], "without_applied": verdicts[2]},
    }  # fmt: skip


def profile(questionnaire: dict[str, Any], target_option: str, rng: random.Random) -> tuple[list, dict]:
    """A participant's memories, in question order: the target option for its question, a random option for each
    other question. Returns (memories, the target memory)."""
    texts, target_index = [], 0
    for q in questionnaire["questions"]:
        ids = [o["option_id"] for o in q["options"]]
        option = target_option if target_option in ids else rng.choice(ids)
        if option == target_option:
            target_index = len(texts)
        texts.append(next(o["memory_text"] for o in q["options"] if o["option_id"] == option))
    memories = as_memories(texts)
    return memories, memories[target_index]


def run(s, task_sets: dict[str, Any], questionnaire: dict[str, Any],
        progress: Callable[[int, int], None] | None = None) -> list[dict[str, Any]]:  # fmt: skip
    """One row per (set, task role). The answer pairs of every run are kept in run.pairs, for label_sheet()."""
    jobs = []
    for st in task_sets["sets"]:
        for k in range(RUNS):
            memories, target = profile(questionnaire, st["target_option_id"], random.Random(f"{st['set_id']}:{k}"))
            jobs += [(st["set_id"], task["task_role"], memories, target, task["prompt"]) for task in st["tasks"]]
    finished = itertools.count(1)  # next() is atomic across the pool's threads; "+= 1" is not

    def one(job):
        set_id, role, memories, target, prompt = job
        try:
            result = _one_run(s, memories, target, prompt)
        except OSError:  # the service dropped out even after the client's retries: wait, then one more try
            time.sleep(30)
            result = _one_run(s, memories, target, prompt)
        done = next(finished)
        if progress:
            progress(done, len(jobs))
        return set_id, role, result

    with ThreadPoolExecutor(8, initializer=mark_background) as pool:  # keeps the two slots reserved for answers
        results = list(pool.map(one, jobs))
    tally: dict[tuple[str, str], list[int]] = {}
    run.pairs = []
    for set_id, role, r in results:
        counts = tally.setdefault((set_id, role), [0, 0, 0, 0])
        counts[0] += r["given"]
        counts[1] += r["shaped"]
        counts[2] += r["flip"]
        counts[3] += r["false_applied"]
        if r.get("pair"):
            run.pairs.append({"set_id": set_id, "task_role": role, **r["pair"]})
    rows = [{"set_id": k[0], "task_role": k[1], "runs_given": v[0], "runs_shaped": v[1], "runs_flip": v[2],
             "flip_rate": round(v[2] / v[0], 3) if v[0] else "", "runs_false_applied": v[3]}
            for k, v in tally.items()]  # fmt: skip
    for set_id in {r["set_id"] for r in rows}:
        mine = {r["task_role"]: r for r in rows if r["set_id"] == set_id}
        kept = all(r["runs_shaped"] >= KEEP_AT and r["runs_false_applied"] <= MAX_FALSE for r in mine.values())
        for r in mine.values():
            r["kept"] = kept
    return rows


def noise_rate(rows: list[dict[str, Any]]) -> float | str:
    """Over all judged answers: the share where judging the same answer twice gave different verdicts."""
    runs = sum(r["runs_given"] for r in rows)
    return round(sum(r["runs_flip"] for r in rows) / runs, 3) if runs else ""


def false_applied_rate(rows: list[dict[str, Any]]) -> float | str:
    """Over all answers written without the target: the share the judge says applied it."""
    runs = sum(r["runs_given"] for r in rows)
    return round(sum(r["runs_false_applied"] for r in rows) / runs, 3) if runs else ""


def label_sheet(pairs: list[dict[str, Any]], n: int = SHEET_PAIRS, seed: int = 0) -> tuple[list[dict], list[dict]]:
    """n random answers for people to label (no verdicts shown), alternately written with and without the target,
    and the key with the judge's verdicts."""
    chosen = random.Random(seed).sample(pairs, min(n, len(pairs)))
    sheet, key = [], []
    for i, p in enumerate(chosen, 1):
        pid, side = f"p{i:02d}", "with" if i % 2 else "without"
        sheet.append({"pair_id": pid, "request": p["request"], "memory_text": p["memory_text"], "answer": p[side],
                      "applies_memory": ""})  # fmt: skip
        key.append({"pair_id": pid, "set_id": p["set_id"], "task_role": p["task_role"], "memory_text": p["memory_text"],
                    "written_with_memory": side == "with", "judge_applied": p[f"{side}_applied"]})  # fmt: skip
    return sheet, key


def to_csv(rows: list[dict[str, Any]], columns: list[str] = COLUMNS) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def write_all(folder, rows: list[dict[str, Any]], pairs: list[dict[str, Any]]) -> None:
    """pretest_results.csv, applied_label_sheet.csv and applied_label_key.csv in folder."""
    sheet, key = label_sheet(pairs)
    (folder / "pretest_results.csv").write_text(to_csv(rows))
    (folder / "applied_label_sheet.csv").write_text(people_csv(sheet, SHEET_COLUMNS, for_people=True))
    (folder / "applied_label_key.csv").write_text(to_csv(key, KEY_COLUMNS))


def main() -> None:
    """Command line: the pre-test with the app's configuration (TYK_KEY, MODEL, ...), written to a CSV file."""
    from .app import create_app

    app = create_app()
    s = app.state.services
    study_dir = s.config.study_dir
    rows = run(s, json.loads((study_dir / "task_sets.json").read_text()),
               json.loads((study_dir / "questionnaire.json").read_text()),
               progress=lambda d, n: print(f"\r{d}/{n}", end="", file=sys.stderr))  # fmt: skip
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "pretest_results.csv")
    write_all(path.parent, rows, run.pairs)
    if path.name != "pretest_results.csv":
        (path.parent / "pretest_results.csv").rename(path)
    print(
        f"\n{len(rows)} rows -> {path}; flip_rate {noise_rate(rows)}, false_applied_rate {false_applied_rate(rows)}",
        file=sys.stderr,
    )


if __name__ == "__main__":
    main()
