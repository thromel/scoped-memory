"""Unit tests for compute_metrics.py on synthetic participants whose values are worked out by hand.
Run: python3 analysis/test_compute_metrics.py  (or with pytest)

P1 used Memory List (ML) first, P2 used Scoped Memory (SM) first. P1 has sets a, b on ML (b excluded by its
agreement check) and c, d on SM; P2 has e on ML and f on SM."""

from __future__ import annotations

from compute_metrics import ML, SM, bootstrap_ci, compare, compute, cronbach_alpha, wilcoxon


def task(p, iface, set_id, role, given, fit="4", ms="1000"):
    return {"participant": p, "interface": iface, "set_id": set_id, "task_id": f"{set_id}:{role}", "task_role": role,
            "target_given_first_answer": str(given), "fit_rating": fit, "time_on_task_ms": ms}  # fmt: skip


def three(p, iface, set_id, conflict, later, should, fit="4"):
    return [task(p, iface, set_id, "conflict", conflict, fit), task(p, iface, set_id, "later", later, fit),
            task(p, iface, set_id, "should_apply", should, fit)]  # fmt: skip


def included(p, iface, set_id, ok=True):
    return {"participant": p, "interface": iface, "set_id": set_id, "included": str(ok)}


def action(p, task_id, name, memory="", details=""):
    return {"participant": p, "task_id": task_id, "action": name, "memory_id": memory, "details": details}


def decision(p, iface, d):
    return {"participant": p, "interface": iface, "decision": d}


def post(p, iface, comfort, items=(4, 4, 4)):
    return {"participant": p, "interface": iface, "comfort_mean": comfort, "willingness": "4", "tlx_mean": "30.0",
            **{f"comfort_{i}": v for i, v in enumerate(items, 1)}}  # fmt: skip


TABLES = {
    "participants.csv": [{"participant": "P1", "first_interface": ML}, {"participant": "P2", "first_interface": SM}],
    "tasks.csv": [
        *three("P1", ML, "a", True, True, True, fit="6"),
        *three("P1", ML, "b", True, False, False, fit="2"),  # excluded: its later task is not counted
        *three("P1", SM, "c", True, False, True),
        *three("P1", SM, "d", True, True, False),
        *three("P2", ML, "e", True, True, True),
        *three("P2", SM, "f", True, False, True),
    ],
    "sets.csv": [
        included("P1", ML, "a"),
        included("P1", ML, "b", ok=False),
        included("P1", SM, "c"),
        included("P1", SM, "d"),
        included("P2", ML, "e"),
        included("P2", SM, "f"),
    ],
    "actions.csv": [
        action("P1", "c:conflict", "switch_off", "m01"),
        action("P1", "d:conflict", "fix_choice", "m02", "its_right"),  # keeping it is not a correction
        action("P1", "d:later", "followup_message"),  # not a conflict task
        action("P2", "f:conflict", "rule_saved", "m03"),
        action("P2", "f:conflict", "followup_message"),
    ],
    "rules.csv": [
        {"participant": "P1", "interface": SM, "matched_later_task": "True"},
        {"participant": "P1", "interface": SM, "matched_later_task": ""},  # saved after its later task
    ],
    "memory_decisions.csv": [
        decision("P1", SM, "keep"),
        decision("P1", SM, "keep_with_rules"),
        decision("P1", SM, "delete"),
        decision("P1", SM, "deleted_during_tasks"),
        decision("P1", ML, "keep"),
        decision("P1", ML, "delete"),
    ],
    "post_interface.csv": [
        post("P1", ML, "4.0", (3, 4, 5)),
        post("P1", SM, "6.0", (5, 6, 7)),
        post("P2", ML, "5.0", (4, 5, 6)),
        post("P2", SM, "5.0", (4, 5, 6)),
    ],
}


def rows():
    return {(r["participant"], r["interface"]): r for r in compute(TABLES)}


def test_later_misapplication_and_help_kept() -> None:
    r = rows()
    assert (r[("P1", ML)]["later_misapplication"], r[("P1", ML)]["later_n"]) == (1.0, 1)  # set b excluded
    assert (r[("P1", SM)]["later_misapplication"], r[("P1", SM)]["help_kept"]) == (0.5, 0.5)
    assert (r[("P2", ML)]["later_misapplication"], r[("P2", SM)]["later_misapplication"]) == (1.0, 0.0)
    assert r[("P1", ML)]["included_sets"] == 1


def test_corrections_rules_and_decisions() -> None:
    r = rows()
    sm = r[("P1", SM)]
    assert (sm["correction_any"], sm["n_switch_off"], sm["n_fix_choice"], sm["n_followup_message"]) == (0.5, 1, 0, 0)
    assert (r[("P2", SM)]["correction_any"], r[("P2", SM)]["n_rule_saved"]) == (1.0, 1)
    assert (sm["rules_saved"], sm["rules_matched_later"]) == (2, 1.0)
    assert (sm["deleted_share"], sm["kept_with_rules"]) == (0.5, 0.25)
    assert (r[("P1", ML)]["deleted_share"], r[("P1", ML)]["kept_with_rules"]) == (0.5, "")


def test_ratings_and_time() -> None:
    r = rows()
    assert (r[("P1", ML)]["fit_mean"], r[("P1", ML)]["time_per_task_ms"], r[("P1", SM)]["comfort_mean"]) == (
        4,
        1000,
        "6.0",
    )


def test_paired_comparison() -> None:
    later = next(c for c in compare(list(rows().values())) if c["measure"] == "later_misapplication")
    assert (later["n_pairs"], later["mean_memory_list"], later["mean_scoped_memory"]) == (2, 1.0, 0.25)
    assert (later["mean_difference"], later["wilcoxon_w_plus"], later["p_value"], later["rank_biserial"]) == (
        -0.75, 0.0, 0.5, -1.0)  # fmt: skip
    assert (later["difference_memory_list_first"], later["difference_scoped_memory_first"]) == (-0.5, -1.0)
    assert later["ci_low"] <= -0.75 <= later["ci_high"]


def test_statistics() -> None:
    assert wilcoxon([1, 2, 3, 4, 5]) == (15, 0.0625, 1.0)
    assert wilcoxon([0, 0]) == (0.0, 1.0, 0.0)
    w, p, _ = wilcoxon([1, -2, 3, -4, 5, 6])
    assert (w, round(p, 4)) == (15, 0.4375)
    low, high = bootstrap_ci([1.0, 2.0, 3.0])
    assert 1.0 <= low <= 2.0 <= high <= 3.0
    assert cronbach_alpha([[1, 2, 3], [2, 3, 4], [3, 4, 5]]) == 1.0
    assert cronbach_alpha([[1, 1, 1]]) == ""


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok", name)
