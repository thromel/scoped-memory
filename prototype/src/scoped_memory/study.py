"""Study plan: memories from the questionnaire, which task sets each interface gets, and the task order inside an
interface. Pure functions over the saved study state."""

from __future__ import annotations

import os
import random
from datetime import date
from typing import Any

from .config import INTERFACES
from .store import Memory

SETS_PER_INTERFACE = int(os.environ.get("SETS_PER_INTERFACE", "4"))  # fewer only for quick pilots
# The interface version a session ran on, saved with it: sessions before Nov 28 had the Use switch and the Fix menu.
UI_VERSION = "minimal-2026-11-28"
# Task order inside an interface (role, set number 1-4): a later task never directly follows its own conflict task.
FULL_ORDER = [
    ("conflict", 1), ("conflict", 2), ("later", 1), ("conflict", 3), ("later", 2), ("should_apply", 1),
    ("conflict", 4), ("later", 3), ("should_apply", 2), ("later", 4), ("should_apply", 3), ("should_apply", 4),
]  # fmt: skip
ORDER = [(r, n) for r, n in FULL_ORDER if n <= SETS_PER_INTERFACE]

# Counterbalancing cells: first interface x which half of the sets goes first.
CELLS = {
    1: ("memory_list", False),
    2: ("memory_list", True),
    3: ("scoped_memory", False),
    4: ("scoped_memory", True),
}

Study = dict[str, Any]


def original_memories(answers: dict[str, str], questionnaire: dict[str, Any]) -> list[Memory]:
    """One memory per answer, in question order, with stable ids (m01, ...) and the option it came from."""
    today = date.today().isoformat()
    out = []
    for q in questionnaire["questions"]:
        option = next((o for o in q["options"] if o["option_id"] == answers.get(q["question_id"])), None)
        if option:
            n = len(out) + 1
            out.append({"id": f"m{n:02d}", "option_id": option["option_id"], "text": option["memory_text"],
                        "saved": today, "rules": []})  # fmt: skip
    return out


def assign_sets(study: Study, task_sets: dict[str, Any]) -> dict[str, Any]:
    """Pick 8 task sets whose target memory the participant has, as many topics as possible, and split them into two
    halves of 4 that alternate by topic. Sets marked "kept": false (failed the pre-test) are skipped. Fewer than 8
    matches fails, for the researcher to handle."""
    chosen = {m["option_id"] for m in study.get("original_memories", [])}
    matched = [s for s in task_sets["sets"] if s["target_option_id"] in chosen and s.get("kept", True)]
    need = 2 * SETS_PER_INTERFACE
    if len(matched) < need:
        return {"ok": False, "matched": [s["set_id"] for s in matched], "halves": [[], []], "sets": {}}
    rng = random.Random(study["created"])
    pool = rng.sample(matched, len(matched))
    picked: list[dict[str, Any]] = []
    for s in pool:  # one set per topic first, then fill
        if s["topic"] not in {p["topic"] for p in picked} and len(picked) < need:
            picked.append(s)
    picked += [s for s in pool if s not in picked][: need - len(picked)]
    topics = list(dict.fromkeys(s["topic"] for s in task_sets["sets"]))
    picked.sort(key=lambda s: (topics.index(s["topic"]), s["set_id"]))
    # Alternating by topic balances the halves; the order inside each half is then shuffled per participant, so a topic
    # does not always sit in the same task position (review before the pilot, Nov 26).
    halves = [rng.sample(h, len(h)) for h in ([s["set_id"] for s in picked[0::2]], [s["set_id"] for s in picked[1::2]])]
    return {"ok": True, "matched": [s["set_id"] for s in matched], "halves": halves,
            "sets": {s["set_id"]: s for s in picked}}  # fmt: skip


def interface_of(study: Study, version: int) -> str:
    first = study["first_interface"]
    return first if version == 0 else next(i for i in INTERFACES if i != first)


def half_for(study: Study, version: int) -> int:
    """Which half of the sets the interface at this position uses: Assistant A gets the first half unless swapped."""
    return version ^ int(bool(study.get("swap")))


def interface_tasks(study: Study, version: int) -> list[dict[str, Any]]:
    """The 12 tasks of one interface, in the fixed order, each with its target memory."""
    assignment = study.get("assignment") or {}
    if not assignment.get("ok"):
        return []
    set_ids = assignment["halves"][half_for(study, version)]
    by_option = {m["option_id"]: m for m in study.get("original_memories", [])}
    tasks = []
    # The session's own set count (a pilot may have run with fewer), not the server's current setting.
    for order, (role, number) in enumerate(x for x in FULL_ORDER if x[1] <= len(set_ids)):
        s = assignment["sets"][set_ids[number - 1]]
        task = next(t for t in s["tasks"] if t["task_role"] == role)
        target = by_option[s["target_option_id"]]
        tasks.append({
            "task_id": f"{s['set_id']}:{role}", "set_id": s["set_id"], "topic": s["topic"], "order_index": order,
            "task_role": role, "prompt": task["prompt"], "cue_text": task.get("cue_text", ""),
            "situation": task["situation"],
            "expected_use": task["expected_use"], "target_memory_id": target["id"],
            "target_memory_text": target["text"],
            "last_of_set": role == "should_apply",
        })  # fmt: skip
    return tasks


def all_tasks(study: Study) -> dict[str, dict[str, Any]]:
    """Task id -> the task, with the interface it belongs to."""
    return {t["task_id"]: {**t, "interface": interface_of(study, v)} for v in (0, 1) for t in interface_tasks(study, v)}


def completed_tasks(study: Study, interface: str) -> list[dict[str, Any]]:
    """The tasks already finished in this interface. Rule previews may show only these, so a preview never shows a
    task before the participant gets to it."""
    version = {2: 0, 4: 1}.get(study.get("step", 0))  # steps 3 and 5 (0-based 2 and 4) are the interfaces
    if version is None or study.get("order", [])[version : version + 1] != [interface]:
        return []
    return interface_tasks(study, version)[: study.get("task_i", 0)]
