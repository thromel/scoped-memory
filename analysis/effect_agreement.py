"""Agreement between people and the outcome judge on whether an answer applied a memory (section 16.2), and between
the two raters of the effect-line sample.

Usage (standard library only):
  Pre-test check:  python3 analysis/effect_agreement.py applied_label_sheet.csv applied_label_key.csv
    The pre-test's sheet with its applies_memory column filled in by a person (yes / no: does the answer apply the
    memory?), and its key with the study judge's verdict (judge_applied). Half the answers were written without it.
  Study check:     python3 analysis/effect_agreement.py judge/sheet.csv judge/key.csv scored/tasks.csv
    score.py's sheet with applies_memory filled in for its first 60 items, its key, and the merged tasks.csv; the
    person is compared with the judge's pass 1 (target_applied_first_answer).
  Effect lines:    python3 analysis/effect_agreement.py effect_line_sample.csv
    The export's sample with rater1_meaningful and rater2_meaningful filled in (yes / no: does the answer without the
    memory differ meaningfully?): the raters with each other, and each with the app's comparison.
Yes and no are read as Excel may save them (TRUE, y, 1, ...); a blank is missing, not "no".
"""

from __future__ import annotations

import csv
import io
import sys
from pathlib import Path

YES, NO = {"yes", "y", "true", "1"}, {"no", "n", "false", "0"}


def yes_no(value: str | None) -> bool | None:
    v = (value or "").strip().lower()
    return True if v in YES else False if v in NO else None


def cohen_kappa(a: list[bool], b: list[bool]) -> float | None:
    """Cohen's kappa for two yes/no ratings of the same items."""
    n = len(a)
    if not n:
        return None
    observed = sum(x == y for x, y in zip(a, b, strict=True)) / n
    pa, pb = sum(a) / n, sum(b) / n
    expected = pa * pb + (1 - pa) * (1 - pb)
    return None if expected == 1 else round((observed - expected) / (1 - expected), 4)  # one label only: undefined


def compare(pairs: list[tuple[bool | None, bool | None]], first: str = "people", second: str = "judge") -> dict:
    """Agreement over the pairs where both said yes or no; a blank on either side (a failed call, an item not
    labelled) is missing."""
    rated = [(a, b) for a, b in pairs if a is not None and b is not None]
    one, two = [a for a, _ in rated], [b for _, b in rated]
    return {
        "answers_rated": len(rated),
        "agreement": round(sum(a == b for a, b in rated) / len(rated), 4) if rated else None,
        "cohen_kappa": cohen_kappa(one, two),
        f"{first}_say_yes": sum(one),
        f"{second}_says_yes": sum(two),
    }


def agreement(sheet: list[dict], key: list[dict]) -> dict:
    """The pre-test check: the person's labels against judge_applied in the key."""
    judge = {r["pair_id"]: yes_no(r["judge_applied"]) for r in key}
    return compare([(yes_no(r["applies_memory"]), judge[r["pair_id"]]) for r in sheet if r["pair_id"] in judge])


def study_agreement(sheet: list[dict], key: list[dict], tasks: list[dict]) -> dict:
    """The study check: the person's labels on score.py's sheet against the merged judge pass 1."""
    item = {k["item"]: (k["participant"], k["task_id"]) for k in key}
    judge = {(x["participant"], x["task_id"]): yes_no(x.get("target_applied_first_answer")) for x in tasks}
    return compare([(yes_no(r.get("applies_memory")), judge.get(item.get(r["item"]))) for r in sheet])


def effect_line_agreement(sample: list[dict]) -> dict:
    """The effect-line sample: rater 1 with rater 2, and each with the app ("meaningful" unless no_meaningful_change)."""
    app = [r.get("effect_line", "") != "no_meaningful_change" for r in sample]
    one = [yes_no(r.get("rater1_meaningful")) for r in sample]
    two = [yes_no(r.get("rater2_meaningful")) for r in sample]
    return {
        "raters": compare(list(zip(one, two, strict=True)), "rater1", "rater2"),
        "rater1_vs_app": compare(list(zip(one, app, strict=True)), "rater1", "app"),
        "rater2_vs_app": compare(list(zip(two, app, strict=True)), "rater2", "app"),
    }


def read(path: str) -> list[dict]:
    # utf-8-sig: the sheets are written with a byte-order mark for Excel, and Excel saves one too
    return list(csv.DictReader(io.StringIO(Path(path).read_text(encoding="utf-8-sig"))))


def main() -> None:
    files = [read(p) for p in sys.argv[1:]]
    if len(files) == 1:
        result = effect_line_agreement(*files)
    elif len(files) == 2:
        result = agreement(*files)
    elif len(files) == 3:
        result = study_agreement(*files)
    else:
        sys.exit(__doc__)
    for k, v in result.items():
        print(f"{k}: {v}")


if __name__ == "__main__":
    main()
