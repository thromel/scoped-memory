"""Run: python3 analysis/test_effect_agreement.py (or with pytest)."""

from effect_agreement import agreement, cohen_kappa


def test_kappa() -> None:
    assert cohen_kappa([True, False, True, False], [True, False, True, False]) == 1.0
    assert cohen_kappa([True, True, False, False], [True, False, True, False]) == 0.0


def test_agreement_reads_the_sheet_and_key() -> None:
    sheet = [{"pair_id": p, "applies_memory": a} for p, a in (("p1", "yes"), ("p2", "no"), ("p3", "yes"), ("p4", ""))]
    key = [{"pair_id": p, "judge_applied": j} for p, j in (("p1", "True"), ("p2", "False"), ("p3", "False"),
                                                           ("p4", "True"))]  # fmt: skip
    out = agreement(sheet, key)
    assert (out["answers_rated"], out["agreement"], out["judge_says_yes"], out["people_say_yes"]) == (
        3, 0.6667, 1, 2)  # fmt: skip


if __name__ == "__main__":
    test_kappa()
    test_agreement_reads_the_sheet_and_key()
    print("ok")


def test_blank_judge_verdicts_are_missing_and_one_label_has_no_kappa():
    from effect_agreement import agreement

    sheet = [{"pair_id": str(i), "applies_memory": "no"} for i in range(4)]
    out = agreement(sheet, [{"pair_id": str(i), "judge_applied": ""} for i in range(4)])
    assert out["answers_rated"] == 0 and out["cohen_kappa"] is None
    out = agreement(sheet, [{"pair_id": str(i), "judge_applied": "False"} for i in range(4)])
    assert out["agreement"] == 1 and out["cohen_kappa"] is None


def test_excel_style_values_and_the_study_and_effect_line_checks():
    from effect_agreement import agreement, effect_line_agreement, study_agreement

    # Excel saves the key's True/False as TRUE/FALSE
    out = agreement([{"pair_id": "1", "applies_memory": "Yes"}], [{"pair_id": "1", "judge_applied": "TRUE"}])
    assert out["answers_rated"] == 1 and out["agreement"] == 1
    sheet = [{"item": "J001", "applies_memory": "y"}, {"item": "J002", "applies_memory": "N"},
             {"item": "J003", "applies_memory": ""}]  # fmt: skip  # J003 not labelled: missing
    key = [{"item": f"J00{i}", "participant": "P", "task_id": f"t{i}"} for i in (1, 2, 3)]
    tasks = [{"participant": "P", "task_id": f"t{i}", "target_applied_first_answer": v}
             for i, v in ((1, "True"), (2, "True"), (3, "False"))]  # fmt: skip
    assert study_agreement(sheet, key, tasks)["answers_rated"] == 2
    sample = [
        {"effect_line": "x", "rater1_meaningful": "yes", "rater2_meaningful": "TRUE"},
        {"effect_line": "no_meaningful_change", "rater1_meaningful": "no", "rater2_meaningful": ""},
    ]
    out = effect_line_agreement(sample)
    assert out["raters"]["answers_rated"] == 1 and out["rater1_vs_app"]["agreement"] == 1
