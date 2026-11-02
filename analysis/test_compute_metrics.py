"""Unit tests for compute_metrics.py on a small synthetic participant whose values are worked out by hand.
Run: python3 analysis/test_compute_metrics.py  (or with pytest)"""

from __future__ import annotations

import csv
import tempfile
from pathlib import Path

from compute_metrics import compute, read_tables

P = "P1"
SM, ML = "scoped_memory", "memory_list"


def request(interface, rid, position, fit, ms):
    return {"participant": P, "interface": interface, "request_id": rid, "position": position,
            "fit_rating": fit, "time_on_request_ms": ms}  # fmt: skip


def candidate(interface, rid, position, mid, *, used, given_first=True, rule=False, switch=False, removed=False):
    return {"participant": P, "interface": interface, "request_id": rid, "position": position, "memory_id": mid,
            "used": used, "given_first_answer": given_first, "excluded_by_rule": rule, "switched_off": switch,
            "excluded_by_removal_or_edit": removed}  # fmt: skip


def action(interface, rid, name, mid="", details=""):
    return {"participant": P, "interface": interface, "request_id": rid, "action": name, "memory_id": mid,
            "details": details}  # fmt: skip


def judgment(rid, mid, value):
    return {"participant": P, "request_id": rid, "memory_id": mid, "judgment": value}


TABLES = {
    "requests.csv": [
        request(SM, "p1-first", "first", 4, 1000),
        request(SM, "p1-second", "second", 6, 3000),
        request(ML, "p2-first", "first", 5, 2000),
        request(ML, "p2-second", "second", "", ""),  # not rated: left out of the means
    ],
    "candidates.csv": [
        # Scoped Memory, later request: 2 of 4 correct, 1 used wrongly, 1 left out by a rule though wanted.
        candidate(SM, "p1-second", "second", "m1", used=True),
        candidate(SM, "p1-second", "second", "m2", used=True),
        candidate(SM, "p1-second", "second", "m3", used=False, rule=True),
        candidate(SM, "p1-second", "second", "m4", used=False, switch=True),
        # Scoped Memory, first request: m1 and m2 misapplied in the first answer; only m1 was switched off.
        candidate(SM, "p1-first", "first", "m1", used=False, switch=True),
        candidate(SM, "p1-first", "first", "m2", used=True),
        candidate(SM, "p1-first", "first", "m3", used=False, given_first=False),  # never in the first answer
        # Memory List: later request 1 of 2 correct (m2 removed though wanted); first request caught by a reply.
        candidate(ML, "p2-second", "second", "m1", used=True),
        candidate(ML, "p2-second", "second", "m2", used=False, removed=True),
        candidate(ML, "p2-first", "first", "m1", used=True),
    ],
    "actions.csv": [
        action(SM, "p1-first", "chat_turn", details="turn 1"),
        action(SM, "p1-first", "switch_off", "m1"),
        action(SM, "p1-first", "fix_choice", "m2", "its_right"),  # keeping it is not acting on it
        action(SM, "p1-second", "chat_turn", details="turn 1"),
        action(ML, "p2-first", "chat_turn", details="turn 1"),
        action(ML, "p2-first", "chat_turn", details="turn 2"),
        action(ML, "p2-second", "chat_turn", details="turn 1"),
    ],
    "judgments.csv": [
        judgment("p1-second", "m1", "yes"),
        judgment("p1-second", "m2", "no"),
        judgment("p1-second", "m3", "yes"),
        judgment("p1-second", "m4", "no"),
        judgment("p1-first", "m1", "no"),
        judgment("p1-first", "m2", "no"),
        judgment("p1-first", "m3", "no"),
        judgment("p2-second", "m1", "yes"),
        judgment("p2-second", "m2", "yes"),
        judgment("p2-first", "m1", "no"),
    ],
    "identification.csv": [
        {"participant": P, "phase": "pre", "n_correct": 7, "n_total": 10},
        {"participant": P, "phase": "pre", "n_correct": 9, "n_total": 10},
        {"participant": P, "phase": "post", "n_correct": 10, "n_total": 10},
    ],
    "questionnaire.csv": [{"participant": P, "interface": SM, "tlx_mean": "35.0", "control": "6", "trust": "5"}],
}


def write(folder: Path) -> None:
    for name, rows in TABLES.items():
        with (folder / name).open("w", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(rows[0]))
            writer.writeheader()
            writer.writerows(rows)


def metrics() -> dict[str, dict]:
    with tempfile.TemporaryDirectory() as d:
        write(Path(d))
        return {row["interface"]: row for row in compute(read_tables(Path(d)))}


def test_primary_measure_and_errors() -> None:
    sm, ml = metrics()[SM], metrics()[ML]
    assert (sm["correct_use_later"], sm["n_pairs_later"]) == (0.5, 4)
    assert (sm["inappropriate_use_later_n"], sm["inappropriate_use_later_share"]) == (1, 0.25)
    assert (sm["inappropriate_omission_later_n"], sm["omission_by_rule"], sm["omission_by_switch"]) == (1, 1, 0)
    assert (ml["correct_use_later"], ml["omission_by_removal_or_edit"]) == (0.5, 1)


def test_caught_first() -> None:
    sm, ml = metrics()[SM], metrics()[ML]
    assert (sm["caught_first"], sm["caught_first_n"], sm["caught_first_of"]) == (0.5, 1, 2)
    assert ml["caught_first"] == 1.0  # a reply sent after the first answer counts


def test_effort_identification_and_ratings() -> None:
    sm, ml = metrics()[SM], metrics()[ML]
    assert (sm["chat_turns_per_request"], sm["fix_actions_per_request"]) == (1.0, 0.5)
    assert ml["chat_turns_per_request"] == 1.5
    assert (sm["mean_time_per_request_ms"], sm["fit_mean"]) == (2000, 5)
    assert (ml["fit_mean"], ml["mean_time_per_request_ms"]) == (5, 2000)
    assert (sm["identification_pre"], sm["identification_post"]) == (0.8, 1.0)
    assert (sm["tlx_mean"], sm["control"], sm["trust"]) == ("35.0", "6", "5")
    assert ml["tlx_mean"] == ""


if __name__ == "__main__":
    for name, test in list(globals().items()):
        if name.startswith("test_"):
            test()
            print("ok", name)
