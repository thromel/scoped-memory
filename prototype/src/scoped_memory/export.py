"""Study 2 export: one CSV table per file, built from a participant's study state and event log."""

from __future__ import annotations

import csv
import io
import json
import random
import zipfile
from collections import defaultdict
from typing import Any

from .study import interface_of, interface_requests

Row = dict[str, Any]

COLUMNS = {
    "participants.csv": ["participant", "first_interface", "swap_sets", "swap_ident", "start", "end"],
    "memories.csv": ["participant", "memory_id", "text"],
    "requests.csv": [
        "participant", "interface", "request_id", "pair_id", "pair_type", "position", "set",
        "prefilled_text", "sent_text", "private_note", "fit_rating", "time_on_request_ms",
    ],
    "candidates.csv": [
        "participant", "interface", "request_id", "position", "memory_id", "given_to_model", "switched_off", "used",
        "excluded_by_rule", "rule_id", "excluded_by_removal_or_edit", "given_first_answer",
    ],
    "actions.csv": ["participant", "interface", "request_id", "timestamp", "action", "memory_id", "details"],
    "judgments.csv": ["participant", "request_id", "memory_id", "judgment", "response_time_ms", "order_index"],
    "identification.csv": [
        "participant", "phase", "set", "item_id", "selected_ids", "reference_ids", "n_correct", "n_total",
        "response_time_ms",
    ],
    "questionnaire.csv": [
        "participant", "interface", "tlx_1", "tlx_2", "tlx_3", "tlx_4", "tlx_5", "tlx_6", "tlx_mean",
        "control", "trust",
    ],
    "shared_facts.csv": [
        "participant", "fact_id", "fact_text", "section_order", "request_type", "request_text", "request_order",
        "answer", "cannot_imagine", "reason_text", "rule_text",
    ],
    "effect_lines.csv": [
        "participant", "interface", "request_id", "request_no", "memory_id", "effect_text_or_none", "severity",
        "prompt_versions",
    ],
}  # fmt: skip
SAMPLE_COLUMNS = [
    "participant", "request_id", "memory_id", "memory_text", "original_answer", "answer_without_memory",
    "effect_line", "rater1_meaningful", "rater2_meaningful",
]  # fmt: skip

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
}


def _turns(log: list[Row]) -> dict[tuple[str, str], list[Row]]:
    """Messages per (interface, request id), in order, with their answer and final switch states."""
    turns: dict[tuple[str, str], list[Row]] = defaultdict(list)
    for e in log:
        key = (e.get("interface"), e.get("request_id"))
        if not all(key):
            continue
        same = [t for t in turns[key] if t["request_no"] == e.get("request_no")]
        if e["event"] == "request_sent":
            turns[key].append({"request_no": e["request_no"], "sent": e, "answer": None, "off": {}})
        elif e["event"] == "answer_shown" and same:
            same[-1]["answer"] = e.get("answer_text")
        elif e["event"] == "switch_changed" and same and e.get("memory_id"):
            same[-1]["off"][e["memory_id"]] = e.get("value") == "off"
    return turns


def _last(log: list[Row], event: str, **match: Any) -> Row | None:
    found = [e for e in log if e["event"] == event and all(e.get(k) == v for k, v in match.items())]
    return found[-1] if found else None


def sent_requests(log: list[Row]) -> dict[str, dict[str, Any]]:
    """Request id -> the text actually sent and its candidate ids (from its latest first message)."""
    out = {}
    for e in log:
        if e["event"] == "request_sent" and e.get("request_id") and e.get("turn_index") == 1:
            out[e["request_id"]] = {"text": e["request_text"], "candidate_ids": e.get("candidate_ids") or []}
    return out


def tables(code: str, study: dict[str, Any], log: list[Row], ident: dict[str, Any]) -> dict[str, list[Row]]:
    """Every table for one participant. ident is the identification file (example user and items)."""
    t: dict[str, list[Row]] = {name: [] for name in COLUMNS}
    t["participants.csv"].append(
        {
            "participant": code,
            "first_interface": study.get("first_interface"),
            "swap_sets": bool(study.get("swap")),
            "swap_ident": bool(study.get("swap_ident")),
            "start": study.get("created"),
            "end": study.get("completed"),
        }
    )
    for m in study.get("original_memories", []):
        t["memories.csv"].append({"participant": code, "memory_id": m["id"], "text": m["text"]})

    turns = _turns(log)
    for version in (0, 1):
        if "first_interface" not in study:
            break
        iface = interface_of(study, version)
        for r in interface_requests(study, version):
            rid = r["request_id"]
            answered = [x for x in turns.get((iface, rid), []) if x["answer"] is not None]
            fit = _last(log, "fit_rated", interface=iface, request_id=rid)
            done = _last(log, "request_done", interface=iface, request_id=rid)
            t["requests.csv"].append(
                {
                    "participant": code,
                    "interface": iface,
                    **{k: r[k] for k in ("request_id", "pair_id", "pair_type", "position", "set")},
                    "prefilled_text": r["text"],
                    "sent_text": answered[0]["sent"]["request_text"] if answered else "",
                    "private_note": r["private_note"],
                    "fit_rating": fit.get("rating") if fit else "",
                    "time_on_request_ms": done.get("time_on_request_ms") if done else "",
                }
            )
            if not answered:
                continue
            first, final = answered[0]["sent"], answered[-1]
            given = {m["id"] for m in final["sent"]["given_to_model"]}
            given_first = {m["id"] for m in first["given_to_model"]}
            by_rule = final["sent"].get("excluded_by_rule") or {}
            removed = set(final["sent"].get("excluded_by_removal_or_edit") or [])
            for mid in first.get("candidate_ids") or []:
                off = final["off"].get(mid, False)
                t["candidates.csv"].append(
                    {
                        "participant": code,
                        "interface": iface,
                        "request_id": rid,
                        "position": r["position"],
                        "memory_id": mid,
                        "given_to_model": mid in given,
                        "switched_off": off,
                        "used": mid in given and not off,  # the answer the participant ended on
                        "excluded_by_rule": mid in by_rule,
                        "rule_id": by_rule.get(mid, ""),
                        "excluded_by_removal_or_edit": mid in removed,
                        "given_first_answer": mid in given_first,
                    }
                )

    for e in log:
        if not e.get("interface"):
            continue
        action, details = ACTIONS.get(e["event"]), ""
        if e["event"] == "switch_changed":
            action = f"switch_{e.get('value')}"
        elif e["event"] == "request_sent":
            action, details = "chat_turn", f"turn {e.get('turn_index')}"
        elif e["event"] == "fix_chosen":
            details = e.get("action", "")
        elif e["event"] in ("rule_saved", "rule_removed", "rule_preview_changed"):
            details = e.get("rule_text", "")
        if action:
            t["actions.csv"].append(
                {
                    "participant": code,
                    "interface": e["interface"],
                    "request_id": e.get("request_id") or "",
                    "timestamp": e["ts"],
                    "action": action,
                    "memory_id": e.get("memory_id") or "",
                    "details": details if isinstance(details, str) else json.dumps(details),
                }
            )
        if e["event"] == "effect_computed":
            t["effect_lines.csv"].append(
                {
                    "participant": code,
                    "interface": e["interface"],
                    "request_id": e.get("request_id") or "",
                    "request_no": e.get("request_no"),
                    "memory_id": e["memory_id"],
                    "effect_text_or_none": e["effect_text_or_none"],
                    "severity": e.get("severity"),
                    "prompt_versions": json.dumps(e.get("prompt_versions") or {}, sort_keys=True),
                }
            )

    for j in study.get("judgments", []):
        t["judgments.csv"].append({"participant": code, **{k: j[k] for k in COLUMNS["judgments.csv"][1:]}})

    refs = {i["item_id"]: i for i in ident.get("items", [])}
    everything = [m["id"] for m in ident.get("example_user", {}).get("memories", [])]
    for a in study.get("identification", []):
        ref = set(refs.get(a["item_id"], {}).get("reference_shaped_ids", []))
        chosen = set(a["selected_ids"])
        t["identification.csv"].append(
            {
                "participant": code,
                "phase": a["phase"],
                "set": a["set"],
                "item_id": a["item_id"],
                "selected_ids": ";".join(sorted(chosen)),
                "reference_ids": ";".join(sorted(ref)),
                "n_correct": sum((m in chosen) == (m in ref) for m in everything),
                "n_total": len(everything),
                "response_time_ms": a.get("response_time_ms"),
            }
        )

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
    for f in study.get("shared_facts", []):
        for a in f["answers"]:
            t["shared_facts.csv"].append(
                {
                    "participant": code,
                    **{k: f[k] for k in ("fact_id", "fact_text", "cannot_imagine", "reason_text", "rule_text")},
                    "section_order": f["order_index"],
                    "request_type": a["request_type"],
                    "request_text": a["request_text"],
                    "request_order": a["order_index"],
                    "answer": a["answer"],
                }
            )
    final = study.get("shared_final")
    if final:  # the closing question, as one row: answer is the option, reason_text the "Other" text
        t["shared_facts.csv"].append(
            {
                "participant": code,
                "fact_id": "final",
                "fact_text": final["question"],
                "answer": final["choice"],
                "reason_text": final.get("other_text", ""),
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


def zip_tables(all_tables: list[dict[str, list[Row]]], sample: list[Row]) -> bytes:
    """One zip: each table concatenated over participants, plus the effect-line sample."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, columns in COLUMNS.items():
            z.writestr(name, to_csv([row for t in all_tables for row in t[name]], columns))
        z.writestr("effect_line_sample.csv", to_csv(sample, SAMPLE_COLUMNS))
    return buf.getvalue()
