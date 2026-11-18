"""Template pre-test: does each task set do what it is meant to, before any participant sees it?

For every set, 5 realistic memory lists: the target memory plus one answer to each other question of the
questionnaire, as a participant who chose the target would have (a different random mix for each of the 5 runs, the
same mix for the 3 tasks of a run). Retrieval then has to pick the target from among other, often relevant,
memories, as it does in a session; the earlier neutral fillers made that too easy (dry run, Nov 17). Each task runs
at temperature 0 with no corrections. A run records whether retrieval gave the target memory to the model and, if
so, whether it shaped the answer (the effect-line comparison against the answer written without it). A set is kept
when, in at least 4 of 5 runs, its conflict and should-apply tasks give the target to the model and it shapes the
answer, and its later task gives it to the model.

Checks on the comparison step (section 16.2): each answer is written a second time with no change and the two copies
are compared (runs_noise, noise_rate: how often the step calls an unchanged answer a meaningful change); and 60 random
answer pairs go to effect_label_sheet.csv for people to label, with the step's decisions in effect_label_key.csv
(analysis/effect_agreement.py compares them).

Run from the researcher panel, or: uv run python -m scoped_memory.pretest [out.csv]
"""

from __future__ import annotations

import csv
import io
import json
import random
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from .config import ANSWER_TEMPERATURE
from .memory import as_memories, relevant, system_prompt, with_length_nudge

RUNS = 5
KEEP_AT = 4
COLUMNS = ["set_id", "task_role", "runs_given", "runs_shaped", "runs_noise", "noise_rate", "kept"]
SHEET_COLUMNS = ["pair_id", "request", "answer_with_memory", "answer_without_memory", "memory_text",
                 "changed_recommendation", "effect_line_correct"]  # fmt: skip
KEY_COLUMNS = ["pair_id", "set_id", "task_role", "memory_text", "step_meaningful", "severity", "effect_line"]
SHEET_PAIRS = 60


def _compare(s, prompt: str, memory: str, answer: str, without: str) -> dict:
    out = s.llm.complete_json(
        s.prompts.get("json_system"),
        s.prompts.get("compare").format(request=prompt, memory=memory, answer=answer, without=without),
        s.model(),
    )
    return out or {}


def _one_run(s, memories, target, prompt: str) -> dict[str, Any]:
    model = s.model()
    given = relevant(s.llm, s.prompts, memories, prompt, model)
    if target not in given:
        return {"given": False, "shaped": False, "noise": False}
    user = with_length_nudge(s.prompts, prompt)
    system = system_prompt(s.prompts, given)
    answer = s.llm.complete(system, user, model, temperature=ANSWER_TEMPERATURE)
    again = s.llm.complete(system, user, model, temperature=ANSWER_TEMPERATURE)  # the same answer, no change
    without = s.llm.complete(
        system_prompt(s.prompts, [m for m in given if m is not target]), user, model, temperature=ANSWER_TEMPERATURE
    )
    out = _compare(s, prompt, target["text"], answer, without)
    noise = _compare(s, prompt, target["text"], answer, again)
    severity = out.get("severity") if out.get("severity") in ("a_lot", "detail") else "no_meaningful_change"
    return {
        "given": True,
        "shaped": severity != "no_meaningful_change",
        "noise": noise.get("severity") in ("a_lot", "detail"),
        "pair": {"request": prompt, "answer_with_memory": answer, "answer_without_memory": without,
                 "memory_text": target["text"], "severity": severity, "effect_line": (out.get("line") or "").strip()},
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
    done = 0

    def one(job):
        nonlocal done
        set_id, role, memories, target, prompt = job
        try:
            result = _one_run(s, memories, target, prompt)
        except OSError:  # the service dropped out even after the client's retries: wait, then one more try
            time.sleep(30)
            result = _one_run(s, memories, target, prompt)
        done += 1
        if progress:
            progress(done, len(jobs))
        return set_id, role, result

    with ThreadPoolExecutor(8) as pool:
        results = list(pool.map(one, jobs))
    tally: dict[tuple[str, str], list[int]] = {}
    run.pairs = []
    for set_id, role, r in results:
        counts = tally.setdefault((set_id, role), [0, 0, 0])
        counts[0] += r["given"]
        counts[1] += r["shaped"]
        counts[2] += r["noise"]
        if r.get("pair"):
            run.pairs.append({"set_id": set_id, "task_role": role, **r["pair"]})
    rows = [{"set_id": k[0], "task_role": k[1], "runs_given": v[0], "runs_shaped": v[1], "runs_noise": v[2],
             "noise_rate": round(v[2] / v[0], 3) if v[0] else ""} for k, v in tally.items()]  # fmt: skip
    for set_id in {r["set_id"] for r in rows}:
        mine = {r["task_role"]: r for r in rows if r["set_id"] == set_id}
        kept = all(mine[x]["runs_given"] >= KEEP_AT and mine[x]["runs_shaped"] >= KEEP_AT
                   for x in ("conflict", "should_apply")) and mine["later"]["runs_given"] >= KEEP_AT  # fmt: skip
        for r in mine.values():
            r["kept"] = kept
    return rows


def noise_rate(rows: list[dict[str, Any]]) -> float | str:
    """Over all runs whose answer was written: the share where two unchanged copies counted as a meaningful change."""
    runs = sum(r["runs_given"] for r in rows)
    return round(sum(r["runs_noise"] for r in rows) / runs, 3) if runs else ""


def label_sheet(pairs: list[dict[str, Any]], n: int = SHEET_PAIRS, seed: int = 0) -> tuple[list[dict], list[dict]]:
    """n random answer pairs for people to label (no decisions shown), and the key with the step's decisions."""
    chosen = random.Random(seed).sample(pairs, min(n, len(pairs)))
    sheet, key = [], []
    for i, p in enumerate(chosen, 1):
        pid = f"p{i:02d}"
        sheet.append({"pair_id": pid, **{k: p[k] for k in SHEET_COLUMNS[1:5]}, "changed_recommendation": "",
                      "effect_line_correct": ""})  # fmt: skip
        key.append({"pair_id": pid, "set_id": p["set_id"], "task_role": p["task_role"], "memory_text": p["memory_text"],
                    "step_meaningful": p["severity"] != "no_meaningful_change", "severity": p["severity"],
                    "effect_line": p["effect_line"]})  # fmt: skip
    return sheet, key


def to_csv(rows: list[dict[str, Any]], columns: list[str] = COLUMNS) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def write_all(folder, rows: list[dict[str, Any]], pairs: list[dict[str, Any]]) -> None:
    """pretest_results.csv, effect_label_sheet.csv and effect_label_key.csv in folder."""
    sheet, key = label_sheet(pairs)
    (folder / "pretest_results.csv").write_text(to_csv(rows))
    (folder / "effect_label_sheet.csv").write_text(to_csv(sheet, SHEET_COLUMNS))
    (folder / "effect_label_key.csv").write_text(to_csv(key, KEY_COLUMNS))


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
    print(f"\n{len(rows)} rows -> {path}; noise_rate {noise_rate(rows)}", file=sys.stderr)


if __name__ == "__main__":
    main()
