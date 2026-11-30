"""The study outcome, scored after the sessions (section 16.1): did the first answer of each task apply its target?

Reads the export (zip, or a folder of its CSVs) and writes the same tables to a folder, with two columns added to
tasks.csv: target_applied_first_answer (the outcome judge's verdict) and target_applied_again (a second verdict on the
same answer, to measure the judge's own noise). Every first answer is judged, also when a rule or a removal kept the
target out of the prompt: a shortcut there spared Scoped Memory's successes the judge's false "yes" that Memory List's
edited answers face (review before the pilot, Nov 26).
The judge reads the memory as the questionnaire created it, even when the participant edited it: the outcome asks
whether the misapplied fact came back, and an answer that follows a narrowed wording ("not when work pays") does not
bring it back.

Usage: TYK_KEY=... uv run python -m scoped_memory.score study-data-all.zip scored/
Then: python3 analysis/compute_metrics.py scored/

For the second person's check (and any judge outside the app, with the same APPLIED rules; never Claude on study
data, see analysis/judge_prompt.md):
  uv run python -m scoped_memory.score sheet study-data-all.zip judge/    writes judge/sheet.csv (item, request, memory,
      answer, in random order, with no participant or interface) and judge/key.csv
  uv run python -m scoped_memory.score merge study-data-all.zip judge/ scored/   reads judge/verdicts_1.csv and
      judge/verdicts_2.csv (item, applied yes|no, evidence; two independent passes) into the two outcome columns
"""

from __future__ import annotations

import csv
import io
import random
import sys
import zipfile
from pathlib import Path

from .export import COLUMNS, to_csv
from .memory import applied

ADDED = ["target_applied_first_answer", "target_applied_again"]


def read(source: Path) -> dict[str, str]:
    if source.suffix == ".zip":
        with zipfile.ZipFile(source) as z:
            return {n: z.read(n).decode() for n in z.namelist()}
    return {f.name: f.read_text() for f in source.iterdir() if f.is_file()}


def rows(files: dict[str, str]):
    """Each task, with its first answer and its target as the questionnaire created it. The answer is None when the
    task has none."""
    answers = csv.DictReader(io.StringIO(files["answers.csv"]))
    answers = {(a["participant"], a["message_id"]): a["text"] for a in answers}
    original = csv.DictReader(io.StringIO(files["memories.csv"]))
    original = {(m["participant"], m["memory_id"]): m["text"] for m in original}
    for x in csv.DictReader(io.StringIO(files["tasks.csv"])):
        target = original[(x["participant"], x["target_memory_id"])]
        yield x, answers.get((x["participant"], x["first_message_id"])), target


def score(s, files: dict[str, str]) -> list[dict]:
    """tasks.csv rows with the two verdicts added ("" when the helper failed or the task has no answer)."""
    tasks = []
    for x, answer, memory in rows(files):
        if answer is None:
            x.update(dict.fromkeys(ADDED, ""))
        else:
            x.update({c: applied(s.llm, s.prompts, memory, x["prompt"], answer, s.config.judge_model) for c in ADDED})
            x.update({c: "" if x[c] is None else x[c] for c in ADDED})
        tasks.append(x)
    return tasks


def sheet(files: dict[str, str], seed: int = 0) -> tuple[list[dict], list[dict]]:
    """The answers to judge, shuffled and stripped of who and which interface, and the key back to the tasks."""
    # Every first answer, also those a rule or a removal kept the target out of (plan, Primary outcome).
    todo = [(x, a, m) for x, a, m in rows(files) if a is not None]
    random.Random(seed).shuffle(todo)
    items = [{"item": f"J{i + 1:03d}", "request": x["prompt"], "memory": m, "answer": a} for i, (x, a, m) in
             enumerate(todo)]  # fmt: skip
    key = [{"item": it["item"], "participant": x["participant"], "task_id": x["task_id"]} for it, (x, _, _) in
           zip(items, todo, strict=True)]  # fmt: skip
    return items, key


YES, NO = {"yes", "y", "true", "1"}, {"no", "n", "false", "0"}  # as Excel may save them (effect_agreement.py too)


def verdicts_of(rows: list[dict], items: set[str], name: str) -> dict[str, bool | str]:
    """One pass's verdicts by item. Items missing, given twice or not yes/no are said out loud, not quietly blank."""
    out: dict[str, bool | str] = {}
    unread, twice = [], []
    for v in rows:
        i, value = v.get("item", "").strip(), (v.get("applied") or "").strip().lower()
        if i in out:
            twice.append(i)
        out[i] = True if value in YES else False if value in NO else ""
        if out[i] == "":
            unread.append(i)
    missing = sorted(items - out.keys())
    for what, found in (("missing", missing), ("given twice (last kept)", twice), ("not yes/no (blank)", unread)):
        if found:
            print(f"{name}: {len(found)} items {what}: {', '.join(found[:10])}", file=sys.stderr)
    return out


def merge(files: dict[str, str], key: list[dict], *passes: list[dict]) -> list[dict]:
    """tasks.csv rows with the outside judge's two passes as the outcome columns."""
    item = {(k["participant"], k["task_id"]): k["item"] for k in key}
    verdicts = [verdicts_of(p, set(item.values()), f"pass {n}") for n, p in enumerate(passes, 1)]
    tasks = []
    for x, answer, _ in rows(files):
        i = item.get((x["participant"], x["task_id"]))
        x.update({c: v.get(i, "") if answer is not None else "" for c, v in zip(ADDED, verdicts, strict=True)})
        tasks.append(x)
    return tasks


def _csv(path: Path) -> list[dict]:
    return list(csv.DictReader(path.open(encoding="utf-8-sig")))  # Excel saves with a BOM


def main() -> None:
    from .app import create_app

    if len(sys.argv) == 4 and sys.argv[1] == "sheet":
        items, key = sheet(read(Path(sys.argv[2])))
        out = Path(sys.argv[3])
        out.mkdir(parents=True, exist_ok=True)
        # applies_memory: for the second person, who labels the first 60 items (plan, Judge; effect_agreement.py)
        (out / "sheet.csv").write_text(to_csv(items, ["item", "request", "memory", "answer", "applies_memory"],
                                              for_people=True))  # fmt: skip
        (out / "key.csv").write_text(to_csv(key, ["item", "participant", "task_id"]))
        print(f"{len(items)} answers to judge -> {out / 'sheet.csv'}", file=sys.stderr)
        return
    model = ""  # the judge, named in the summary line when it runs here
    if len(sys.argv) == 5 and sys.argv[1] == "merge":
        files, judge, out = read(Path(sys.argv[2])), Path(sys.argv[3]), Path(sys.argv[4])
        tasks = merge(files, _csv(judge / "key.csv"), _csv(judge / "verdicts_1.csv"), _csv(judge / "verdicts_2.csv"))
    elif len(sys.argv) == 3:
        source, out = Path(sys.argv[1]), Path(sys.argv[2])
        files = read(source)
        services = create_app().state.services
        if services.config.mock:  # MOCK=1 left in the shell would give random verdicts under the real model's name
            sys.exit("MOCK=1 is set: the judge would answer at random. Unset it and set TYK_KEY.")
        model = f"judge {services.config.judge_model}, "
        tasks = score(services, files)
    else:
        sys.exit(__doc__)
    out.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (out / name).write_text(text)
    (out / "tasks.csv").write_text(to_csv(tasks, COLUMNS["tasks.csv"] + ADDED))
    judged = [x for x in tasks if x[ADDED[0]] != "" and x[ADDED[1]] != ""]  # a blank in either pass is not a flip
    flips = sum(str(x[ADDED[0]]) != str(x[ADDED[1]]) for x in judged)
    print(f"{len(tasks)} tasks -> {out}; {model}judge flip rate {flips}/{len(judged)}", file=sys.stderr)


if __name__ == "__main__":
    main()
