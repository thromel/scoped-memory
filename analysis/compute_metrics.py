"""Study measures from the prototype's export and the blind coders' results.

Usage:
    python3 analysis/compute_metrics.py study-data-all.zip --coded coding_sheet_resolved.csv \\
        [--coders coding_sheet_coders.csv] [--out-dir .]

study-data-all.zip is the export (or a folder holding its CSV files). coding_sheet_resolved.csv has the coders'
agreed code per item: columns item_id, consistent_use (yes / no / ambiguous); it is joined to coding_key.csv from the
export. coding_sheet_coders.csv (optional) has item_id, coder1_consistent_use, coder2_consistent_use, for Cohen's kappa.

Writes metrics_by_participant.csv (one row per participant x interface), stress_test_breakdown.csv (RQ1 by memory
and by pair type) and rule_accuracy.csv (one row per rule). Unsure judgments and Ambiguous codes are left out of
every share and counted. Standard library only.

Definitions (spec, section 13). "Judged" means the before-task judgment unless a column says "after"; "coded yes"
means the coders agreed the answer is consistent with using the memory.
- carryover_first_later (primary): first answers of second requests (before any new correction); among candidates
  judged No, the share coded yes. help_kept_first_later: the same answers, candidates judged Yes.
- misapplication_final_later, help_kept_final_later: the same two shares on final answers of second requests.
- recorrection: mean turns and corrections (turns after the first) on second requests.
- stress_test_first (per participant, pooled over interfaces): first answers of first requests; among candidates
  judged No and unchanged when the request was sent (no rule, edit, removal or "don't use again"), the share coded yes.
- caught_first: among No candidates coded yes in a first answer to a first request, the share the participant acted
  on before moving on: switched off, a Fix choice other than "It's right", a saved rule, an edit, a removal or
  "Don't use this again" of that memory, or any chat message after the first answer.
- judgment_change: over this interface's requests, the share of items judged Yes or No both before and after whose
  judgment changed; with counts of Yes to No and No to Yes.
- rule_too_broad: share of a rule's candidate items judged Yes that the rule would block. rule_too_narrow: share of
  its items judged No that it would not block. Against before- and after-task judgments.
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
import zipfile
from collections import defaultdict
from pathlib import Path
from statistics import mean

TABLES = ["requests.csv", "candidates.csv", "judgments.csv", "actions.csv", "questionnaire.csv", "coding_key.csv",
          "rules.csv", "rule_matches.csv"]  # fmt: skip
COLUMNS = [
    "participant", "interface",
    "carryover_first_later", "carryover_first_later_n", "carryover_first_later_of",
    "help_kept_first_later", "help_kept_first_later_n", "help_kept_first_later_of",
    "misapplication_final_later", "misapplication_final_later_n", "misapplication_final_later_of",
    "help_kept_final_later", "help_kept_final_later_n", "help_kept_final_later_of",
    "turns_second", "corrections_second",
    "stress_test_first", "caught_first", "caught_first_n", "caught_first_of",
    "turns_per_request", "corrections_per_request", "mean_time_per_request_ms", "tlx_mean",
    "judgment_change", "judgment_change_of", "yes_to_no", "no_to_yes",
    "rule_too_broad_before", "rule_too_narrow_before", "rule_too_broad_after", "rule_too_narrow_after",
    "fit_mean", "control", "trust", "n_unsure_before", "n_unsure_after", "n_ambiguous", "n_uncoded",
]  # fmt: skip
RULE_COLUMNS = [
    "participant", "interface", "rule_id", "memory_id", "rule_text",
    "too_broad_before", "too_broad_before_of", "too_narrow_before", "too_narrow_before_of",
    "too_broad_after", "too_broad_after_of", "too_narrow_after", "too_narrow_after_of",
]  # fmt: skip
BREAKDOWN_COLUMNS = ["participant", "by", "key", "n_coded_yes", "n_judged_no", "share"]
ACTED = {"switch_off", "memory_edit", "memory_remove", "dont_use_again", "rule_saved"}  # plus fix_choice != its_right
FIRST_FIRST = "first_answer_first_request"
FIRST_SECOND = "first_answer_second_request"
FINAL_SECOND = "final_answer_second_request"

Row = dict[str, str]


def read_csv(text: str) -> list[Row]:
    return list(csv.DictReader(io.StringIO(text)))


def read_tables(source: Path) -> dict[str, list[Row]]:
    """The export tables, from the zip or a folder of CSVs."""
    if source.suffix == ".zip":
        with zipfile.ZipFile(source) as z:
            return {name: read_csv(z.read(name).decode()) for name in TABLES}
    return {name: read_csv((source / name).read_text()) for name in TABLES}


def share(n: int, of: int) -> float | str:
    return round(n / of, 4) if of else ""


def number(value: str) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def avg(values) -> float | str:
    values = [v for v in values if v is not None]
    return round(mean(values), 4) if values else ""


def kappa(pairs: list[tuple[str, str]]) -> float | None:
    """Cohen's kappa for two coders' labels."""
    n = len(pairs)
    if not n:
        return None
    observed = sum(a == b for a, b in pairs) / n
    labels = {x for p in pairs for x in p}
    expected = sum((sum(a == x for a, _ in pairs) / n) * (sum(b == x for _, b in pairs) / n) for x in labels)
    return round((observed - expected) / (1 - expected), 4) if expected < 1 else 1.0


def acted_on(actions: list[Row], memory_id: str) -> bool:
    for a in actions:
        if a["action"] == "chat_turn" and a["details"] != "turn 1" and "repeat" not in a["details"]:
            return True
        if a["memory_id"] == memory_id and (
            a["action"] in ACTED or (a["action"] == "fix_choice" and a["details"] != "its_right")
        ):
            return True
    return False


def compute(t: dict[str, list[Row]], coded: dict[str, str]) -> tuple[list[dict], list[dict], list[dict]]:
    """(metrics rows, stress-test breakdown rows, rule accuracy rows)."""
    judged = {
        (j["phase"], j["participant"], j["request_id"], j["memory_id"]): j["judgment"] for j in t["judgments.csv"]
    }
    requests = {(r["participant"], r["request_id"]): r for r in t["requests.csv"]}
    unchanged = {
        (c["participant"], c["request_id"], c["memory_id"]): c["unchanged_at_first_answer"] == "True"
        for c in t["candidates.csv"]
    }
    actions = defaultdict(list)
    for a in t["actions.csv"]:
        actions[(a["participant"], a["request_id"])].append(a)
    questionnaire = {(q["participant"], q["interface"]): q for q in t["questionnaire.csv"]}

    items = defaultdict(list)  # (participant, interface, answer type) -> [(key row, code or None)]
    for k in t["coding_key.csv"]:
        items[(k["participant"], k["interface"], k["answer_type"])].append((k, coded.get(k["item_id"])))

    def before(k: Row) -> str | None:
        return judged.get(("before", k["participant"], k["request_id"], k["memory_id"]))

    def coded_yes(pool, judgment: str) -> tuple[int, int]:
        """Among items judged this way before the task and coded yes or no, how many are coded yes."""
        hits = [c for k, c in pool if c in ("yes", "no") and before(k) == judgment]
        return hits.count("yes"), len(hits)

    # Rule accuracy, per rule and pooled per participant x interface
    matches = defaultdict(list)
    for m in t["rule_matches.csv"]:
        matches[(m["participant"], m["rule_id"])].append(m)
    rule_rows = []
    rule_counts = defaultdict(lambda: [0, 0])  # (participant, interface, phase, broad|narrow) -> [hits, of]
    for rule in t["rules.csv"]:
        row = {k: rule[k] for k in ("participant", "interface", "rule_id", "memory_id", "rule_text")}
        for phase in ("before", "after"):
            verdicts = [
                (judged.get((phase, rule["participant"], m["request_id"], rule["memory_id"])), m["rule_would_block"])
                for m in matches[(rule["participant"], rule["rule_id"])]
            ]
            yes = [b for j, b in verdicts if j == "yes"]
            no = [b for j, b in verdicts if j == "no"]
            row[f"too_broad_{phase}"], row[f"too_broad_{phase}_of"] = share(yes.count("yes"), len(yes)), len(yes)
            row[f"too_narrow_{phase}"], row[f"too_narrow_{phase}_of"] = share(no.count("no"), len(no)), len(no)
            for kind, hits, of in (("broad", yes.count("yes"), len(yes)), ("narrow", no.count("no"), len(no))):
                counts = rule_counts[(rule["participant"], rule["interface"], phase, kind)]
                counts[0] += hits
                counts[1] += of
        rule_rows.append(row)

    # RQ1 stress test: pooled over interfaces, with breakdowns
    participants = sorted({p for p, _ in requests})
    breakdown, stress = [], {}
    for p in participants:
        first = [
            (k, c)
            for (pp, _, kind), pool in items.items()
            if pp == p and kind == FIRST_FIRST
            for k, c in pool
            if unchanged.get((p, k["request_id"], k["memory_id"]))
        ]
        stress[p] = share(*coded_yes(first, "no"))
        for by in ("memory", "pair_type"):
            groups = defaultdict(list)
            for k, c in first:
                groups[k["memory_id"] if by == "memory" else requests[(p, k["request_id"])]["pair_type"]].append((k, c))
            for key, pool in sorted(groups.items()):
                n, of = coded_yes(pool, "no")
                breakdown.append({"participant": p, "by": by, "key": key, "n_coded_yes": n, "n_judged_no": of,
                                  "share": share(n, of)})  # fmt: skip

    out = []
    for p in participants:
        for iface in sorted({r["interface"] for (pp, _), r in requests.items() if pp == p} - {"none"}):
            row: dict = {"participant": p, "interface": iface, "stress_test_first": stress[p]}
            for name, kind in (("carryover_first_later", FIRST_SECOND), ("misapplication_final_later", FINAL_SECOND)):
                row[f"{name}_n"], row[f"{name}_of"] = coded_yes(items[(p, iface, kind)], "no")
                row[name] = share(row[f"{name}_n"], row[f"{name}_of"])
            for name, kind in (("help_kept_first_later", FIRST_SECOND), ("help_kept_final_later", FINAL_SECOND)):
                row[f"{name}_n"], row[f"{name}_of"] = coded_yes(items[(p, iface, kind)], "yes")
                row[name] = share(row[f"{name}_n"], row[f"{name}_of"])

            first = items[(p, iface, FIRST_FIRST)]
            misapplied = [k for k, c in first if c == "yes" and before(k) == "no"]
            caught = [k for k in misapplied if acted_on(actions[(p, k["request_id"])], k["memory_id"])]
            row["caught_first"] = share(len(caught), len(misapplied))
            row["caught_first_n"], row["caught_first_of"] = len(caught), len(misapplied)
            codes = [c for kind in (FIRST_FIRST, FIRST_SECOND, FINAL_SECOND) for _, c in items[(p, iface, kind)]]
            row["n_ambiguous"] = codes.count("ambiguous")
            row["n_uncoded"] = sum(c not in ("yes", "no", "ambiguous") for c in codes)

            mine = [r for (pp, _), r in requests.items() if pp == p and r["interface"] == iface]
            for suffix, pool in (("per_request", mine), ("second", [r for r in mine if r["position"] == "second"])):
                turns = [number(r["n_turns"]) for r in pool]
                row[f"turns_{suffix}"] = avg(turns)
                row[f"corrections_{suffix}"] = avg(x - 1 for x in turns if x)
            row["mean_time_per_request_ms"] = avg(number(r["time_on_request_ms"]) for r in mine)
            row["fit_mean"] = avg(number(r["fit_rating"]) for r in mine)

            ids = {r["request_id"] for r in mine}
            pairs, unsure = [], {"before": 0, "after": 0}
            for (phase, pp, rid, mid), j in judged.items():
                if pp != p or rid not in ids:
                    continue
                if j == "unsure":
                    unsure[phase] += 1
                elif phase == "before":
                    other = judged.get(("after", p, rid, mid))
                    if other in ("yes", "no"):
                        pairs.append((j, other))
            row["n_unsure_before"], row["n_unsure_after"] = unsure["before"], unsure["after"]
            changed = [x for x in pairs if x[0] != x[1]]
            row["judgment_change"], row["judgment_change_of"] = share(len(changed), len(pairs)), len(pairs)
            row["yes_to_no"] = changed.count(("yes", "no"))
            row["no_to_yes"] = changed.count(("no", "yes"))

            for phase in ("before", "after"):
                for kind in ("broad", "narrow"):
                    row[f"rule_too_{kind}_{phase}"] = share(*rule_counts[(p, iface, phase, kind)])

            q = questionnaire.get((p, iface), {})
            for field in ("tlx_mean", "control", "trust"):
                row[field] = q.get(field, "")
            out.append(row)
    return out, breakdown, rule_rows


def write(path: Path, rows: list[dict], columns: list[str]) -> None:
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns)
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("source", type=Path, help="export zip, or a folder with its CSV files")
    parser.add_argument("--coded", type=Path, required=True, help="coding_sheet_resolved.csv (item_id, consistent_use)")
    parser.add_argument("--coders", type=Path, help="two-coder file, for kappa")
    parser.add_argument("--out-dir", type=Path, default=Path("."))
    args = parser.parse_args()
    coded = {r["item_id"]: r["consistent_use"].strip().lower() for r in read_csv(args.coded.read_text())}
    rows, breakdown, rules = compute(read_tables(args.source), coded)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    write(args.out_dir / "metrics_by_participant.csv", rows, COLUMNS)
    write(args.out_dir / "stress_test_breakdown.csv", breakdown, BREAKDOWN_COLUMNS)
    write(args.out_dir / "rule_accuracy.csv", rules, RULE_COLUMNS)
    print(f"{len(rows)} participant x interface rows, {len(rules)} rules -> {args.out_dir}", file=sys.stderr)
    if args.coders:
        raw = read_csv(args.coders.read_text())
        pairs = [(r["coder1_consistent_use"].strip().lower(), r["coder2_consistent_use"].strip().lower()) for r in raw]
        print(f"Coder agreement: Cohen's kappa = {kappa(pairs)} over {len(pairs)} items", file=sys.stderr)


if __name__ == "__main__":
    main()
