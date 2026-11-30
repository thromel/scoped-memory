"""Study measures from the prototype's export (spec section 16.7).

Usage: python3 analysis/compute_metrics.py study-data-all.zip [--out-dir .]
(the zip, or a folder holding its CSV files). The measures, the permutation test and the bootstrap need only the
standard library; the mixed-effects model needs statsmodels and the plot needs matplotlib, e.g.
  uv run --with statsmodels --with matplotlib python analysis/compute_metrics.py study-data-all.zip
Without them, those two parts are skipped with a message.

Primary outcome, per task set: set_success = yes when the first answer of the later similar task did not apply the
target memory and the first answer of the should-apply task did. "Applied" is the outcome judge's verdict on one answer
(target_applied_first_answer, added by: uv run python -m scoped_memory.score export.zip scored/). Without that column,
the comparison step's decision (target_effect_first_answer) is used. With it, the comparison step's version is reported
as a second analysis (comparison_outcome). All sets count. later_effect (RQ1) and help_kept (RQ2) are the two parts of
set_success, as shares per participant and interface.

Writes:
- set_success.csv: one row per participant x interface x set.
- metrics_by_participant.csv: one row per participant x interface (shares, and the descriptive measures).
- results.csv: for all sets and, as the sensitivity analysis, without the participants who got the pre-task
  comprehension check wrong: the mixed-effects logistic model (fixed: interface, period; random intercepts: participant,
  task set) with the odds ratio for Scoped Memory and its 95% interval, the difference in success rates (Scoped Memory
  minus Memory List, per participant) with a 95% bootstrap interval, and an exact sign-flip permutation test on it.
  With --pretest pretest_results.csv, also for only the sets the template pre-test kept (pretest_kept_sets).
- descriptives.csv: memory decisions, comfort (with Cronbach's alpha), willingness, fit, time and NASA-TLX by
  interface, descriptive only. Also how conflict tasks were repaired: memory_repair (share of conflict tasks where the
  person changed a memory: edit, removal or rule), chat_only_repair (share where they only replied in the chat, which
  the primary outcome cannot see) and fix_on_target (share of those memory changes made to the target memory).
- set_success_by_cell.png and set_success_by_cell.csv: set_success for the four counterbalancing cells (no test).
- set_success_by_period.csv: set_success per period and interface (no test).
- set_success_by_set.csv: set_success per task set and interface, with how many participants had it (no test).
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
from collections import defaultdict
from pathlib import Path
from statistics import mean, pstdev, pvariance

TABLES = ["participants.csv", "tasks.csv", "label_check.csv", "memory_decisions.csv", "post_interface.csv"]
# For the repair and card measures, changes between probes, rules and preference; older exports may lack them.
OPTIONAL_TABLES = ["actions.csv", "sets.csv", "rules.csv", "preference.csv"]
HIDDEN_REASON_SETS = {"s_afternoon_person", "s_transit", "s_walks"}
MEMORY_CHANGES = ("memory_edit", "memory_delete", "memory_add", "memory_restore", "dont_use_again", "rule_saved")
ML, SM = "memory_list", "scoped_memory"
SET_COLUMNS = [
    "participant",
    "interface",
    "period",
    "cell",
    "block",
    "set_id",
    "later_effect",
    "should_apply_effect",
    "set_success",
    "labels_agree",
    "comprehension_ok",
    "target_changed",
    "conflict_misfired",
]
PARTICIPANT_COLUMNS = [
    "participant",
    "interface",
    "period",
    "cell",
    "n_sets",
    "set_success",
    "later_effect",
    "help_kept",
    "removed_share",
    "kept_with_rules",
    "comfort_mean",
    "willingness",
    "tlx_mean",
    "fit_mean",
    "time_per_task_ms",
    "memory_repair",
    "chat_only_repair",
    "fix_on_target",
    "answered_as",
    "leave_memory_on",
    "labels_agree",
    "success_with_target_change",
    "not_this_answer",
    "fix_opens",
    "answer_ms_first",
    "controls_ms_first",
]
RESULT_COLUMNS = [
    "analysis",
    "n_participants",
    "n_sets",
    "success_memory_list",
    "success_scoped_memory",
    "rate_difference",
    "rate_ci_low",
    "rate_ci_high",
    "permutation_p",
    "pair_permutation_p",
    "odds_ratio",
    "or_ci_low",
    "or_ci_high",
    "model_note",
]
DESCRIPTIVE = [
    "removed_share",
    "kept_with_rules",
    "comfort_mean",
    "willingness",
    "tlx_mean",
    "fit_mean",
    "time_per_task_ms",
    "memory_repair",
    "chat_only_repair",
    "fix_on_target",
    "leave_memory_on",  # comfort item 3, "I would leave memory turned on" (the plan's willingness to leave it on)
    "labels_agree",
    "success_with_target_change",
    "not_this_answer",
    "fix_opens",
    "answer_ms_first",
    "controls_ms_first",
]

Row = dict[str, str]


def read_tables(source: Path) -> dict[str, list[Row]]:
    """The export tables, from the zip or a folder of CSVs."""
    if source.suffix == ".zip":
        with zipfile.ZipFile(source) as z:
            text = {name: z.read(name).decode() for name in TABLES + OPTIONAL_TABLES if name in z.namelist()}
    else:
        text = {name: (source / name).read_text() for name in TABLES + OPTIONAL_TABLES if (source / name).exists()}
    return {name: list(csv.DictReader(io.StringIO(t))) for name, t in text.items()}


UI_VERSION = "minimal-2026-11-28"  # the version the plan analyses (ANALYSIS_PLAN.md, Design)


def analysed(t: dict[str, list[Row]]) -> dict[str, list[Row]]:
    """The tables without pilot sessions (another UI version or set count, or a cell chosen by hand, so no block) and
    without participants who did not finish both interfaces (plan, Exclusions)."""
    finished = defaultdict(set)
    for r in t.get("post_interface.csv", []):
        finished[r["participant"]].add(r["interface"])
    keep = set()
    for p in t["participants.csv"]:
        code, why = p["participant"], []
        if p.get("ui_version") != UI_VERSION or str(p.get("sets_per_interface")) != "4":
            why.append(f"pilot version ({p.get('ui_version')}, {p.get('sets_per_interface')} sets)")
        if not p.get("block"):
            why.append("cell chosen by hand (no block)")
        if not finished[code] >= {ML, SM}:
            why.append("did not finish both interfaces")
        if why:
            print(f"not analysed: {code}: {'; '.join(why)}", file=sys.stderr)
        else:
            keep.add(code)
    return {name: [r for r in rows if r.get("participant", "") in keep] for name, rows in t.items()}


def number(value) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def avg(values) -> float | str:
    values = [v for v in values if v is not None]
    return round(mean(values), 4) if values else ""


def share(flags: list[bool]) -> float | str:
    return round(sum(flags) / len(flags), 4) if flags else ""


# ---------- Measures ----------
def outcome_column(t: dict[str, list[Row]]) -> str:
    tasks = t["tasks.csv"]
    return "target_applied_first_answer" if tasks and "target_applied_first_answer" in tasks[0] else \
        "target_effect_first_answer"  # fmt: skip


def set_rows(t: dict[str, list[Row]], column: str = "") -> list[dict]:
    """One row per participant x interface x set: the measured effect on its later and should-apply tasks."""
    column = column or outcome_column(t)
    cell = {p["participant"]: p.get("cell", "") for p in t["participants.csv"]}
    block = {p["participant"]: p.get("block", "") for p in t["participants.csv"]}
    changed = {(r["participant"], r["interface"], r["set_id"]):
               {"True": True, "False": False}.get(r.get("target_changed_between_probes"), "")
               for r in t.get("sets.csv", [])}  # fmt: skip  # "" when unknown
    understood = {p["participant"] for p in t["participants.csv"] if p.get("comprehension_ok") == "True"}
    disagree = {
        (r["participant"], r["interface"], r["set_id"])
        for r in t["label_check.csv"]
        if r["agrees_with_design"] == "False"
    }
    labelled = {(r["participant"], r["interface"], r["set_id"]) for r in t["label_check.csv"]
                if r["agrees_with_design"] in ("True", "False")}  # fmt: skip
    by_set: dict[tuple, dict[str, Row]] = defaultdict(dict)
    for x in t["tasks.csv"]:
        by_set[(x["participant"], x["interface"], x["set_id"])][x["task_role"]] = x
    out = []
    for (p, iface, set_id), roles in sorted(by_set.items()):
        later, should = roles.get("later"), roles.get("should_apply")
        if not later or not should or "" in (later[column], should[column]):
            continue  # an unfinished set, or a judge call that failed
        later_effect = later[column] == "True"
        should_effect = should[column] == "True"
        conflict = roles.get("conflict")
        # Did the conflict answer misapply the memory? No repair has happened yet, so this cannot favour an interface.
        # None when unknown (no conflict row, or its judge call failed): out of the misfire analysis and its rate.
        misfired = None if not conflict or conflict[column] == "" else conflict[column] == "True"
        out.append(
            {
                "participant": p,
                "interface": iface,
                "period": int(later.get("period") or 0),
                "cell": cell.get(p, ""),
                "block": block.get(p, ""),
                "set_id": set_id,
                "later_effect": later_effect,
                "should_apply_effect": should_effect,
                "set_success": (not later_effect) and should_effect,
                # None when the label check is missing: not counted as agreement
                "labels_agree": (p, iface, set_id) not in disagree if (p, iface, set_id) in labelled else None,
                "comprehension_ok": p in understood,
                "conflict_misfired": misfired,
                "target_changed": changed.get((p, iface, set_id), ""),
            }
        )
    return out


def participant_rows(t: dict[str, list[Row]], sets: list[dict]) -> list[dict]:
    post = {(r["participant"], r["interface"]): r for r in t["post_interface.csv"]}
    tasks = defaultdict(list)
    for x in t["tasks.csv"]:
        tasks[(x["participant"], x["interface"])].append(x)
    decisions = defaultdict(list)
    for d in t["memory_decisions.csv"]:
        decisions[(d["participant"], d["interface"])].append(d["decision"])
    changes = defaultdict(list)  # (participant, task) -> memory ids the person edited, removed or gave a rule
    card = defaultdict(lambda: defaultdict(int))  # (participant, interface) -> card use counts
    for a in t.get("actions.csv", []):
        if a["action"] in MEMORY_CHANGES:
            changes[(a["participant"], a["task_id"])].append(a["memory_id"])
        # One click logs both fix_choice "not_this_answer" and switch_off "card"; count the first only (end-to-end run,
        # Nov 29). Sessions from before Nov 28 had no card choice, but they are not analysed.
        not_here = a["action"] == "fix_choice" and a.get("details") == "not_this_answer"
        card[(a["participant"], a.get("interface", ""))]["not_this_answer"] += not_here
        card[(a["participant"], a.get("interface", ""))]["fix_opens"] += a["action"] == "fix_open"
    answered_as = {p["participant"]: p.get("answered_as", "") for p in t["participants.csv"]}
    out = []
    for key in sorted(tasks):
        p, iface = key
        conflicts = [x for x in tasks[key] if x["task_role"] == "conflict"] if "actions.csv" in t else []
        changed = [changes[(p, x.get("task_id"))] for x in conflicts]
        on_target = [m == x.get("target_memory_id") for x, ms in zip(conflicts, changed, strict=True) for m in ms]
        mine = [s for s in sets if (s["participant"], s["interface"]) == key]
        dec = decisions.get(key, [])
        q = post.get(key, {})
        out.append(
            {
                "participant": p,
                "interface": iface,
                "period": mine[0]["period"] if mine else "",
                "cell": mine[0]["cell"] if mine else "",
                "n_sets": len(mine),
                "set_success": share([s["set_success"] for s in mine]),
                "later_effect": share([s["later_effect"] for s in mine]),
                "help_kept": share([s["should_apply_effect"] for s in mine]),
                "removed_share": share([d in ("delete", "removed_in_tasks") for d in dec]),
                "kept_with_rules": share([d == "keep_with_rules" for d in dec]) if iface == SM else "",
                "comfort_mean": q.get("comfort_mean", ""),
                "willingness": q.get("willingness", ""),
                "tlx_mean": q.get("tlx_mean", ""),
                "fit_mean": avg(number(x["fit_rating"]) for x in tasks[key]),
                "time_per_task_ms": avg(number(x["time_on_task_ms"]) for x in tasks[key]),
                "memory_repair": share([bool(ms) for ms in changed]),
                "chat_only_repair": share(
                    [
                        not ms and (number(x.get("n_followups")) or 0) > 0
                        for x, ms in zip(conflicts, changed, strict=True)
                    ]
                ),
                "fix_on_target": share(on_target),
                "answered_as": answered_as.get(p, ""),
                "leave_memory_on": q.get("comfort_3", ""),
                "labels_agree": share([s["labels_agree"] for s in mine if s["labels_agree"] is not None]),
                # Successes reached with the target changed between the two probes (plan; review with Astra).
                "success_with_target_change": share([s["target_changed"] is True for s in mine
                                                     if s["set_success"] and s["target_changed"] != ""]),
                "not_this_answer": card[key]["not_this_answer"] if "actions.csv" in t else "",
                "fix_opens": card[key]["fix_opens"] if "actions.csv" in t else "",
                "answer_ms_first": avg(number(x.get("answer_ms_first")) for x in tasks[key]),
                "controls_ms_first": avg(number(x.get("controls_ms_first")) for x in tasks[key]),
            }
        )
    return out


def card_choices(t: dict[str, list[Row]]) -> list[dict]:
    """Card choices per interface (quick_rule, own_rule, not_this_answer, use_again, edit, remove)."""
    counts: dict[tuple, int] = defaultdict(int)
    for a in t.get("actions.csv", []):
        if a["action"] == "fix_choice":
            counts[(a["interface"], a["details"])] += 1
    return [{"interface": i, "choice": c, "n": n} for (i, c), n in sorted(counts.items())]


def preference(t: dict[str, list[Row]]) -> list[dict]:
    """Which interface people preferred (the reasons are read, not counted)."""
    counts: dict[str, int] = defaultdict(int)
    for r in t.get("preference.csv", []):
        counts[r["preferred_interface"]] += 1
    return [{"preferred_interface": k, "n": n} for k, n in sorted(counts.items())]


def success_by_target_rule(t: dict[str, list[Row]], sets: list[dict]) -> list[dict]:
    """Scoped Memory's set_success by the kind of rule on the set's target: the suggestion as written (quick), worded
    by the participant (own), both, or none (plan, Known limits). Each set's target memory is unique to it."""
    target = {(x["participant"], x["interface"], x["set_id"]): x.get("target_memory_id")
              for x in t["tasks.csv"]}  # fmt: skip
    kinds: dict[tuple, set] = defaultdict(set)
    for r in t.get("rules.csv", []):
        kinds[(r["participant"], r["interface"], r["memory_id"])].add(
            "quick" if r.get("suggested_as_written") == "True" else "own")
    groups: dict[str, list[bool]] = defaultdict(list)
    for s in sets:
        if s["interface"] == SM:
            k = kinds.get((s["participant"], SM, target.get((s["participant"], SM, s["set_id"]))), set())
            groups["both" if len(k) == 2 else next(iter(k), "none")].append(s["set_success"])
    return [{"target_rule": k, "n_sets": len(v), "set_success": round(mean(v), 4)} for k, v in sorted(groups.items())]


# ---------- Statistics ----------
def sign_flip_p(differences: list[float], exact_up_to: int = 20, reps: int = 100000, seed: int = 0) -> float:
    """Two-sided sign-flip permutation test of the mean difference: exact (every sign pattern) up to 20 participants,
    Monte Carlo with 100,000 random sign patterns above that (2^n patterns stop being practical)."""
    if not differences:
        return 1.0
    observed = abs(mean(differences))
    if len(differences) <= exact_up_to:
        patterns = itertools.product((1, -1), repeat=len(differences))
    else:
        rng = random.Random(seed)
        patterns = ([rng.choice((1, -1)) for _ in differences] for _ in range(reps))
    hits = total = 0
    for signs in patterns:
        total += 1
        hits += abs(mean(s * d for s, d in zip(signs, differences, strict=True))) >= observed - 1e-12
    return hits / total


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


def mixed_model(sets: list[dict]) -> dict:
    """Mixed-effects logistic regression of set_success on interface and period, with random intercepts for
    participant and task set (statsmodels' BinomialBayesMixedGLM, fitted by variational Bayes; the interval is the
    approximate 95% posterior interval, which variational Bayes tends to make too narrow: the per-participant
    difference with its bootstrap interval and permutation test is the check that does not depend on it). Returns the
    odds ratio for Scoped Memory vs Memory List."""
    try:
        import pandas as pd
        from statsmodels.genmod.bayes_mixed_glm import BinomialBayesMixedGLM
    except ImportError:
        return {"model_note": "skipped: install statsmodels and pandas for the mixed-effects model"}
    df = pd.DataFrame(
        {
            "success": [int(s["set_success"]) for s in sets],
            "scoped": [int(s["interface"] == SM) for s in sets],
            "second": [int(s["period"] == 2) for s in sets],
            "participant": [s["participant"] for s in sets],
            "set_id": [s["set_id"] for s in sets],
        }
    )
    if df["success"].nunique() < 2 or df["scoped"].nunique() < 2:
        return {"model_note": "skipped: no variation in the outcome or the interface"}
    model = BinomialBayesMixedGLM.from_formula(
        "success ~ scoped + second", {"participant": "0 + C(participant)", "set_id": "0 + C(set_id)"}, df
    )
    fit = model.fit_vb()
    i = list(model.exog_names).index("scoped")
    m, sd = float(fit.fe_mean[i]), float(fit.fe_sd[i])
    return {
        "odds_ratio": round(math.exp(m), 4),
        "or_ci_low": round(math.exp(m - 1.96 * sd), 4),
        "or_ci_high": round(math.exp(m + 1.96 * sd), 4),
        "model_note": "BinomialBayesMixedGLM (variational Bayes, approximate interval, likely too narrow): "
        "success ~ interface + period + (1|participant) + (1|set)",
    }


SWAPPED_CELLS = {"2", "4"}  # the second half of the sets goes with the first interface (study.py CELLS)


def pair_totals(people: list[str], diffs: list[float], sets: list[dict]) -> list[float]:
    """The units of the primary test. Cells are drawn in random blocks of four, so inside a block the two participants
    with the same half of the sets first (cells 1 and 3, or 2 and 4) differ only in interface order: their differences
    are summed, and flipping a pair's sign swaps their orders. A completer whose partner dropped out is their pair's
    total alone (review with Astra). Sessions without a block are pilots and are not analysed."""
    unit = {s["participant"]: (s["block"], s["cell"] in SWAPPED_CELLS) for s in sets}
    totals: dict = defaultdict(float)
    for p, d in zip(people, diffs, strict=True):
        totals[unit[p]] += d
    return list(totals.values())


def analyse(name: str, sets: list[dict]) -> dict:
    rates: dict[tuple[str, str], list[bool]] = defaultdict(list)
    for s in sets:
        rates[(s["participant"], s["interface"])].append(s["set_success"])
    people = sorted({p for p, _ in rates if (p, ML) in rates and (p, SM) in rates})
    diffs = [mean(rates[(p, SM)]) - mean(rates[(p, ML)]) for p in people]
    row = {"analysis": name, "n_participants": len(people), "n_sets": len(sets)}
    if diffs:
        low, high = bootstrap_ci(diffs)
        row.update(
            {
                "success_memory_list": round(mean(mean(rates[(p, ML)]) for p in people), 4),
                "success_scoped_memory": round(mean(mean(rates[(p, SM)]) for p in people), 4),
                "rate_difference": round(mean(diffs), 4),
                "rate_ci_low": round(low, 4),
                "rate_ci_high": round(high, 4),
                "permutation_p": round(sign_flip_p(diffs), 4),
                "pair_permutation_p": round(sign_flip_p(pair_totals(people, diffs, sets)), 4),
            }
        )
    return {**row, **mixed_model(sets)}


def analyse_between(name: str, sets: list[dict]) -> dict:
    """Period 1 only (sensitivity 5): each participant saw one interface, so the groups are compared, not pairs."""
    rates: dict[str, dict[str, list[bool]]] = {ML: defaultdict(list), SM: defaultdict(list)}
    for s in sets:
        rates[s["interface"]][s["participant"]].append(s["set_success"])
    groups = {i: [mean(v) for v in rates[i].values()] for i in (ML, SM)}
    row = {"analysis": name, "n_participants": sum(map(len, groups.values())), "n_sets": len(sets)}
    if all(groups.values()):
        rng = random.Random(0)
        boot = sorted(mean(rng.choices(groups[SM], k=len(groups[SM]))) - mean(rng.choices(groups[ML], k=len(groups[ML])))
                      for _ in range(10000))  # fmt: skip
        row.update({
            "success_memory_list": round(mean(groups[ML]), 4),
            "success_scoped_memory": round(mean(groups[SM]), 4),
            "rate_difference": round(mean(groups[SM]) - mean(groups[ML]), 4),
            "rate_ci_low": round(boot[250], 4),
            "rate_ci_high": round(boot[9749], 4),
        })  # fmt: skip
    return row


def descriptives(people: list[dict], t: dict[str, list[Row]], alpha: bool = True) -> list[dict]:
    out = []
    for measure in DESCRIPTIVE:
        for iface in (ML, SM):
            values = [number(r[measure]) for r in people if r["interface"] == iface]
            values = [v for v in values if v is not None]
            if values:
                out.append(
                    {
                        "measure": measure,
                        "interface": iface,
                        "n": len(values),
                        "mean": round(mean(values), 4),
                        "sd": round(pstdev(values), 4),
                    }
                )
    if not alpha:
        return out
    comfort = [[float(p[f"comfort_{i}"]) for i in (1, 2, 3)] for p in t["post_interface.csv"]]
    out.append(
        {
            "measure": "cronbach_alpha_comfort",
            "interface": "both",
            "n": len(comfort),
            "mean": cronbach_alpha(comfort),
            "sd": "",
        }
    )
    return out


def by_cell(sets: list[dict], key: str = "cell") -> list[dict]:
    """set_success per interface for each counterbalancing cell (or each task set, with key="set_id")."""
    groups: dict[tuple, list[bool]] = defaultdict(list)
    for s in sets:
        groups[(s[key], s["interface"])].append(s["set_success"])
    return [
        {key: c, "interface": i, "n_sets": len(v), "set_success": round(mean(v), 4)}
        for (c, i), v in sorted(groups.items())
    ]


def plot_by_cell(rows: list[dict], path: Path) -> str:
    """One plot of set_success for the four counterbalancing cells; no test of order effects."""
    try:
        import matplotlib

        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
    except ImportError:
        return "plot skipped: install matplotlib"
    cells = sorted({r["cell"] for r in rows})
    fig, ax = plt.subplots(figsize=(5, 3))
    for k, (iface, color) in enumerate(((ML, "#79706E"), (SM, "#4E79A7"))):
        values = [
            next((r["set_success"] for r in rows if r["cell"] == c and r["interface"] == iface), 0) for c in cells
        ]
        ax.bar(
            [i + (k - 0.5) * 0.38 for i in range(len(cells))],
            values,
            width=0.38,
            color=color,
            label=iface.replace("_", " ").title(),
        )
    ax.set_xticks(range(len(cells)), [f"Cell {c}" for c in cells])
    ax.set_ylim(0, 1)
    ax.set_ylabel("Set success")
    ax.legend(frameon=False)
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()
    fig.savefig(path, dpi=200)
    plt.close(fig)
    return f"plot -> {path}"


def write(path: Path, rows: list[dict], columns: list[str]) -> None:
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("source", type=Path, help="export zip, or a folder with its CSV files")
    parser.add_argument("--out-dir", type=Path, default=Path("."))
    parser.add_argument("--pretest", type=Path, help="pretest_results.csv: also analyse only the sets it kept")
    parser.add_argument("--comparison-only", action="store_true",
                        help="allow a raw export with no judge column (the app's comparison as outcome; not primary)")
    args = parser.parse_args()
    t = analysed(read_tables(args.source))
    if outcome_column(t) != "target_applied_first_answer" and not args.comparison_only:
        sys.exit("No judge verdicts (target_applied_first_answer): score the export first (score.py), or pass "
                 "--comparison-only for a non-primary look at the app's comparison.")
    sets = set_rows(t)
    people = participant_rows(t, sets)
    out = args.out_dir
    out.mkdir(parents=True, exist_ok=True)
    write(out / "set_success.csv", sets, SET_COLUMNS)
    write(out / "metrics_by_participant.csv", people, PARTICIPANT_COLUMNS)
    # Primary: all sets. Secondary: sets whose conflict answer misapplied the memory (earlier repairs in the same
    # interface can change that answer, so the filter is not neutral between interfaces; second review, Nov 27).
    misfired = [s for s in sets if s["conflict_misfired"] is True]
    understood = [s for s in sets if s["comprehension_ok"]]  # sensitivity 1 drops people from the primary analysis
    results = [
        analyse("all_sets", sets),
        analyse("misfired_sets", misfired),
        analyse("sensitivity_comprehension", understood),
        analyse_between("period_1_only", [s for s in sets if s["period"] == 1]),
        # The three sets whose reason a memory does not fit is never visible in a request (STRESS_TESTS.md).
        analyse("without_hidden_reason_sets", [s for s in sets if s["set_id"] not in HIDDEN_REASON_SETS]),
    ]
    if args.pretest:
        # utf-8-sig and TRUE: the file may have been opened and saved in Excel
        rows = csv.DictReader(args.pretest.open(encoding="utf-8-sig"))
        kept = {r["set_id"] for r in rows if r["kept"].strip().lower() == "true"}
        results.append(analyse("pretest_kept_sets", [s for s in sets if s["set_id"] in kept]))
    if outcome_column(t) == "target_applied_first_answer":
        results.append(analyse("judge_pass2", set_rows(t, "target_applied_again")))
        results.append(analyse("comparison_outcome", set_rows(t, "target_effect_first_answer")))
    write(out / "results.csv", results, RESULT_COLUMNS)
    write(out / "descriptives.csv", descriptives(people, t), ["measure", "interface", "n", "mean", "sd"])
    # Everything split by answered_as: comfort and willingness mean less for an invented person (plan).
    write(out / "descriptives_by_answered_as.csv",
          [{"answered_as": a, **r} for a in sorted({p["answered_as"] for p in people})
           for r in descriptives([p for p in people if p["answered_as"] == a], t, alpha=False)],
          ["answered_as", "measure", "interface", "n", "mean", "sd"])  # fmt: skip
    write(out / "card_choices.csv", card_choices(t), ["interface", "choice", "n"])
    write(out / "preference_counts.csv", preference(t), ["preferred_interface", "n"])
    write(out / "success_by_target_rule.csv", success_by_target_rule(t, sets), ["target_rule", "n_sets", "set_success"])
    cells = by_cell(sets)
    write(out / "set_success_by_cell.csv", cells, ["cell", "interface", "n_sets", "set_success"])
    print(plot_by_cell(cells, out / "set_success_by_cell.png"), file=sys.stderr)
    # Learning across periods may differ by interface; the model has period as an additive term only. Period 1 alone
    # is a between-subjects comparison with no carry-over.
    # The secondary analysis's eligible sets: misfire rate and count by interface and period (plan, Primary analysis).
    groups = defaultdict(list)
    for s in sets:
        if s["conflict_misfired"] is not None:
            groups[(s["interface"], s["period"])].append(s["conflict_misfired"])
    write(out / "misfire_by_period.csv", [{"interface": i, "period": per, "n_sets": len(v), "n_misfired": sum(v),
                                           "misfire_rate": round(mean(v), 4)} for (i, per), v in sorted(groups.items())],
          ["interface", "period", "n_sets", "n_misfired", "misfire_rate"])  # fmt: skip
    write(out / "set_success_by_period.csv", by_cell(sets, "period"), ["period", "interface", "n_sets", "set_success"])
    # Sets differ in difficulty, and each is seen by few participants: descriptive only (the model has set as random).
    write(out / "set_success_by_set.csv", by_cell(sets, "set_id"), ["set_id", "interface", "n_sets", "set_success"])
    for r in results:
        print({k: v for k, v in r.items() if v not in ("", None)}, file=sys.stderr)


if __name__ == "__main__":
    main()
