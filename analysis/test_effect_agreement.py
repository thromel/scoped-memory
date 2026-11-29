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
    assert (out["answers_rated"], out["agreement"], out["judge_says_applied"], out["people_say_applied"]) == (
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
