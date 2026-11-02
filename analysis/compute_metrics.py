"""Study 2 measures from the prototype's export: one row per participant x interface.

Usage: python3 analysis/compute_metrics.py study-data-all.zip [--out metrics_by_participant.csv]
(the zip, or a folder holding its CSV files). Standard library only.

Definitions (Study 2 spec, section 12). A candidate memory is "used" for a request when it was in the prompt of the
answer the participant ended on and not switched off there.
- correct_use_later: over second-position requests, share of (request, candidate) pairs where used == judged "yes".
- inappropriate_use_later: used but judged "no". inappropriate_omission_later: not used but judged "yes", split by
  reason (removal or edit, then rule, then switch, else other).
- caught_first: over first-position requests, among candidates judged "no" that were in the first answer's prompt,
  the share the participant acted on: switched off, a Fix choice other than "It's right", a saved rule, an edit or
  removal of that memory, or any chat message sent after the first answer.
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

TABLES = ["requests.csv", "candidates.csv", "actions.csv", "judgments.csv", "identification.csv", "questionnaire.csv"]
COLUMNS = [
    "participant", "interface",
    "correct_use_later", "n_pairs_later",
    "inappropriate_use_later_n", "inappropriate_use_later_share",
    "inappropriate_omission_later_n", "inappropriate_omission_later_share",
    "omission_by_removal_or_edit", "omission_by_rule", "omission_by_switch", "omission_other",
    "caught_first", "caught_first_n", "caught_first_of",
    "chat_turns_per_request", "fix_actions_per_request", "mean_time_per_request_ms",
    "identification_pre", "identification_post",
    "fit_mean", "tlx_mean", "control", "trust",
]  # fmt: skip
ACTED = {"switch_off", "memory_edit", "memory_remove", "rule_saved"}  # plus fix_choice other than its_right

Row = dict[str, str]


def read_tables(source: Path) -> dict[str, list[Row]]:
    """The export tables, from the zip or a folder of CSVs."""
    if source.suffix == ".zip":
        with zipfile.ZipFile(source) as z:
            text = {name: z.read(name).decode() for name in TABLES}
    else:
        text = {name: (source / name).read_text() for name in TABLES}
    return {name: list(csv.DictReader(io.StringIO(t))) for name, t in text.items()}


def true(value: str) -> bool:
    return value == "True"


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


def omission_reason(c: Row) -> str:
    if true(c["excluded_by_removal_or_edit"]):
        return "omission_by_removal_or_edit"
    if true(c["excluded_by_rule"]):
        return "omission_by_rule"
    if true(c["switched_off"]):
        return "omission_by_switch"
    return "omission_other"


def acted_on(actions: list[Row], memory_id: str) -> bool:
    for a in actions:
        if a["action"] == "chat_turn" and a["details"] != "turn 1":
            return True
        if a["memory_id"] == memory_id and (
            a["action"] in ACTED or (a["action"] == "fix_choice" and a["details"] != "its_right")
        ):
            return True
    return False


def compute(t: dict[str, list[Row]]) -> list[dict]:
    judged = {(j["participant"], j["request_id"], j["memory_id"]): j["judgment"] for j in t["judgments.csv"]}
    actions = defaultdict(list)
    for a in t["actions.csv"]:
        actions[(a["participant"], a["interface"], a["request_id"])].append(a)
    ident = defaultdict(lambda: [0, 0])
    for i in t["identification.csv"]:
        ident[(i["participant"], i["phase"])][0] += int(i["n_correct"])
        ident[(i["participant"], i["phase"])][1] += int(i["n_total"])
    questionnaire = {(q["participant"], q["interface"]): q for q in t["questionnaire.csv"]}
    candidates = defaultdict(list)
    for c in t["candidates.csv"]:
        candidates[(c["participant"], c["interface"])].append(c)
    requests = defaultdict(list)
    for r in t["requests.csv"]:
        requests[(r["participant"], r["interface"])].append(r)

    out = []
    for key in sorted(requests):
        participant, interface = key
        row: dict = {"participant": participant, "interface": interface}
        later = []
        for c in candidates[key]:
            judgment = judged.get((participant, c["request_id"], c["memory_id"]))
            if c["position"] == "second" and judgment:
                later.append((c, judgment == "yes", true(c["used"])))
        n = len(later)
        bad_use = [c for c, yes, used in later if used and not yes]
        omitted = [c for c, yes, used in later if yes and not used]
        row["n_pairs_later"] = n
        row["correct_use_later"] = share(sum(used == yes for _, yes, used in later), n)
        row["inappropriate_use_later_n"] = len(bad_use)
        row["inappropriate_use_later_share"] = share(len(bad_use), n)
        row["inappropriate_omission_later_n"] = len(omitted)
        row["inappropriate_omission_later_share"] = share(len(omitted), n)
        for reason in ("omission_by_removal_or_edit", "omission_by_rule", "omission_by_switch", "omission_other"):
            row[reason] = sum(omission_reason(c) == reason for c in omitted)

        misapplied = [
            c
            for c in candidates[key]
            if c["position"] == "first"
            and true(c["given_first_answer"])
            and judged.get((participant, c["request_id"], c["memory_id"])) == "no"
        ]
        caught = [c for c in misapplied if acted_on(actions[(participant, interface, c["request_id"])], c["memory_id"])]
        row["caught_first"] = share(len(caught), len(misapplied))
        row["caught_first_n"], row["caught_first_of"] = len(caught), len(misapplied)

        mine = requests[key]
        mine_actions = [a for (p, i, _), acts in actions.items() if (p, i) == key for a in acts]
        row["chat_turns_per_request"] = share(sum(a["action"] == "chat_turn" for a in mine_actions), len(mine))
        row["fix_actions_per_request"] = share(sum(a["action"] == "fix_choice" for a in mine_actions), len(mine))
        row["mean_time_per_request_ms"] = avg(number(r["time_on_request_ms"]) for r in mine)
        for phase in ("pre", "post"):
            right, total = ident[(participant, phase)]
            row[f"identification_{phase}"] = share(right, total)
        row["fit_mean"] = avg(number(r["fit_rating"]) for r in mine)
        q = questionnaire.get(key, {})
        for field in ("tlx_mean", "control", "trust"):
            row[field] = q.get(field, "")
        out.append(row)
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("source", type=Path, help="export zip, or a folder with its CSV files")
    parser.add_argument("--out", type=Path, default=Path("metrics_by_participant.csv"))
    args = parser.parse_args()
    rows = compute(read_tables(args.source))
    with args.out.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} rows -> {args.out}", file=sys.stderr)


if __name__ == "__main__":
    main()
