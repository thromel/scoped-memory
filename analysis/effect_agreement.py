"""Agreement between people and the comparison step on whether a memory changed an answer (section 16.2).

Usage: python3 analysis/effect_agreement.py effect_label_sheet.csv effect_label_key.csv
The sheet is the pre-test's effect_label_sheet.csv with its two columns filled in by a person (yes / no):
changed_recommendation (did the memory change the recommendation?) and effect_line_correct (is the effect line
right?). The key is effect_label_key.csv, with the step's decision (step_meaningful). Standard library only.
"""

from __future__ import annotations

import csv
import io
import sys
from pathlib import Path

YES, NO = {"yes", "y", "true", "1"}, {"no", "n", "false", "0"}


def yes_no(value: str) -> bool | None:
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
    return 1.0 if expected == 1 else round((observed - expected) / (1 - expected), 4)


def agreement(sheet: list[dict], key: list[dict]) -> dict:
    step = {r["pair_id"]: r["step_meaningful"] == "True" for r in key}
    pairs = [(yes_no(r["changed_recommendation"]), step[r["pair_id"]]) for r in sheet if r["pair_id"] in step]
    rated = [(h, s) for h, s in pairs if h is not None]
    human, machine = [h for h, _ in rated], [s for _, s in rated]
    lines = [yes_no(r["effect_line_correct"]) for r in sheet if r["pair_id"] in step and step[r["pair_id"]]]
    lines = [x for x in lines if x is not None]
    return {
        "pairs_rated": len(rated),
        "agreement": round(sum(h == s for h, s in rated) / len(rated), 4) if rated else None,
        "cohen_kappa": cohen_kappa(human, machine),
        "step_says_changed": sum(machine),
        "people_say_changed": sum(human),
        "effect_lines_rated": len(lines),
        "effect_lines_correct": round(sum(lines) / len(lines), 4) if lines else None,
    }


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sheet, key = (list(csv.DictReader(io.StringIO(Path(p).read_text()))) for p in sys.argv[1:])
    for k, v in agreement(sheet, key).items():
        print(f"{k}: {v}")


if __name__ == "__main__":
    main()
