"""Unit tests for compute_metrics.py on synthetic participants whose values are worked out by hand.
Run: python3 analysis/test_compute_metrics.py  (or with pytest)

P1 used Memory List (ML) first (cell 1), P2 used Scoped Memory (SM) first (cell 3).
P1 ML: set a fails (later effect), set b succeeds -> 0.5. P1 SM: c succeeds, d fails (help lost) -> 0.5.
P2 ML: e fails -> 0. P2 SM: f succeeds -> 1. P1's label check disagrees on set a."""

from __future__ import annotations

from compute_metrics import (
    ML,
    SM,
    analyse,
    bootstrap_ci,
    by_cell,
    cronbach_alpha,
    participant_rows,
    set_rows,
    sign_flip_p,
)


def task(p, iface, period, set_id, role, effect, fit="4", ms="1000"):
    return {
        "participant": p,
        "interface": iface,
        "period": str(period),
        "set_id": set_id,
        "task_role": role,
        "target_effect_first_answer": str(effect),
        "fit_rating": fit,
        "time_on_task_ms": ms,
    }


def three(p, iface, period, set_id, later, should):
    return [
        task(p, iface, period, set_id, "conflict", True),
        task(p, iface, period, set_id, "later", later),
        task(p, iface, period, set_id, "should_apply", should),
    ]


def post(p, iface, comfort, items=(4, 4, 4)):
    return {
        "participant": p,
        "interface": iface,
        "comfort_mean": comfort,
        "willingness": "4",
        "tlx_mean": "30.0",
        **{f"comfort_{i}": v for i, v in enumerate(items, 1)},
    }


TABLES = {
    "participants.csv": [{"participant": "P1", "cell": "1"}, {"participant": "P2", "cell": "3"}],
    "tasks.csv": [
        *three("P1", ML, 1, "a", True, True),
        *three("P1", ML, 1, "b", False, True),
        *three("P1", SM, 2, "c", False, True),
        *three("P1", SM, 2, "d", False, False),
        *three("P2", ML, 2, "e", True, True),
        *three("P2", SM, 1, "f", False, True),
    ],
    "label_check.csv": [
        {"participant": "P1", "interface": ML, "set_id": "a", "agrees_with_design": "False"},
        {"participant": "P1", "interface": ML, "set_id": "b", "agrees_with_design": "True"},
    ],
    "memory_decisions.csv": [
        {"participant": "P1", "interface": SM, "decision": d}
        for d in ("keep", "keep_with_rules", "delete", "removed_in_tasks")
    ]
    + [{"participant": "P1", "interface": ML, "decision": d} for d in ("keep", "delete")],
    "post_interface.csv": [
        post("P1", ML, "4.0", (3, 4, 5)),
        post("P1", SM, "6.0", (5, 6, 7)),
        post("P2", ML, "5.0", (4, 5, 6)),
        post("P2", SM, "5.0", (4, 5, 6)),
    ],
}


def test_set_success_and_its_parts() -> None:
    sets = {(s["participant"], s["set_id"]): s for s in set_rows(TABLES)}
    assert [sets[("P1", k)]["set_success"] for k in "abcd"] == [False, True, True, False]
    assert (sets[("P1", "a")]["labels_agree"], sets[("P1", "b")]["labels_agree"]) == (False, True)
    rows = {(r["participant"], r["interface"]): r for r in participant_rows(TABLES, set_rows(TABLES))}
    assert (rows[("P1", ML)]["set_success"], rows[("P1", ML)]["later_effect"], rows[("P1", ML)]["help_kept"]) == (
        0.5,
        0.5,
        1.0,
    )
    assert (rows[("P1", SM)]["help_kept"], rows[("P2", SM)]["set_success"], rows[("P2", ML)]["period"]) == (0.5, 1.0, 2)
    assert (rows[("P1", SM)]["removed_share"], rows[("P1", SM)]["kept_with_rules"]) == (0.5, 0.25)
    assert rows[("P1", ML)]["kept_with_rules"] == ""


def test_judge_verdict_is_the_outcome_when_scored() -> None:
    # The judge says set a's later answer did not apply the target: set a now succeeds.
    tasks = [{**x, "target_applied_first_answer": x["target_effect_first_answer"]} for x in TABLES["tasks.csv"]]
    next(x for x in tasks if (x["participant"], x["set_id"], x["task_role"]) == ("P1", "a", "later"))[
        "target_applied_first_answer"
    ] = "False"
    sets = {(s["participant"], s["set_id"]): s for s in set_rows({**TABLES, "tasks.csv": tasks})}
    assert sets[("P1", "a")]["set_success"] is True
    assert {(s["participant"], s["set_id"]): s for s in set_rows(TABLES)}[("P1", "a")]["set_success"] is False


def test_paired_analysis_and_sensitivity() -> None:
    sets = set_rows(TABLES)
    main = analyse("all_sets", sets)
    assert (main["n_participants"], main["success_memory_list"], main["success_scoped_memory"]) == (2, 0.25, 0.75)
    assert (main["rate_difference"], main["permutation_p"]) == (0.5, 1.0)
    assert main["rate_ci_low"] <= 0.5 <= main["rate_ci_high"]
    sens = analyse("sensitivity", [s for s in sets if s["labels_agree"] is not False])  # None: not labelled
    assert (sens["n_sets"], sens["rate_difference"]) == (5, 0.25)  # set a dropped: P1 ML 1.0, so P1's diff is -0.5


def test_cells() -> None:
    by_set = by_cell(set_rows(TABLES), "set_id")
    assert sum(r["n_sets"] for r in by_set) == len(set_rows(TABLES)) and all("set_id" in r for r in by_set)
    cells = {(r["cell"], r["interface"]): r["set_success"] for r in by_cell(set_rows(TABLES))}
    assert cells == {("1", ML): 0.5, ("1", SM): 0.5, ("3", ML): 0.0, ("3", SM): 1.0}


def test_statistics() -> None:
    assert sign_flip_p([1, 2, 3]) == 0.25  # only all-plus and all-minus reach |mean| = 2
    assert sign_flip_p([0, 0]) == 1.0
    low, high = bootstrap_ci([1.0, 2.0, 3.0])
    assert 1.0 <= low <= 2.0 <= high <= 3.0
    assert cronbach_alpha([[1, 2, 3], [2, 3, 4], [3, 4, 5]]) == 1.0
    assert cronbach_alpha([[1, 1, 1]]) == ""


def test_repair_measures() -> None:
    """P1 ML has two conflict tasks: on one P1 removed the target (m1) and edited another memory (m2); on the other
    P1 only replied in the chat."""
    tasks = [
        {**x, "task_id": f"{x['set_id']}:{x['task_role']}", "target_memory_id": "m1",
         "n_followups": "1" if x["set_id"] == "b" else "0"}
        for x in TABLES["tasks.csv"]
    ]  # fmt: skip
    act = [{"participant": "P1", "task_id": "a:conflict", "action": a, "memory_id": m}
           for a, m in (("memory_delete", "m1"), ("memory_edit", "m2"), ("fix_open", "m1"))]  # fmt: skip
    t = {**TABLES, "tasks.csv": tasks, "actions.csv": act}
    row = {(r["participant"], r["interface"]): r for r in participant_rows(t, set_rows(t))}[("P1", ML)]
    assert (row["memory_repair"], row["chat_only_repair"], row["fix_on_target"]) == (0.5, 0.5, 0.5)
    assert participant_rows(TABLES, set_rows(TABLES))[0]["memory_repair"] == ""  # no actions table: left empty


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok", name)


def test_sign_flip_is_exact_for_small_samples_and_sampled_above() -> None:
    from compute_metrics import sign_flip_p

    assert sign_flip_p([1.0, 1.0, 1.0]) == 0.25  # 2 of 8 patterns are as extreme
    big = [0.25] * 30  # 2^30 patterns: sampled; the observed all-positive pattern is rare
    assert sign_flip_p(big, reps=2000) < 0.01


def test_misfire_flag_follows_the_conflict_answer() -> None:
    """Sets whose conflict answer did not apply the target are flagged (the primary analysis leaves them out)."""
    t = {**TABLES, "tasks.csv": [{**x, "target_effect_first_answer": "False"}
                                 if (x["participant"], x["set_id"], x["task_role"]) == ("P1", "a", "conflict") else x
                                 for x in TABLES["tasks.csv"]]}  # fmt: skip
    sets = {(s["participant"], s["set_id"]): s for s in set_rows(t)}
    assert (sets[("P1", "a")]["conflict_misfired"], sets[("P1", "b")]["conflict_misfired"]) == (False, True)


def test_only_finished_sessions_of_the_analysed_version_count():
    from compute_metrics import UI_VERSION, analysed

    t = {
        "participants.csv": [
            {"participant": p, "ui_version": v, "sets_per_interface": n, "block": b}
            for p, v, n, b in [
                ("A", UI_VERSION, "4", "1"),
                ("B", "older", "4", "1"),
                ("C", UI_VERSION, "2", "1"),
                ("D", UI_VERSION, "4", "1"),
                ("E", UI_VERSION, "4", ""),
            ]  # E: a pilot, cell by hand
        ],
        "post_interface.csv": [
            {"participant": p, "interface": i} for p in "ABCE" for i in ("memory_list", "scoped_memory")
        ]
        + [{"participant": "D", "interface": "memory_list"}],  # D left during the second interface
        "tasks.csv": [{"participant": p} for p in "ABCDE"],
    }
    assert [r["participant"] for r in analysed(t)["tasks.csv"]] == ["A"]


def test_period_one_compares_groups():
    from compute_metrics import analyse_between

    sets = [{"participant": "A", "interface": "memory_list", "set_success": False},
            {"participant": "B", "interface": "scoped_memory", "set_success": True}]  # fmt: skip
    row = analyse_between("period_1_only", sets)
    assert row["n_participants"] == 2 and row["rate_difference"] == 1


def test_pairs_inside_a_block_are_one_unit():
    from compute_metrics import pair_totals

    sets = [
        {"participant": "A", "block": "1", "cell": "1"},
        {"participant": "B", "block": "1", "cell": "3"},  # same half first as A: A and B are one pair
        {"participant": "C", "block": "1", "cell": "2"},  # partner dropped out: C alone
        {"participant": "D", "block": "2", "cell": "1"},  # another block
    ]
    assert sorted(pair_totals(["A", "B", "C", "D"], [0.5, -0.25, 1.0, 0.75], sets)) == [0.25, 0.75, 1.0]


def test_unknown_misfire_and_rule_kinds_and_card_use():
    from compute_metrics import card_choices, participant_rows, success_by_target_rule

    tasks = [*three("P", SM, 1, "x", False, True), *three("P", SM, 1, "y", True, True)]
    tasks[0]["target_effect_first_answer"] = ""  # set x's conflict judge call failed
    for x in tasks:
        x["target_memory_id"] = "m_" + x["set_id"]
    t = {"participants.csv": [{"participant": "P", "cell": "3", "answered_as": "myself"}], "tasks.csv": tasks,
         "label_check.csv": [], "memory_decisions.csv": [], "post_interface.csv": [post("P", SM, "5.0", (4, 5, 6))],
         "rules.csv": [{"participant": "P", "interface": SM, "memory_id": "m_x", "suggested_as_written": "True"}],
         "actions.csv": [{"participant": "P", "interface": SM, "task_id": "", "action": a, "memory_id": "",
                          "details": d}  # one click logs both of the last two
                         for a, d in [("fix_open", "line"), ("fix_choice", "not_this_answer"),
                                      ("switch_off", "card")]]}  # fmt: skip
    sets = set_rows(t)
    assert [s["conflict_misfired"] for s in sets] == [None, True]  # unknown, not "did not misfire"
    assert {r["target_rule"]: r["n_sets"] for r in success_by_target_rule(t, sets)} == {"quick": 1, "none": 1}
    person = participant_rows(t, sets)[0]
    assert (person["not_this_answer"], person["fix_opens"], person["leave_memory_on"]) == (1, 1, 6)
    assert card_choices(t) == [{"interface": SM, "choice": "not_this_answer", "n": 1}]
