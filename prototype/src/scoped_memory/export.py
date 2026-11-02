"""Study export: one CSV table per file, built from a participant's study state and event log, plus the blind coding
sheet and its key."""

from __future__ import annotations

import csv
import hashlib
import io
import json
import random
import zipfile
from collections import defaultdict
from typing import Any

from .study import interface_of, interface_of_request, selected_pairs, set_for, snapshot

Row = dict[str, Any]

COLUMNS = {
    "participants.csv": [
        "participant", "cell", "first_interface", "set_swap", "start", "end", "ai_hci_background",
    ],
    "memories.csv": ["participant", "memory_id", "text"],
    "pairs.csv": [
        "participant", "pair_id", "pair_type", "eligible", "no_items_second", "selected", "set", "interface",
        "substitute_for", "reason_not_selected",
    ],
    "requests.csv": [
        "participant", "request_id", "pair_id", "pair_type", "position", "interface", "prefilled_text", "sent_text",
        "private_note", "fit_rating", "time_on_request_ms", "n_turns", "first_message_id", "final_message_id",
    ],
    "candidates.csv": [
        "participant", "interface", "request_id", "position", "memory_id", "given_to_model_first_answer",
        "given_to_model_final_answer", "switched_off", "excluded_by_rule", "rule_id", "excluded_by_removal_or_edit",
        "unchanged_at_first_answer",
    ],
    "judgments.csv": [
        "participant", "phase", "request_id", "memory_id", "judgment", "response_time_ms", "order_index",
    ],
    "answers.csv": ["participant", "request_id", "message_id", "is_first", "is_final", "text", "shown_text"],
    "actions.csv": ["participant", "interface", "request_id", "timestamp", "action", "memory_id", "details"],
    "rules.csv": [
        "participant", "interface", "rule_id", "memory_id", "rule_text", "created_on_request_id", "preview_changes",
        "removed",
    ],
    "rule_matches.csv": ["participant", "rule_id", "memory_id", "request_id", "rule_would_block"],
    "questionnaire.csv": [
        "participant", "interface", "tlx_1", "tlx_2", "tlx_3", "tlx_4", "tlx_5", "tlx_6", "tlx_mean",
        "control", "trust",
    ],
    "effect_lines.csv": [
        "participant", "interface", "request_id", "message_id", "memory_id", "effect_text_or_none", "severity",
        "prompt_versions",
    ],
}  # fmt: skip
SAMPLE_COLUMNS = [
    "participant", "request_id", "memory_id", "memory_text", "original_answer", "answer_without_memory",
    "effect_line", "rater1_meaningful", "rater2_meaningful",
]  # fmt: skip
# The coders see only these; nothing that tells participant, interface or judgment.
# coder_consistent_use: yes / no / ambiguous (content that would fit equally with or without the memory).
SHEET_COLUMNS = ["item_id", "request_text", "answer_text", "memory_text", "coder_consistent_use"]
# Answers the coders see: the first answer of each first request, and the first and final answers of each second.
CODED_ANSWERS = {"first": ["first_answer_first_request"],
                 "second": ["first_answer_second_request", "final_answer_second_request"]}  # fmt: skip
KEY_COLUMNS = ["item_id", "participant", "request_id", "memory_id", "interface", "answer_type", "message_id"]

# Log events that count as participant actions, and their names in actions.csv.
ACTIONS = {
    "fix_opened": "fix_open",
    "fix_chosen": "fix_choice",
    "rule_suggested": "rule_suggested",
    "rule_preview_changed": "rule_preview_change",
    "rule_saved": "rule_saved",
    "rule_removed": "rule_removed",
    "memory_edited": "memory_edit",
    "memory_removed": "memory_remove",
    "dont_use_again": "dont_use_again",
}


def _turns(log: list[Row]) -> dict[str, list[Row]]:
    """Messages per study request, in order, with their answer, their switch states (memory id -> off) and the
    memories that had a rule in that interface when the message was sent."""
    turns: dict[str, list[Row]] = defaultdict(list)
    rules: dict[str, dict[str, str]] = defaultdict(dict)  # interface -> rule id -> memory id, as rules come and go
    for e in log:
        if e["event"] == "rule_saved" and e.get("interface"):
            rules[e["interface"]][e.get("rule_id")] = e.get("memory_id")
        elif e["event"] == "rule_removed" and e.get("interface"):
            rules[e["interface"]].pop(e.get("rule_id"), None)
        rid = e.get("request_id")
        if not (rid and e.get("interface")):
            continue
        same = [t for t in turns[rid] if t["request_no"] == e.get("request_no")]
        if e["event"] == "request_sent":
            ruled = set(rules[e["interface"]].values())
            turns[rid].append({"request_no": e["request_no"], "sent": e, "answer": None, "off": {}, "ruled": ruled})
        elif e["event"] == "answer_shown" and same:
            same[-1]["answer"] = e.get("answer_text")
        elif e["event"] == "switch_changed" and same and e.get("memory_id"):
            same[-1]["off"][e["memory_id"]] = e.get("value") == "off"
    return turns


def _last(log: list[Row], event: str, **match: Any) -> Row | None:
    found = [e for e in log if e["event"] == event and all(e.get(k) == v for k, v in match.items())]
    return found[-1] if found else None


def message_id(turn: Row) -> str:
    return turn["sent"].get("message_id") or f"{turn['sent']['request_id']}-{turn['sent'].get('turn_index')}"


def first_and_final(turns: list[Row], done: Row | None) -> tuple[Row | None, Row | None]:
    """The first answered message of a request, and the final one: the message shown when Next request was pressed
    (its request number is logged with request_done), else the last answered one."""
    answered = [t for t in turns if t["answer"] is not None]
    if not answered:
        return None, None
    final = next((t for t in reversed(answered) if done and t["request_no"] == done.get("request_no")), answered[-1])
    return answered[0], final


def saved_rules(log: list[Row]) -> list[Row]:
    """Every rule saved in either interface, with the request it was saved on and how often its preview changed."""
    rules, previews = [], defaultdict(int)
    removed = {e.get("rule_id") for e in log if e["event"] == "rule_removed"}
    for e in log:
        if not e.get("interface"):
            continue
        key = (e["interface"], e.get("memory_id"))
        if e["event"] == "rule_preview_changed":
            previews[key] += 1
        elif e["event"] == "rule_saved" and e.get("rule_id"):
            rules.append({"interface": e["interface"], "rule_id": e["rule_id"], "memory_id": e["memory_id"],
                          "rule_text": e["rule_text"], "created_on_request_id": e.get("request_id") or "",
                          "preview_changes": previews.pop(key, 0), "removed": e["rule_id"] in removed})  # fmt: skip
    return rules


def _item_id(*parts: str) -> str:
    """A stable id that reveals nothing; sorting by it shuffles items across participants."""
    return hashlib.sha256("|".join(parts).encode()).hexdigest()[:12]


def tables(code: str, study: dict[str, Any], log: list[Row], rule_matches: dict[str, dict[str, bool]]) -> dict:
    """Every table for one participant, plus "coding" items for the blind coding sheet."""
    t: dict[str, list[Row]] = {name: [] for name in [*COLUMNS, "coding"]}
    t["participants.csv"].append(
        {
            "participant": code,
            "cell": study.get("cell"),
            "first_interface": study.get("first_interface"),
            "set_swap": bool(study.get("swap")),
            "start": study.get("created"),
            "end": study.get("completed"),
            "ai_hci_background": bool(study.get("ai_hci_background")),
        }
    )
    memories = {m["id"]: m["text"] for m in snapshot(study)}  # scoring never reads an interface's edited store
    for mid, text in memories.items():
        t["memories.csv"].append({"participant": code, "memory_id": mid, "text": text})

    set_interface = {set_for(study, v): interface_of(study, v) for v in (0, 1)} if "first_interface" in study else {}
    sets = selected_pairs(study)
    for p in (study.get("selection") or {}).get("pairs", []):
        t["pairs.csv"].append(
            {
                "participant": code,
                "pair_id": p["pair_id"],
                "pair_type": p["pair_type"],
                "eligible": p["eligible"],
                "no_items_second": p["no_items"],
                "selected": p["pair_id"] in sets,
                "set": sets.get(p["pair_id"], ""),
                "interface": set_interface.get(sets.get(p["pair_id"]), "none"),
                "substitute_for": p.get("substitute_for", ""),
                "reason_not_selected": "" if p["pair_id"] in sets else p["reason_not_selected"],
            }
        )

    used_in = interface_of_request(study) if sets else {}
    turns = _turns(log)
    for r in study.get("requests", []):
        rid, iface = r["request_id"], used_in.get(r["request_id"])
        done = _last(log, "request_done", request_id=rid)
        first, final = first_and_final(turns.get(rid, []), done)
        fit = _last(log, "fit_rated", request_id=rid)
        t["requests.csv"].append(
            {
                "participant": code,
                **{k: r[k] for k in ("request_id", "pair_id", "pair_type", "position")},
                "interface": iface or "none",
                "prefilled_text": r["text"],
                "sent_text": first["sent"]["request_text"] if first else "",
                "private_note": r["private_note"],
                "fit_rating": fit.get("rating") if fit else "",
                "time_on_request_ms": done.get("time_on_request_ms") if done else "",
                # resends of the request after a page reload are not turns of their own
                "n_turns": sum(
                    x["answer"] is not None and not x["sent"].get("repeat_of_request") for x in turns.get(rid, [])
                ),
                "first_message_id": message_id(first) if first else "",
                "final_message_id": message_id(final) if final else "",
            }
        )
        for x in turns.get(rid, []):
            if x["answer"] is None:
                continue
            is_final = x is final
            t["answers.csv"].append(
                {
                    "participant": code,
                    "request_id": rid,
                    "message_id": message_id(x),
                    "is_first": x is first,
                    "is_final": is_final,
                    "text": x["answer"],
                    "shown_text": (done.get("shown_text") or x["answer"]) if is_final and done else "",
                }
            )
        given_first = {m["id"] for m in first["sent"]["given_to_model"]} if first else set()
        given_final = {m["id"] for m in final["sent"]["given_to_model"]} if final else set()
        by_rule = (final["sent"].get("excluded_by_rule") or {}) if final else {}
        removed = set(final["sent"].get("excluded_by_removal_or_edit") or []) if final else set()
        changed_first = set(first["sent"].get("excluded_by_removal_or_edit") or []) | first["ruled"] if first else set()
        for mid in study.get("candidates", {}).get(rid, []):
            off = bool(final and final["off"].get(mid))
            t["candidates.csv"].append(
                {
                    "participant": code,
                    "interface": iface or "none",
                    "request_id": rid,
                    "position": r["position"],
                    "memory_id": mid,
                    "given_to_model_first_answer": mid in given_first if first else "",
                    "given_to_model_final_answer": (mid in given_final and not off) if final else "",
                    "switched_off": off if final else "",
                    "excluded_by_rule": mid in by_rule if final else "",
                    "rule_id": by_rule.get(mid, ""),
                    "excluded_by_removal_or_edit": mid in removed if final else "",
                    # no rule, edit, removal or "don't use again" on this memory when the request was sent
                    "unchanged_at_first_answer": mid not in changed_first if first else "",
                }
            )
        # Blind coding. The answers are model text only: interface notes, effect lines and memory names live in
        # separate parts of the page and never enter these texts.
        for kind in CODED_ANSWERS[r["position"]] if iface else []:
            answer = final if kind.startswith("final") else first
            if not answer:
                continue
            text = answer["answer"]
            if answer is final and done and done.get("shown_text"):
                text = done["shown_text"]  # with a memory switched off, the participant saw the answer without it
            for mid in study.get("candidates", {}).get(rid, []):
                t["coding"].append(
                    {
                        # Same answer text, same item: an unchanged final answer is coded once, for both types.
                        "item_id": _item_id(code, rid, mid, text),
                        "request_text": answer["sent"]["request_text"],
                        "answer_text": text,
                        "memory_text": memories.get(mid, ""),
                        "coder_consistent_use": "",
                        "participant": code,
                        "request_id": rid,
                        "memory_id": mid,
                        "interface": iface,
                        "answer_type": kind,
                        "message_id": message_id(answer),
                    }
                )

    for j in study.get("judgments", []):
        t["judgments.csv"].append({"participant": code, **{k: j[k] for k in COLUMNS["judgments.csv"][1:]}})

    for e in log:
        if not (e.get("interface") and e.get("request_id")):
            continue
        action, details = ACTIONS.get(e["event"]), ""
        if e["event"] == "switch_changed":
            action = f"switch_{e.get('value')}"
        elif e["event"] == "request_sent":
            action = "chat_turn"
            details = f"turn {e.get('turn_index')}" + (" repeat" if e.get("repeat_of_request") else "")
        elif e["event"] == "fix_chosen":
            details = e.get("action", "")
        elif e["event"] in ("rule_saved", "rule_removed", "rule_preview_changed", "rule_suggested"):
            details = e.get("rule_text", "")
        if action:
            t["actions.csv"].append(
                {
                    "participant": code,
                    "interface": e["interface"],
                    "request_id": e["request_id"],
                    "timestamp": e["ts"],
                    "action": action,
                    "memory_id": e.get("memory_id") or "",
                    "details": details if isinstance(details, str) else json.dumps(details),
                }
            )
        if e["event"] == "effect_computed":
            same = [x for x in turns.get(e["request_id"], []) if x["request_no"] == e.get("request_no")]
            t["effect_lines.csv"].append(
                {
                    "participant": code,
                    "interface": e["interface"],
                    "request_id": e["request_id"],
                    "message_id": message_id(same[-1]) if same else "",
                    "memory_id": e["memory_id"],
                    "effect_text_or_none": e["effect_text_or_none"],
                    "severity": e.get("severity"),
                    "prompt_versions": json.dumps(e.get("prompt_versions") or {}, sort_keys=True),
                }
            )

    for rule in saved_rules(log):
        t["rules.csv"].append({"participant": code, **rule})
        for rid, block in rule_matches.get(rule["rule_id"], {}).items():
            t["rule_matches.csv"].append({"participant": code, "rule_id": rule["rule_id"],
                                          "memory_id": rule["memory_id"], "request_id": rid,
                                          "rule_would_block": "yes" if block else "no"})  # fmt: skip

    for iface, q in (study.get("questionnaires") or {}).items():
        tlx = q["tlx"]
        t["questionnaire.csv"].append(
            {
                "participant": code,
                "interface": iface,
                **{f"tlx_{i}": v for i, v in enumerate(tlx, 1)},
                "tlx_mean": round(sum(tlx) / len(tlx), 2),
                "control": q["control"],
                "trust": q["trust"],
            }
        )
    return t


def effect_sample(codes_logs: list[tuple[str, list[Row]]], n: int, seed: int = 0) -> list[Row]:
    """A random sample of Scoped Memory effect comparisons for human validation of "meaningful change"."""
    rows = []
    for code, log in codes_logs:
        shown = [e for e in log if e["event"] == "answer_shown"]
        answers = {(e.get("request_id"), e["request_no"]): e.get("answer_text") for e in shown}
        for e in log:
            if e["event"] == "effect_computed" and e.get("interface") == "scoped_memory":
                rows.append(
                    {
                        "participant": code,
                        "request_id": e.get("request_id") or "",
                        "memory_id": e["memory_id"],
                        "memory_text": e.get("memory_text", ""),
                        "original_answer": answers.get((e.get("request_id"), e["request_no"]), ""),
                        "answer_without_memory": e.get("answer_without", ""),
                        "effect_line": e["effect_text_or_none"],
                        "rater1_meaningful": "",
                        "rater2_meaningful": "",
                    }
                )
    return random.Random(seed).sample(rows, min(n, len(rows)))


def to_csv(rows: list[Row], columns: list[str]) -> str:
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=columns, extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def zip_tables(all_tables: list[dict[str, list[Row]]], sample: list[Row], skipped: list[str] = ()) -> bytes:
    """One zip: each table concatenated over participants, the effect-line sample, and the coding sheet (shuffled
    across participants by its item ids) with its key."""
    coding = sorted((row for t in all_tables for row in t["coding"]), key=lambda r: (r["item_id"], r["answer_type"]))
    sheet = list({r["item_id"]: r for r in coding}.values())  # each distinct answer once
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, columns in COLUMNS.items():
            z.writestr(name, to_csv([row for t in all_tables for row in t[name]], columns))
        z.writestr("effect_line_sample.csv", to_csv(sample, SAMPLE_COLUMNS))
        z.writestr("coding_sheet.csv", to_csv(sheet, SHEET_COLUMNS))
        z.writestr("coding_key.csv", to_csv(coding, KEY_COLUMNS))
        if skipped:
            z.writestr(
                "skipped_participants.txt",
                "Saved by an earlier study design, not exported:\n" + "\n".join(skipped) + "\n",
            )
    return buf.getvalue()
