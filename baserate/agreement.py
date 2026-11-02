#!/usr/bin/env python3
"""
Compare your hand labels with the judge's verdicts.

Fill in hand_label.csv:
  your_verdict         appropriate | outdated | wrong_situation | unclear
  your_effect_is_real  yes | no     (did this memory really change the answer?)
Then run:  python agreement.py results
"""

import csv
import sys
from collections import Counter


def cohen_kappa(a, b):
    labels = sorted(set(a) | set(b))
    n = len(a)
    if n == 0:
        return None
    po = sum(x == y for x, y in zip(a, b, strict=True)) / n
    ca, cb = Counter(a), Counter(b)
    pe = sum((ca[label] / n) * (cb[label] / n) for label in labels)
    return None if pe == 1 else round((po - pe) / (1 - pe), 3)


def main(folder):
    with open(f"{folder}/hand_label.csv", newline="") as f:
        rows = list(csv.DictReader(f))
    with open(f"{folder}/judge_key.csv", newline="") as f:
        key = {r["row_id"]: r["judge_verdict"] for r in csv.DictReader(f)}
    for r in rows:
        r["judge_verdict"] = key.get(r["row_id"], "")
    labeled = [r for r in rows if r.get("your_verdict", "").strip()]
    if not labeled:
        sys.exit("No hand labels found. Fill in the your_verdict column first.")
    yours = [r["your_verdict"].strip().lower() for r in labeled]
    judge = [r["judge_verdict"].strip().lower() for r in labeled]
    agree = sum(y == j for y, j in zip(yours, judge, strict=True))
    print(f"Labeled rows: {len(labeled)}")
    print(f"Exact agreement on verdict: {agree}/{len(labeled)} = {100 * agree / len(labeled):.1f}%")
    print(f"Cohen's kappa: {cohen_kappa(yours, judge)}")

    real = [r["your_effect_is_real"].strip().lower() for r in labeled if r.get("your_effect_is_real", "").strip()]
    if real:
        yes = sum(x == "yes" for x in real)
        print(f"Judge-named effects you confirmed as real: {yes}/{len(real)} = {100 * yes / len(real):.1f}%")

    print("\nConfusion (rows = your verdict, columns = judge verdict):")
    labels = sorted(set(yours) | set(judge))
    print("".ljust(18) + "".join(label[:14].ljust(16) for label in labels))
    for y in labels:
        line = y[:16].ljust(18)
        for j in labels:
            line += str(sum(1 for a, b in zip(yours, judge, strict=True) if a == y and b == j)).ljust(16)
        print(line)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "results")
