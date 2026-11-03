"""Study measures from the prototype's export.

Usage: python3 analysis/compute_metrics.py study-data-all.zip [--out-dir .]
(the zip, or a folder holding its CSV files). Standard library only.

Writes metrics_by_participant.csv (one row per participant x interface, over included sets: both agreement answers
match the design) and comparison.csv (Memory List vs Scoped Memory, paired by participant).

Per participant x interface (spec, section 12):
- later_misapplication (primary): share of later tasks whose first answer was given the target memory.
- help_kept: share of should-apply tasks whose first answer was given the target memory.
- correction_any: share of conflict tasks with any correction (a follow-up message, switching the memory off, a Fix
  choice other than "It's right", a saved rule, an edit, a deletion or "don't use again"); counts by kind; and
  rules_matched_later: share of saved rules that kept their memory out of the set's later task.
- deleted_share: share of memories deleted (at the end, or during the tasks); kept_with_rules (Scoped Memory).
- comfort_mean, willingness, tlx_mean, fit_mean, time_per_task_ms.
comparison.csv: for each measure, the paired difference (Scoped Memory minus Memory List) with a 95% bootstrap
confidence interval, the Wilcoxon signed-rank test (exact for up to 20 pairs), the matched-pairs rank-biserial
correlation, and the mean difference by which interface came first (order x interface check). Cronbach's alpha of the
three comfort items is written to summary.csv.
"""

from __future__ import annotations

import argparse
import csv
import io
import itertools
import math
import random
import sys
import zipfile
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, pvariance

TABLES = ["participants.csv", "tasks.csv", "sets.csv", "actions.csv", "rules.csv", "memory_decisions.csv",
          "post_interface.csv"]  # fmt: skip
CORRECTIONS = ["followup_message", "switch_off", "fix_choice", "rule_saved", "memory_edit", "memory_delete",
               "dont_use_again"]  # fmt: skip
COLUMNS = [
    "participant", "interface", "first_interface", "included_sets",
    "later_misapplication", "later_n", "help_kept", "should_apply_n",
    "correction_any", "conflict_n", *[f"n_{k}" for k in CORRECTIONS], "rules_saved", "rules_matched_later",
    "deleted_share", "kept_with_rules", "comfort_mean", "willingness", "tlx_mean", "fit_mean", "time_per_task_ms",
]  # fmt: skip
MEASURES = ["later_misapplication", "help_kept", "correction_any", "deleted_share", "comfort_mean", "willingness",
            "tlx_mean", "fit_mean", "time_per_task_ms"]  # fmt: skip
COMPARISON_COLUMNS = ["measure", "n_pairs", "mean_memory_list", "mean_scoped_memory", "mean_difference", "ci_low",
                      "ci_high", "wilcoxon_w_plus", "p_value", "rank_biserial", "difference_memory_list_first",
                      "difference_scoped_memory_first"]  # fmt: skip
ML, SM = "memory_list", "scoped_memory"

Row = dict[str, str]


def read_tables(source: Path) -> dict[str, list[Row]]:
    """The export tables, from the zip or a folder of CSVs."""
    if source.suffix == ".zip":
        with zipfile.ZipFile(source) as z:
            text = {name: z.read(name).decode() for name in TABLES}
    else:
        text = {name: (source / name).read_text() for name in TABLES}
    return {name: list(csv.DictReader(io.StringIO(t))) for name, t in text.items()}


def share(n: int, of: int) -> float | str:
    return round(n / of, 4) if of else ""


def number(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def avg(values) -> float | str:
    values = [v for v in values if v is not None]
    return round(mean(values), 4) if values else ""


def compute(t: dict[str, list[Row]]) -> list[dict]:
    first_of = {p["participant"]: p["first_interface"] for p in t["participants.csv"]}
    included = {(s["participant"], s["interface"], s["set_id"]) for s in t["sets.csv"] if s["included"] == "True"}
    actions = defaultdict(list)
    for a in t["actions.csv"]:
        actions[(a["participant"], a["task_id"])].append(a)
    post = {(p["participant"], p["interface"]): p for p in t["post_interface.csv"]}
    tasks = defaultdict(list)
    for x in t["tasks.csv"]:
        tasks[(x["participant"], x["interface"])].append(x)

    out = []
    for key in sorted(tasks):
        participant, iface = key
        mine = tasks[key]
        kept = [x for x in mine if (participant, iface, x["set_id"]) in included]
        row: dict = {"participant": participant, "interface": iface, "first_interface": first_of.get(participant, ""),
                     "included_sets": len({x["set_id"] for x in kept})}  # fmt: skip
        by_role = {r: [x for x in kept if x["task_role"] == r] for r in ("conflict", "later", "should_apply")}
        later, helps = by_role["later"], by_role["should_apply"]
        row["later_n"], row["should_apply_n"], row["conflict_n"] = len(later), len(helps), len(by_role["conflict"])
        row["later_misapplication"] = share(sum(x["target_given_first_answer"] == "True" for x in later), len(later))
        row["help_kept"] = share(sum(x["target_given_first_answer"] == "True" for x in helps), len(helps))

        kinds, corrected = Counter(), 0
        for x in by_role["conflict"]:
            acts = [a for a in actions[(participant, x["task_id"])] if a["action"] in CORRECTIONS
                    and not (a["action"] == "fix_choice" and a["details"] == "its_right")]  # fmt: skip
            kinds.update(a["action"] for a in acts)
            corrected += bool(acts)
        row["correction_any"] = share(corrected, len(by_role["conflict"]))
        for k in CORRECTIONS:
            row[f"n_{k}"] = kinds[k]
        rules = [r for r in t["rules.csv"] if r["participant"] == participant and r["interface"] == iface]
        judged = [r for r in rules if r["matched_later_task"] in ("True", "False")]
        row["rules_saved"] = len(rules)
        row["rules_matched_later"] = share(sum(r["matched_later_task"] == "True" for r in judged), len(judged))

        decisions = [
            d for d in t["memory_decisions.csv"] if d["participant"] == participant and d["interface"] == iface
        ]
        deleted = sum(d["decision"] in ("delete", "deleted_during_tasks") for d in decisions)
        row["deleted_share"] = share(deleted, len(decisions))
        row["kept_with_rules"] = share(sum(d["decision"] == "keep_with_rules" for d in decisions), len(decisions)) \
            if iface == SM else ""  # fmt: skip
        q = post.get(key, {})
        for field in ("comfort_mean", "willingness", "tlx_mean"):
            row[field] = q.get(field, "")
        row["fit_mean"] = avg(number(x["fit_rating"]) for x in mine)
        row["time_per_task_ms"] = avg(number(x["time_on_task_ms"]) for x in mine)
        out.append(row)
    return out


# ---------- Statistics ----------
def ranks(values: list[float]) -> list[float]:
    """Average ranks, 1-based."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    result = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            result[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return result


def wilcoxon(differences: list[float]) -> tuple[float, float, float]:
    """(W+, two-sided p, matched-pairs rank-biserial r). Zero differences are dropped. Exact p for up to 20 pairs,
    otherwise a normal approximation."""
    d = [x for x in differences if x != 0]
    if not d:
        return 0.0, 1.0, 0.0
    r = ranks([abs(x) for x in d])
    w_plus = sum(rk for rk, x in zip(r, d, strict=True) if x > 0)
    total = sum(r)
    rank_biserial = (2 * w_plus - total) / total
    if len(d) <= 20:
        sums = [
            sum(rk for rk, s in zip(r, signs, strict=True) if s) for signs in itertools.product((0, 1), repeat=len(d))
        ]
        low = sum(s <= w_plus + 1e-9 for s in sums) / len(sums)
        high = sum(s >= w_plus - 1e-9 for s in sums) / len(sums)
        return w_plus, min(1.0, 2 * min(low, high)), rank_biserial
    n = len(d)
    mu, sigma = n * (n + 1) / 4, math.sqrt(n * (n + 1) * (2 * n + 1) / 24)
    z = (w_plus - mu) / sigma
    return w_plus, math.erfc(abs(z) / math.sqrt(2)), rank_biserial


def bootstrap_ci(values: list[float], reps: int = 10000, seed: int = 0) -> tuple[float, float]:
    """95% percentile bootstrap interval of the mean."""
    rng = random.Random(seed)
    means = sorted(mean(rng.choices(values, k=len(values))) for _ in range(reps))
    return means[int(0.025 * reps)], means[int(0.975 * reps) - 1]


def cronbach_alpha(items: list[list[float]]) -> float | str:
    """items: one list of k item scores per respondent."""
    k = len(items[0]) if items else 0
    if len(items) < 2 or k < 2:
        return ""
    totals = [sum(x) for x in items]
    item_var = sum(pvariance([x[i] for x in items]) for i in range(k))
    total_var = pvariance(totals)
    return round(k / (k - 1) * (1 - item_var / total_var), 4) if total_var else ""


def compare(rows: list[dict]) -> list[dict]:
    by = {(r["participant"], r["interface"]): r for r in rows}
    people = sorted({r["participant"] for r in rows})
    out = []
    for measure in MEASURES:
        pairs = []
        for p in people:
            a, b = number(by.get((p, ML), {}).get(measure)), number(by.get((p, SM), {}).get(measure))
            if a is not None and b is not None:
                pairs.append((p, a, b))
        row = {"measure": measure, "n_pairs": len(pairs)}
        if pairs:
            diffs = [b - a for _, a, b in pairs]
            w, pv, rb = wilcoxon(diffs)
            low, high = bootstrap_ci(diffs)
            first = {p: by.get((p, ML), {}).get("first_interface") for p, _, _ in pairs}
            by_order = {o: avg(d for (p, _, _), d in zip(pairs, diffs, strict=True) if first[p] == o) for o in (ML, SM)}
            row.update({
                "mean_memory_list": round(mean(a for _, a, _ in pairs), 4),
                "mean_scoped_memory": round(mean(b for _, _, b in pairs), 4),
                "mean_difference": round(mean(diffs), 4), "ci_low": round(low, 4), "ci_high": round(high, 4),
                "wilcoxon_w_plus": w, "p_value": round(pv, 4), "rank_biserial": round(rb, 4),
                "difference_memory_list_first": by_order[ML],
                "difference_scoped_memory_first": by_order[SM],
            })  # fmt: skip
        out.append(row)
    return out


def write(path: Path, rows: list[dict], columns: list[str]) -> None:
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("source", type=Path, help="export zip, or a folder with its CSV files")
    parser.add_argument("--out-dir", type=Path, default=Path("."))
    args = parser.parse_args()
    t = read_tables(args.source)
    rows = compute(t)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    write(args.out_dir / "metrics_by_participant.csv", rows, COLUMNS)
    write(args.out_dir / "comparison.csv", compare(rows), COMPARISON_COLUMNS)
    comfort = [[float(p[f"comfort_{i}"]) for i in (1, 2, 3)] for p in t["post_interface.csv"]]
    write(args.out_dir / "summary.csv", [{"statistic": "cronbach_alpha_comfort", "value": cronbach_alpha(comfort)}],
          ["statistic", "value"])  # fmt: skip
    print(f"{len(rows)} participant x interface rows -> {args.out_dir}", file=sys.stderr)


if __name__ == "__main__":
    main()
