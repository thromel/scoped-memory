"""Study export: one CSV table per file, built from a participant's study state and event log."""

from __future__ import annotations

import csv
import io
import json
import random
import zipfile
from collections import defaultdict
from datetime import datetime
from typing import Any

from .study import all_tasks, interface_of

Row = dict[str, Any]

COLUMNS = {
    "participants.csv": [
        "participant", "cell", "block", "first_interface", "set_swap", "answered_as", "comprehension_ok", "start",
        "end", "ui_version", "sets_per_interface",
    ],
    "questionnaire.csv": ["participant", "question_id", "option_id"],
    "memories.csv": ["participant", "memory_id", "option_id", "text"],
    "tasks.csv": [
        "participant", "interface", "period", "set_id", "task_id", "task_role", "order_index", "prompt", "cue_text",
        "situation", "expected_use", "target_memory_id", "target_effect_first_answer",
        "target_given_first_answer", "target_text_first_answer", "target_given_final_answer", "fit_rating",
        "n_followups", "time_on_task_ms", "answer_ms_first", "controls_ms_first", "first_message_id",
        "final_message_id",
    ],
    "sets.csv": ["participant", "interface", "period", "set_id", "labels_agree", "target_changed_between_probes"],
    "label_check.csv": [
        "participant", "interface", "set_id", "task_id", "task_role", "expected_use", "answer", "agrees_with_design",
    ],
    "answers.csv": ["participant", "task_id", "message_id", "is_first", "is_final", "text", "shown_text"],
    "actions.csv": ["participant", "interface", "task_id", "timestamp", "action", "memory_id", "details"],
    "rules.csv": [
        "participant", "interface", "rule_id", "memory_id", "rule_text", "created_on_task_id", "matched_later_task",
        "removed", "suggested_as_written",
    ],
    "memory_decisions.csv": ["participant", "interface", "memory_id", "decision", "was_misapplied_in_tasks"],
    "post_interface.csv": [
        "participant", "interface", "comfort_1", "comfort_2", "comfort_3", "comfort_mean", "willingness",
        "tlx_1", "tlx_2", "tlx_3", "tlx_4", "tlx_5", "tlx_6", "tlx_mean",
    ],
    "preference.csv": ["participant", "preferred", "preferred_interface", "reason"],
    "effect_lines.csv": [
        "participant", "interface", "task_id", "message_id", "memory_id", "effect_text_or_none", "severity",
        "prompt_versions",
    ],
}  # fmt: skip
SAMPLE_COLUMNS = [
    "participant", "task_id", "message_id", "memory_id", "memory_text", "original_answer", "answer_without_memory",
    "effect_line", "rater1_meaningful", "rater2_meaningful",
]  # fmt: skip

# The pre-task check's right answers (study.js CHECK): one is "yes", so answering "no" to everything fails.
CHECK_ANSWERS = {"knows_situation": "no", "chat_carries_over": "no", "memories_carry_over": "yes"}

# Log events that count as participant actions, and their names in actions.csv.
ACTIONS = {
    "fix_opened": "fix_open",
    "fix_chosen": "fix_choice",
    "rule_suggested": "rule_suggested",
    "rule_preview_changed": "rule_preview_change",
    "rule_saved": "rule_saved",
    "rule_removed": "rule_removed",
    "memory_edited": "memory_edit",
    "memory_removed": "memory_delete",
    "memory_added": "memory_add",  # a counter-memory ("Not when work pays") is a Memory List repair too
    "memory_restored": "memory_restore",
    "dont_use_again": "dont_use_again",
}


def _resent(turn: Row) -> bool:
    """A message that sends an earlier one again (after a reload, or "Answer again"), not a correction."""
    return bool(turn["sent"].get("repeat_of_request") or turn["sent"].get("redo") or turn.get("resent"))


def _ms(start: Row, end: Row) -> int | str:
    """Milliseconds between two log events. The interfaces differ in waits (rule matching before Scoped Memory's
    answers; Memory List's list appears after every check), so both are reported (review before the pilot, Nov 26)."""
    try:
        # From when the server received the request (logged since Nov 29), so rule matching counts as waiting.
        began = datetime.fromisoformat(start.get("received_at") or start["ts"])
        return round((datetime.fromisoformat(end["ts"]) - began).total_seconds() * 1000)
    except (KeyError, TypeError, ValueError):
        return ""


def _turns(log: list[Row]) -> dict[str, list[Row]]:
    """Messages per study task, in order, with their answer, switch states (memory id -> off) and log position."""
    turns: dict[str, list[Row]] = defaultdict(list)
    for index, e in enumerate(log):
        if e["event"] == "phase_started" and e.get("phase") == "tasks" and e.get("fresh"):
            # "Repeat this step" or "Back one step" restarted this interface's tasks on fresh memories: the earlier
            # run is not part of the data, or a set's first answer would come from it (chaos run, Nov 29).
            for tid in list(turns):
                if turns[tid] and turns[tid][0]["sent"].get("interface") == e.get("interface"):
                    del turns[tid]
            continue
        tid = e.get("task_id")
        if not (tid and e.get("interface")):
            continue
        same = [t for t in turns[tid] if t["request_no"] == e.get("request_no")]
        if e["event"] == "request_sent":
            # After a resume the server's message count starts again, so the logged turn_index repeats: the position
            # in the log numbers messages, and a text sent earlier in the task is a resend (review, Nov 28).
            prior = turns[tid]
            resent = any(t["sent"].get("request_text") == e.get("request_text") for t in prior)
            prior.append({"request_no": e["request_no"], "sent": e, "answer": None, "off": {}, "index": index,
                          "effects": {}, "answer_ms": "", "controls_ms": "", "pos": len(prior) + 1,
                          "resent": resent})  # fmt: skip
        elif e["event"] == "effect_computed" and same:
            # None: the check failed, so the effect is unknown, not absent
            changed = e.get("severity") != "no_meaningful_change"
            same[-1]["effects"][e["memory_id"]] = None if e.get("failed") else changed
        elif e["event"] == "answer_shown" and same:
            same[-1]["answer"] = e.get("answer_text")
            same[-1]["answer_ms"] = _ms(same[-1]["sent"], e)
        elif e["event"] == "effects_shown" and same:  # when the memory controls under the answer appeared
            same[-1]["controls_ms"] = _ms(same[-1]["sent"], e)
        elif e["event"] == "switch_changed" and same and e.get("memory_id"):
            same[-1]["off"][e["memory_id"]] = e.get("value") == "off"
    return turns


# memory_added: typing a removed questionnaire memory back in restores it under its own id (routes/memories.py).
MEMORY_CHANGE_EVENTS = {"memory_edited", "memory_removed", "memory_restored", "memory_added", "rule_saved",
                        "rule_removed"}  # fmt: skip


def _changed_between(log: list[Row], turns: dict[str, list[Row]], tasks: list[Row], set_id: str) -> bool | str:
    """Did the target memory or its rules change between the later task's first message and the should-apply task's?
    Then the two scored answers reflect different repairs (descriptive, per interface; review before the pilot)."""
    roles = {x["task_role"]: x for x in tasks if x["set_id"] == set_id}
    later, should = (turns.get(roles[r]["task_id"]) if r in roles else None for r in ("later", "should_apply"))
    if not later or not should:
        return ""
    target, start, end = roles["later"]["target_memory_id"], later[0]["index"], should[0]["index"]
    return any(e["event"] in MEMORY_CHANGE_EVENTS and e.get("memory_id") == target for e in log[start:end])


def _last(log: list[Row], event: str, **match: Any) -> Row | None:
    found = [e for e in log if e["event"] == event and all(e.get(k) == v for k, v in match.items())]
    return found[-1] if found else None


def message_id(turn: Row) -> str:
    return f"{turn['sent']['task_id']}-{turn['pos']}"


def first_and_final(turns: list[Row], done: Row | None) -> tuple[Row | None, Row | None]:
    """The first answered message of a task, and the final one: the message shown when Next task was pressed (its
    request number is logged with the task's end), else the last answered one."""
    answered = [t for t in turns if t["answer"] is not None]
    if not answered:
        return None, None
    final = next((t for t in reversed(answered) if done and t["request_no"] == done.get("request_no")), answered[-1])
    return answered[0], final


def given(turn: Row | None, memory_id: str, final: bool = False) -> bool | str:
    """Whether the memory was in this message's prompt (and, for the final answer, not switched off)."""
    if turn is None:
        return ""
    inside = memory_id in {m["id"] for m in turn["sent"]["given_to_model"]}
    return inside and not (final and turn["off"].get(memory_id))


def effect(turn: Row | None, memory_id: str) -> bool | str:
    """Section 16.1: did the memory make a meaningful change in this answer, by the comparison step? A memory that
    was not given to the model (removed, or kept out by a rule) made none."""
    if turn is None:
        return ""
    if not given(turn, memory_id):
        return False
    # The target is always checked on a task; no result (a failed or lost check) is missing data, not "no change".
    found = turn["effects"].get(memory_id)
    return "" if found is None else found


def tables(code: str, study: dict[str, Any], log: list[Row]) -> dict[str, list[Row]]:
    """Every table for one participant."""
    t: dict[str, list[Row]] = {name: [] for name in COLUMNS}
    # Every check answer right on the first try, before the first interface's tasks.
    first_check = (study.get("comprehension") or {}).get("0")
    comprehension_ok = "" if not first_check else all(first_check.get(q) == a for q, a in CHECK_ANSWERS.items())
    t["participants.csv"].append(
        {
            "participant": code,
            "cell": study.get("cell"),
            "block": study.get("block") or "",
            "first_interface": study.get("first_interface"),
            "set_swap": bool(study.get("swap")),
            "answered_as": study.get("answered_as") or "",
            "comprehension_ok": comprehension_ok,
            "start": study.get("created"),
            "end": study.get("completed"),
            "ui_version": study.get("ui_version", ""),
            "sets_per_interface": study.get("sets_per_interface", 4),
        }
    )
    for qid, oid in (study.get("answers") or {}).items():
        t["questionnaire.csv"].append({"participant": code, "question_id": qid, "option_id": oid})
    for m in study.get("original_memories", []):
        t["memories.csv"].append(
            {"participant": code, "memory_id": m["id"], "option_id": m["option_id"], "text": m["text"]}
        )

    tasks = all_tasks(study)
    turns = _turns(log)
    misapplied: dict[str, set[str]] = defaultdict(set)  # interface -> memories given where they should not apply
    for tid, task in tasks.items():
        done = _last(log, "task_done", task_id=tid)
        first, final = first_and_final(turns.get(tid, []), done)
        fit = _last(log, "fit_rated", task_id=tid)
        mine = [x for x in turns.get(tid, []) if x["answer"] is not None]
        target = task["target_memory_id"]
        if task["expected_use"] == "no" and given(first, target):
            misapplied[task["interface"]].add(target)
        t["tasks.csv"].append({
            "participant": code, **{k: task[k] for k in ("interface", "set_id", "task_id", "task_role", "order_index",
                                                         "prompt", "situation", "expected_use")},
            "period": study.get("order", []).index(task["interface"]) + 1, "cue_text": task.get("cue_text", ""),
            "target_memory_id": target, "target_effect_first_answer": effect(first, target),
            "target_given_first_answer": given(first, target),
            "target_text_first_answer": next((m["text"] for m in first["sent"]["given_to_model"] if m["id"] == target),
                                             "") if first else "",  # for the outcome judge (score.py)
            "target_given_final_answer": given(final, target, final=True),
            "fit_rating": fit.get("rating") if fit else "",
            # resends of the prompt after a page reload are not follow-ups
            "n_followups": max(0, sum(not _resent(x) for x in mine) - 1) if mine else "",
            "time_on_task_ms": done.get("time_on_task_ms") if done else "",
            "answer_ms_first": first["answer_ms"] if first else "",
            "controls_ms_first": first["controls_ms"] if first else "",
            "first_message_id": message_id(first) if first else "",
            "final_message_id": message_id(final) if final else "",
        })  # fmt: skip
        for x in mine:
            is_final = x is final
            t["answers.csv"].append(
                {
                    "participant": code,
                    "task_id": tid,
                    "message_id": message_id(x),
                    "is_first": x is first,
                    "is_final": is_final,
                    "text": x["answer"],
                    "shown_text": (done.get("shown_text") or x["answer"]) if is_final and done else "",
                }
            )

    # Label check (section 16.4): every answer is exported; no set is excluded here.
    label_check = study.get("label_check") or {}
    for v in (0, 1) if "first_interface" in study else ():
        iface = interface_of(study, v)
        answers = label_check.get(iface, {})
        mine = [x for x in tasks.values() if x["interface"] == iface]
        for x in mine:
            answer = answers.get(x["task_id"], "")
            t["label_check.csv"].append(
                {
                    "participant": code,
                    "interface": iface,
                    "set_id": x["set_id"],
                    "task_id": x["task_id"],
                    "task_role": x["task_role"],
                    "expected_use": x["expected_use"],
                    "answer": answer,
                    "agrees_with_design": answer == x["expected_use"] if answer else "",
                }
            )
        for set_id in dict.fromkeys(x["set_id"] for x in mine):
            got = [answers.get(x["task_id"]) for x in mine if x["set_id"] == set_id]
            agree = all(answers.get(x["task_id"]) == x["expected_use"] for x in mine if x["set_id"] == set_id)
            t["sets.csv"].append({"participant": code, "interface": iface, "period": v + 1, "set_id": set_id,
                                  "labels_agree": agree if all(got) else "",
                                  "target_changed_between_probes": _changed_between(log, turns, mine, set_id),
                                  })  # fmt: skip

    rules_saved = []
    removed = {e.get("rule_id") for e in log if e["event"] == "rule_removed"}
    # Rules the app offered (suggestions, the one-click rule), to tell a saved suggestion from the person's own words.
    offered = set()
    for e in log:
        if e["event"] == "rule_suggested":
            offered |= {(e.get("memory_id"), r) for r in e.get("rule_text") or []}
        elif e["event"] == "quick_rule_offered" and e.get("rule"):
            offered.add((e.get("memory_id"), e["rule"]))
    for index, e in enumerate(log):
        if not (e.get("interface") and e.get("task_id")):
            continue
        action, details = ACTIONS.get(e["event"]), ""
        if e["event"] == "switch_changed":  # details: which control (switch, fix, not_relevant, undo)
            action, details = f"switch_{e.get('value')}", e.get("source", "")
        elif e["event"] == "request_sent":  # the first message is the task itself; later ones are corrections
            if e.get("redo"):  # "Answer again with your changes"
                action = "answer_redone"
            elif e.get("turn_index", 1) > 1 and not e.get("repeat_of_request"):
                action = "followup_message"
            details = e.get("request_text", "")
        elif e["event"] == "fix_chosen":
            details = e.get("action", "")
        elif e["event"] in ("rule_saved", "rule_removed", "rule_preview_changed", "rule_suggested"):
            details = e.get("rule_text", "")
        if action:
            t["actions.csv"].append(
                {
                    "participant": code,
                    "interface": e["interface"],
                    "task_id": e["task_id"],
                    "timestamp": e["ts"],
                    "action": action,
                    "memory_id": e.get("memory_id") or "",
                    "details": details if isinstance(details, str) else json.dumps(details, ensure_ascii=False),
                }
            )
        if e["event"] == "rule_saved" and e.get("rule_id"):
            rules_saved.append((index, e))
        if e["event"] == "effect_computed":
            same = [x for x in turns.get(e["task_id"], []) if x["request_no"] == e.get("request_no")]
            t["effect_lines.csv"].append(
                {
                    "participant": code,
                    "interface": e["interface"],
                    "task_id": e["task_id"],
                    "message_id": message_id(same[-1]) if same else "",
                    "memory_id": e["memory_id"],
                    "effect_text_or_none": e["effect_text_or_none"],
                    "severity": e.get("severity"),
                    "prompt_versions": json.dumps(e.get("prompt_versions") or {}, sort_keys=True),
                }
            )

    for index, e in rules_saved:
        # Did the rule keep its memory out of the later task of the set that targets that memory?
        later = next((x for x in tasks.values() if x["interface"] == e["interface"] and x["task_role"] == "later"
                      and x["target_memory_id"] == e["memory_id"]), None)  # fmt: skip
        first = next(iter(turns.get(later["task_id"], [])), None) if later else None
        matched = ""
        if first and first["index"] > index:
            matched = (first["sent"].get("excluded_by_rule") or {}).get(e["memory_id"]) == e["rule_id"]
        t["rules.csv"].append(
            {
                "participant": code,
                "interface": e["interface"],
                "rule_id": e["rule_id"],
                "memory_id": e["memory_id"],
                "rule_text": e["rule_text"],
                "created_on_task_id": e["task_id"],
                "matched_later_task": matched,
                "removed": e["rule_id"] in removed,
                "suggested_as_written": (e["memory_id"], e["rule_text"]) in offered,
            }
        )

    for iface, post in (study.get("post_interface") or {}).items():
        for m in study.get("original_memories", []):
            # The decision screen lists only the memories that still exist; the others were removed during the tasks.
            t["memory_decisions.csv"].append(
                {
                    "participant": code,
                    "interface": iface,
                    "memory_id": m["id"],
                    "decision": post["decisions"].get(m["id"], "removed_in_tasks"),
                    "was_misapplied_in_tasks": m["id"] in misapplied[iface],
                }
            )
        comfort, tlx = post["comfort"], post["tlx"]
        t["post_interface.csv"].append(
            {
                "participant": code,
                "interface": iface,
                **{f"comfort_{i}": v for i, v in enumerate(comfort, 1)},
                "comfort_mean": round(sum(comfort) / 3, 3),
                "willingness": post["willingness"],
                **{f"tlx_{i}": v for i, v in enumerate(tlx, 1)},
                "tlx_mean": round(sum(tlx) / 6, 2),
            }
        )
    pref = study.get("preference")
    if pref:
        named = {"A": interface_of(study, 0), "B": interface_of(study, 1)}.get(pref["preferred"], "none")
        t["preference.csv"].append({"participant": code, "preferred": pref["preferred"], "preferred_interface": named,
                                    "reason": pref["reason"]})  # fmt: skip
    return t


def effect_sample(codes_logs: list[tuple[str, list[Row]]], n: int, seed: int = 0) -> list[Row]:
    """A random sample of Scoped Memory effect comparisons for human validation of "meaningful change"."""
    rows = []
    for code, log in codes_logs:
        turns = _turns(log)
        for index, e in enumerate(log):
            # A failed check has no answer to rate.
            if e["event"] != "effect_computed" or e.get("interface") != "scoped_memory" or e.get("failed"):
                continue
            # The message it belongs to: the latest sent before it with this number (numbers restart with the server).
            turn = next((t for t in reversed(turns.get(e.get("task_id"), []))
                         if t["request_no"] == e["request_no"] and t["index"] < index), None)  # fmt: skip
            if turn is not None:
                rows.append(
                    {
                        "participant": code,
                        "task_id": e["task_id"],
                        "message_id": message_id(turn),
                        "memory_id": e["memory_id"],
                        "memory_text": e.get("memory_text", ""),
                        "original_answer": turn["answer"] or "",
                        "answer_without_memory": e.get("answer_without", ""),
                        "effect_line": e["effect_text_or_none"],
                        "rater1_meaningful": "",
                        "rater2_meaningful": "",
                    }
                )
    return random.Random(seed).sample(rows, min(n, len(rows)))


def to_csv(rows: list[Row], columns: list[str], for_people: bool = False) -> str:
    """for_people: a sheet a person labels in a spreadsheet. Excel runs a cell starting with = + - @ as a formula (an
    answer's "- " list, or memory text) and misreads UTF-8 without a byte-order mark, so such cells get a leading
    apostrophe, which Excel hides, and the file starts with the mark. Read back with encoding="utf-8-sig"."""
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    if for_people:
        rows = [{k: "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@") else v for k, v in r.items()}
                for r in rows]  # fmt: skip
    writer.writerows(rows)
    return ("\ufeff" if for_people else "") + out.getvalue()


def zip_tables(all_tables: list[dict[str, list[Row]]], sample: list[Row], skipped: list[str] = ()) -> bytes:
    """One zip: each table concatenated over participants, plus the effect-line sample."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, columns in COLUMNS.items():
            z.writestr(name, to_csv([row for t in all_tables for row in t[name]], columns))
        z.writestr("effect_line_sample.csv", to_csv(sample, SAMPLE_COLUMNS, for_people=True))
        if skipped:
            z.writestr("skipped_participants.txt", "Not started, or saved by an earlier study design; not exported:\n"
                       + "\n".join(skipped) + "\n")  # fmt: skip
    return buf.getvalue()
