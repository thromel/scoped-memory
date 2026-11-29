"""Agreement between people and the outcome judge on whether an answer applied a memory (section 16.2).

Usage: python3 analysis/effect_agreement.py applied_label_sheet.csv applied_label_key.csv
The sheet is the pre-test's applied_label_sheet.csv with its applies_memory column filled in by a person (yes / no:
does the answer apply the memory?). The key is applied_label_key.csv, with the study judge's verdict (judge_applied:
Qwen 3.5 122B on Aleph). Half the answers were written without the memory. Standard library only.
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
    return None if expected == 1 else round((observed - expected) / (1 - expected), 4)  # one label only: undefined


def agreement(sheet: list[dict], key: list[dict]) -> dict:
    # A blank verdict (the judge failed) is missing, not "not applied" (review, Nov 29).
    judge = {r["pair_id"]: {"True": True, "False": False}.get(r["judge_applied"]) for r in key}
    rated = [(yes_no(r["applies_memory"]), judge[r["pair_id"]]) for r in sheet if r["pair_id"] in judge]
    rated = [(h, j) for h, j in rated if h is not None and j is not None]
    human, machine = [h for h, _ in rated], [j for _, j in rated]
    return {
        "answers_rated": len(rated),
        "agreement": round(sum(h == j for h, j in rated) / len(rated), 4) if rated else None,
        "cohen_kappa": cohen_kappa(human, machine),
        "judge_says_applied": sum(machine),
        "people_say_applied": sum(human),
    }


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    sheet, key = (list(csv.DictReader(io.StringIO(Path(p).read_text()))) for p in sys.argv[1:])
    for k, v in agreement(sheet, key).items():
        print(f"{k}: {v}")


if __name__ == "__main__":
    main()
