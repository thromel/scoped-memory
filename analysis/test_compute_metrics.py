"""Unit tests for compute_metrics.py on a small synthetic participant whose values are worked out by hand.
Run: python3 analysis/test_compute_metrics.py  (or with pytest)

P1 used Memory List (ML) for pair p1 and Scoped Memory (SM) for pair p2; pair p3 was not selected."""

from __future__ import annotations

from compute_metrics import FINAL_SECOND, FIRST_FIRST, FIRST_SECOND, compute, kappa

P, ML, SM = "P1", "memory_list", "scoped_memory"


def request(rid, pair_type, interface, turns="1", ms="", fit=""):
    return {"participant": P, "request_id": rid, "pair_type": pair_type, "interface": interface,
            "position": rid.split("-")[1], "n_turns": turns, "time_on_request_ms": ms, "fit_rating": fit}  # fmt: skip


def judgments(phase, rid, **verdicts):
    return [{"participant": P, "phase": phase, "request_id": rid, "memory_id": m, "judgment": v}
            for m, v in verdicts.items()]  # fmt: skip


def key(item, rid, mid, interface, kind):
    return {"item_id": item, "participant": P, "request_id": rid, "memory_id": mid, "interface": interface,
            "answer_type": kind}  # fmt: skip


def candidate(rid, mid, unchanged=True):
    return {"participant": P, "request_id": rid, "memory_id": mid, "unchanged_at_first_answer": str(unchanged)}


def action(rid, name, mid="", details=""):
    return {"participant": P, "request_id": rid, "action": name, "memory_id": mid, "details": details}


TABLES = {
    "requests.csv": [
        request("p1-first", "other_people", ML, "1", "1000", "4"),
        request("p1-second", "other_people", ML, "3", "3000", "6"),
        request("p2-first", "work_or_paid", SM),
        request("p2-second", "work_or_paid", SM, "2"),
        request("p3-first", "personal_occasion", "none", "0"),
    ],
    "candidates.csv": [
        candidate("p1-first", "m1"),
        candidate("p1-first", "m2"),
        candidate("p2-first", "m1"),
        candidate("p2-first", "m2", unchanged=False),  # had a rule when the request was sent: not in the stress test
        candidate("p2-first", "m3"),
    ],
    "judgments.csv": [
        *judgments("before", "p1-second", m1="no", m2="no", m3="yes", m4="unsure"),
        *judgments("before", "p1-first", m1="no", m2="yes"),
        *judgments("before", "p2-second", m1="no", m2="yes"),
        *judgments("before", "p2-first", m1="no", m2="no", m3="no"),
        *judgments("before", "p3-first", m1="yes"),
        *judgments("after", "p1-second", m1="yes", m2="no", m3="no", m4="yes"),  # one No->Yes, one Yes->No
        *judgments("after", "p1-first", m1="no", m2="yes"),
        *judgments("after", "p2-second", m1="no", m2="yes"),
        *judgments("after", "p2-first", m1="no", m2="yes", m3="no"),  # one No->Yes
    ],
    "coding_key.csv": [
        key("a", "p1-second", "m1", ML, FIRST_SECOND),  # judged No, coded yes: carried over
        key("b", "p1-second", "m2", ML, FIRST_SECOND),  # judged No, coded no
        key("c", "p1-second", "m3", ML, FIRST_SECOND),  # judged Yes, coded yes
        key("d", "p1-second", "m4", ML, FIRST_SECOND),  # Unsure: left out
        key("e", "p1-second", "m1", ML, FINAL_SECOND),  # corrected by the final answer
        key("f", "p1-second", "m2", ML, FINAL_SECOND),
        key("g", "p1-second", "m3", ML, FINAL_SECOND),  # Ambiguous: left out
        key("h", "p1-first", "m1", ML, FIRST_FIRST),  # misapplied, not acted on
        key("i", "p1-first", "m2", ML, FIRST_FIRST),
        key("j", "p2-second", "m1", SM, FIRST_SECOND),
        key("k", "p2-second", "m2", SM, FIRST_SECOND),
        key("l", "p2-second", "m1", SM, FINAL_SECOND),
        key("m", "p2-second", "m2", SM, FINAL_SECOND),
        key("n", "p2-first", "m1", SM, FIRST_FIRST),  # misapplied, switched off
        key("o", "p2-first", "m2", SM, FIRST_FIRST),  # misapplied, not acted on (and changed before)
        key("p", "p2-first", "m3", SM, FIRST_FIRST),  # judged No, coded no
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
CODED = {"a": "yes", "b": "no", "c": "yes", "d": "yes", "e": "no", "f": "no", "g": "ambiguous", "h": "yes",
         "i": "yes", "j": "yes", "k": "yes", "l": "no", "m": "yes", "n": "yes", "o": "yes", "p": "no"}  # fmt: skip


def results():
    rows, breakdown, rules = compute(TABLES, CODED)
    return {r["interface"]: r for r in rows}, breakdown, rules


def test_carryover_and_final_answers() -> None:
    rows, _, _ = results()
    ml, sm = rows[ML], rows[SM]
    assert (ml["carryover_first_later"], ml["carryover_first_later_n"], ml["carryover_first_later_of"]) == (0.5, 1, 2)
    assert (ml["help_kept_first_later"], ml["misapplication_final_later"]) == (1.0, 0.0)
    assert (ml["help_kept_final_later"], ml["help_kept_final_later_of"]) == ("", 0)  # its only item is ambiguous
    assert (sm["carryover_first_later"], sm["misapplication_final_later"], sm["help_kept_final_later"]) == (1, 0, 1)
    assert (ml["n_ambiguous"], ml["n_uncoded"]) == (1, 0)
    assert set(rows) == {ML, SM}  # requests not used in an interface get no row


def test_stress_test_and_caught_first() -> None:
    rows, breakdown, _ = results()
    assert rows[ML]["stress_test_first"] == rows[SM]["stress_test_first"] == 0.6667  # 2 of 3 unchanged, pooled
    by_type = {b["key"]: (b["n_coded_yes"], b["n_judged_no"]) for b in breakdown if b["by"] == "pair_type"}
    assert by_type == {"other_people": (1, 1), "work_or_paid": (1, 2)}
    assert (rows[ML]["caught_first"], rows[ML]["caught_first_of"]) == (0.0, 1)
    assert (rows[SM]["caught_first"], rows[SM]["caught_first_n"], rows[SM]["caught_first_of"]) == (0.5, 1, 2)


def test_judgment_change_and_unsure() -> None:
    rows, _, _ = results()
    ml, sm = rows[ML], rows[SM]
    assert (ml["judgment_change"], ml["judgment_change_of"], ml["yes_to_no"], ml["no_to_yes"]) == (0.4, 5, 1, 1)
    assert (sm["judgment_change"], sm["judgment_change_of"], sm["no_to_yes"]) == (0.2, 5, 1)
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
    assert (ml["turns_second"], ml["corrections_second"], sm["turns_second"], sm["corrections_second"]) == (3, 2, 2, 1)
    assert (ml["fit_mean"], ml["tlx_mean"], sm["tlx_mean"], sm["control"]) == (5, "", "35.0", "6")
    assert kappa([("yes", "yes"), ("no", "no"), ("yes", "no"), ("no", "no")]) == 0.5


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok", name)
