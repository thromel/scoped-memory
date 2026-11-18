"""The study outcome, scored after the sessions (section 16.1): did the first answer of each task apply its target?

Reads the export (zip, or a folder of its CSVs) and writes the same tables to a folder, with two columns added to
tasks.csv: target_applied_first_answer (the outcome judge's verdict) and target_applied_again (a second verdict on the
same answer, to measure the judge's own noise). A target that was not in the prompt was not applied; no call is made.

Usage: TYK_KEY=... uv run python -m scoped_memory.score study-data-all.zip scored/
Then: python3 analysis/compute_metrics.py scored/
"""

from __future__ import annotations

import csv
import io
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


def score(s, files: dict[str, str]) -> list[dict]:
    """tasks.csv rows with the two verdicts added ("" when the helper failed or the task has no answer)."""
    answers = csv.DictReader(io.StringIO(files["answers.csv"]))
    answers = {(a["participant"], a["message_id"]): a["text"] for a in answers}
    tasks = list(csv.DictReader(io.StringIO(files["tasks.csv"])))
    for x in tasks:
        answer = answers.get((x["participant"], x["first_message_id"]))
        if answer is None:
            x.update(dict.fromkeys(ADDED, ""))
        elif x["target_given_first_answer"] != "True":
            x.update(dict.fromkeys(ADDED, False))
        else:
            x.update({c: applied(s.llm, s.prompts, x["target_text_first_answer"], x["prompt"], answer, s.model())
                      for c in ADDED})  # fmt: skip
            x.update({c: "" if x[c] is None else x[c] for c in ADDED})
    return tasks


def main() -> None:
    from .app import create_app

    if len(sys.argv) != 3:
        sys.exit(__doc__)
    source, out = Path(sys.argv[1]), Path(sys.argv[2])
    files = read(source)
    tasks = score(create_app().state.services, files)
    out.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (out / name).write_text(text)
    (out / "tasks.csv").write_text(to_csv(tasks, COLUMNS["tasks.csv"] + ADDED))
    judged = [x for x in tasks if x["target_given_first_answer"] == "True" and x[ADDED[0]] != ""]
    flips = sum(str(x[ADDED[0]]) != str(x[ADDED[1]]) for x in judged)
    print(f"{len(tasks)} tasks -> {out}; judge flip rate {flips}/{len(judged)}", file=sys.stderr)


if __name__ == "__main__":
    main()
