"""Run: python3 analysis/test_effect_agreement.py (or with pytest)."""

from effect_agreement import agreement, cohen_kappa


def test_kappa() -> None:
    assert cohen_kappa([True, False, True, False], [True, False, True, False]) == 1.0
    assert cohen_kappa([True, True, False, False], [True, False, True, False]) == 0.0


def test_agreement_reads_the_sheet_and_key() -> None:
    sheet = [
        {"pair_id": "p1", "changed_recommendation": "yes", "effect_line_correct": "yes"},
        {"pair_id": "p2", "changed_recommendation": "no", "effect_line_correct": ""},
        {"pair_id": "p3", "changed_recommendation": "yes", "effect_line_correct": "no"},
        {"pair_id": "p4", "changed_recommendation": "", "effect_line_correct": ""},
    ]
    key = [
        {"pair_id": p, "step_meaningful": m}
        for p, m in (("p1", "True"), ("p2", "False"), ("p3", "False"), ("p4", "True"))
    ]
    out = agreement(sheet, key)
    assert (out["pairs_rated"], out["agreement"], out["effect_lines_rated"], out["effect_lines_correct"]) == (
        3,
        0.6667,
        1,
        1.0,
    )


if __name__ == "__main__":
    test_kappa()
    test_agreement_reads_the_sheet_and_key()
    print("ok")
