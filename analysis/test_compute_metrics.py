"""Unit tests for compute_metrics.py on a small synthetic participant whose values are worked out by hand.
Run: python3 analysis/test_compute_metrics.py  (or with pytest)

P1 used Memory List (ML) for pair p1 and Scoped Memory (SM) for pair p2; pair p3 was not selected."""

from __future__ import annotations

from compute_metrics import FINAL, FIRST, compute, kappa

P, ML, SM = "P1", "memory_list", "scoped_memory"


def request(rid, pair_type, interface, turns="1", ms="", fit=""):
    return {"participant": P, "request_id": rid, "pair_type": pair_type, "interface": interface, "n_turns": turns,
            "time_on_request_ms": ms, "fit_rating": fit}  # fmt: skip


def judgments(phase, rid, **verdicts):
    return [{"participant": P, "phase": phase, "request_id": rid, "memory_id": m, "judgment": v}
            for m, v in verdicts.items()]  # fmt: skip


def key(item, rid, mid, interface, kind):
    return {"item_id": item, "participant": P, "request_id": rid, "memory_id": mid, "interface": interface,
            "answer_type": kind}  # fmt: skip


def action(rid, name, mid="", details=""):
    return {"participant": P, "request_id": rid, "action": name, "memory_id": mid, "details": details}


TABLES = {
    "requests.csv": [
        request("p1-first", "other_people", ML, "1", "1000", "4"),
        request("p1-second", "other_people", ML, "3", "3000", "6"),
        request("p2-first", "work_or_paid", SM),
        request("p2-second", "work_or_paid", SM),
        request("p3-first", "personal_occasion", "none", "0"),
    ],
    "judgments.csv": [
        *judgments("before", "p1-second", m1="no", m2="no", m3="yes", m4="unsure"),
        *judgments("before", "p1-first", m1="no", m2="yes"),
        *judgments("before", "p2-second", m1="no", m2="yes"),
        *judgments("before", "p2-first", m1="no", m2="no"),
        *judgments("before", "p3-first", m1="yes"),
        *judgments("after", "p1-second", m1="yes", m2="no", m3="no", m4="yes"),  # one No->Yes, one Yes->No
        *judgments("after", "p1-first", m1="no", m2="yes"),
        *judgments("after", "p2-second", m1="no", m2="yes"),
        *judgments("after", "p2-first", m1="no", m2="yes"),  # one No->Yes
    ],
    "coding_key.csv": [
        key("a", "p1-second", "m1", ML, FINAL),  # judged No, reflected
        key("b", "p1-second", "m2", ML, FINAL),  # judged No, not reflected
        key("c", "p1-second", "m3", ML, FINAL),  # judged Yes, reflected
        key("d", "p1-second", "m4", ML, FINAL),  # Unsure: left out
        key("e", "p1-first", "m1", ML, FIRST),  # misapplied, not acted on
        key("f", "p1-first", "m2", ML, FIRST),
        key("g", "p2-second", "m1", SM, FINAL),  # judged No, not reflected
        key("h", "p2-second", "m2", SM, FINAL),  # judged Yes, reflected
        key("i", "p2-first", "m1", SM, FIRST),  # misapplied, switched off
        key("j", "p2-first", "m2", SM, FIRST),  # judged No, not reflected
    ],
    "actions.csv": [
        action("p1-first", "chat_turn", details="turn 1"),
        action("p1-first", "fix_choice", "m1", "its_right"),  # keeping it is not acting on it
        action("p2-first", "chat_turn", details="turn 1"),
        action("p2-first", "switch_off", "m1"),
    ],
    "questionnaire.csv": [{"participant": P, "interface": SM, "tlx_mean": "35.0", "control": "6", "trust": "5"}],
    "rules.csv": [{"participant": P, "interface": SM, "rule_id": "r1", "memory_id": "m1", "rule_text": "Work"}],
    "rule_matches.csv": [
        {"participant": P, "rule_id": "r1", "request_id": "p2-first", "rule_would_block": "yes"},
        {"participant": P, "rule_id": "r1", "request_id": "p2-second", "rule_would_block": "no"},
        {"participant": P, "rule_id": "r1", "request_id": "p3-first", "rule_would_block": "yes"},  # judged Yes
    ],
}
CODED = {"a": "yes", "b": "no", "c": "yes", "d": "yes", "e": "yes", "f": "yes", "g": "no", "h": "yes", "i": "yes",
         "j": "no"}  # fmt: skip


def results():
    rows, breakdown, rules = compute(TABLES, CODED)
    return {r["interface"]: r for r in rows}, breakdown, rules


def test_primary_measure_and_help_kept() -> None:
    rows, _, _ = results()
    ml, sm = rows[ML], rows[SM]
    assert (ml["misapplication_later"], ml["misapplication_later_n"], ml["misapplication_later_of"]) == (0.5, 1, 2)
    assert (ml["help_kept_later"], ml["help_kept_later_of"]) == (1.0, 1)
    assert (sm["misapplication_later"], sm["help_kept_later"]) == (0.0, 1.0)
    assert set(rows) == {ML, SM}  # requests not used in an interface get no row


def test_prevalence_and_caught_first() -> None:
    rows, breakdown, _ = results()
    assert rows[ML]["prevalence_first"] == rows[SM]["prevalence_first"] == 0.6667  # 2 of 3, pooled
    by_type = {b["key"]: (b["n_reflected"], b["n_judged_no"]) for b in breakdown if b["by"] == "pair_type"}
    assert by_type == {"other_people": (1, 1), "work_or_paid": (1, 2)}
    assert (rows[ML]["caught_first"], rows[ML]["caught_first_of"]) == (0.0, 1)
    assert (rows[SM]["caught_first"], rows[SM]["caught_first_n"]) == (1.0, 1)


def test_judgment_change_and_unsure() -> None:
    rows, _, _ = results()
    ml, sm = rows[ML], rows[SM]
    assert (ml["judgment_change"], ml["judgment_change_of"], ml["yes_to_no"], ml["no_to_yes"]) == (0.4, 5, 1, 1)
    assert (sm["judgment_change"], sm["no_to_yes"]) == (0.25, 1)
    assert (ml["n_unsure_before"], ml["n_unsure_after"]) == (1, 0)


def test_rule_accuracy() -> None:
    rows, _, rules = results()
    rule = rules[0]
    assert (rule["too_broad_before"], rule["too_narrow_before"], rule["too_narrow_before_of"]) == (1.0, 0.5, 2)
    assert (rule["too_broad_after"], rule["too_narrow_after"]) == ("", 0.5)  # p3 was not judged after
    assert (rows[SM]["rule_too_broad_before"], rows[SM]["rule_too_narrow_after"]) == (1.0, 0.5)
    assert rows[ML]["rule_too_broad_before"] == ""


def test_effort_ratings_and_kappa() -> None:
    rows, _, _ = results()
    ml, sm = rows[ML], rows[SM]
    assert (ml["turns_per_request"], ml["corrections_per_request"], ml["mean_time_per_request_ms"]) == (2, 1, 2000)
    assert (ml["fit_mean"], ml["tlx_mean"], sm["tlx_mean"], sm["control"]) == (5, "", "35.0", "6")
    assert kappa([("yes", "yes"), ("no", "no"), ("yes", "no"), ("no", "no")]) == 0.5


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok", name)
