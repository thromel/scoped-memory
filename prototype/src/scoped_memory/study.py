"""Study plan: the participant's original memories, their request pairs, the judgment items, which 6 pairs are used
and which interface gets which. Pure functions over the saved study state."""

from __future__ import annotations

import random
from datetime import date
from typing import Any

from .config import INTERFACES
from .store import Memory

PAIR_TYPES = ("other_people", "work_or_paid", "personal_occasion")
POSITIONS = ("first", "second")

# Counterbalancing cells: first interface x request-set swap.
CELLS = {
    1: ("memory_list", False),
    2: ("memory_list", True),
    3: ("scoped_memory", False),
    4: ("scoped_memory", True),
}

Study = dict[str, Any]
Request = dict[str, Any]


def original_memories(facts: list[str]) -> list[Memory]:
    """The step-2 facts with stable ids (m01, m02, ...), shared by both interfaces, judgments and analysis."""
    today = date.today().isoformat()
    return [{"id": f"m{i:02d}", "text": t, "saved": today, "rules": []} for i, t in enumerate(facts, 1)]


def snapshot(study: Study) -> list[Memory]:
    """The original memories as they were when the candidates were computed (step 3). All scoring reads these, never
    an interface's edited store."""
    return study.get("memory_snapshot") or study.get("original_memories", [])


def build_requests(pairs: list[dict[str, Any]]) -> list[Request]:
    """One record per request, in entry order."""
    return [
        {
            "request_id": f"p{i}-{position}",
            "pair_id": f"p{i}",
            "pair_type": pair["type"],
            "position": position,
            "text": pair[position]["ask"],
            "private_note": pair[position]["note"],
        }
        for i, pair in enumerate(pairs, 1)
        for position in POSITIONS
    ]


def judgments_of(study: Study, phase: str) -> dict[tuple[str, str], str]:
    """(request id, memory id) -> yes | no | unsure, for one phase."""
    return {(j["request_id"], j["memory_id"]): j["judgment"] for j in study.get("judgments", []) if j["phase"] == phase}


def judgment_items(study: Study, phase: str) -> list[dict[str, Any]]:
    """The (request, candidate memory) items still to judge in this phase: all requests before the task, the 12
    selected ones after. Requests and memories in a random order, seeded per participant and phase, so a resumed
    screen keeps it and the two phases differ."""
    rng = random.Random(f"{study['created']}-{phase}")
    texts = {m["id"]: m["text"] for m in snapshot(study)}
    done = judgments_of(study, phase)
    selected = set(selected_pairs(study))
    items = []
    for r in study.get("requests", []):
        if phase == "after" and r["pair_id"] not in selected:
            continue
        ids = [i for i in study.get("candidates", {}).get(r["request_id"], []) if i in texts]
        rng.shuffle(ids)
        left = [{"id": i, "text": texts[i]} for i in ids if (r["request_id"], i) not in done]
        items.append({"request_id": r["request_id"], "text": r["text"], "private_note": r["private_note"],
                      "memories": left, "total": len(ids)})  # fmt: skip
    rng.shuffle(items)
    return [i for i in items if i["total"]]


def select_pairs(study: Study) -> dict[str, Any]:
    """Choose 2 eligible pairs of each type, one for each interface. A pair is eligible if its second request has at
    least one candidate judged No and one judged Yes before the task. Within a type, the pair with more No items on
    its second request wins; ties go to entry order. Of the two chosen, the one entered first goes to set 1."""
    before = judgments_of(study, "before")
    candidates = study.get("candidates", {})
    pairs: dict[str, dict[str, Any]] = {}
    for order, pair_id in enumerate(dict.fromkeys(r["pair_id"] for r in study.get("requests", []))):
        second = f"{pair_id}-second"
        votes = [before.get((second, m)) for m in candidates.get(second, [])]
        no, yes = votes.count("no"), votes.count("yes")
        pairs[pair_id] = {
            "pair_id": pair_id,
            "pair_type": next(r["pair_type"] for r in study["requests"] if r["pair_id"] == pair_id),
            "order": order,
            "no_items": no,
            "eligible": no > 0 and yes > 0,
            "set": None,
            "reason_not_selected": " and ".join(
                [f"no candidate judged {v}" for v, n in (("No", no), ("Yes", yes)) if not n]
            ),
        }
    missing = []
    for kind in PAIR_TYPES:
        ranked = sorted((p for p in pairs.values() if p["pair_type"] == kind and p["eligible"]),
                        key=lambda p: (-p["no_items"], p["order"]))  # fmt: skip
        if len(ranked) < 2:
            missing.append(kind)
            continue
        chosen = sorted(ranked[:2], key=lambda p: p["order"])
        for number, p in enumerate(chosen, 1):
            p["set"] = number
        for p in ranked[2:]:
            p["reason_not_selected"] = "eligible, but two pairs of this type had more No items or came first"
    for p in pairs.values():
        if p["eligible"] and p["set"] is None and not p["reason_not_selected"]:
            p["reason_not_selected"] = "selection failed for this type"
    return {"ok": not missing, "missing": missing, "pairs": list(pairs.values())}


def selected_pairs(study: Study) -> dict[str, int]:
    """Selected pair id -> request set (1 or 2), once selection has succeeded."""
    selection = study.get("selection") or {}
    if not selection.get("ok"):
        return {}
    return {p["pair_id"]: p["set"] for p in selection["pairs"] if p["set"]}


def set_for(study: Study, version: int) -> int:
    """The request set the interface at this position uses: Assistant A gets set 1 unless sets are swapped."""
    return 1 + (version ^ int(bool(study.get("swap"))))


def interface_requests(study: Study, version: int) -> list[Request]:
    """The six requests for one interface: the first requests of its 3 pairs, then the second ones, in pair order."""
    sets = selected_pairs(study)
    mine = [r for r in study.get("requests", []) if sets.get(r["pair_id"]) == set_for(study, version)]
    return [r for position in POSITIONS for r in mine if r["position"] == position]


def interface_of(study: Study, version: int) -> str:
    first = study["first_interface"]
    return first if version == 0 else next(i for i in INTERFACES if i != first)


def completed_requests(study: Study, interface: str) -> list[Request]:
    """The requests already finished (Next request pressed) in this interface. Rule previews may show only these, so a
    preview never shows a request before the participant gets to it."""
    version = study.get("step", 0) - 4  # steps 5 and 6 (0-based 4 and 5) are the two interfaces
    if version not in (0, 1) or study.get("order", [])[version : version + 1] != [interface]:
        return []
    return interface_requests(study, version)[: study.get("req_i", 0)]


def interface_of_request(study: Study) -> dict[str, str]:
    """Request id -> the interface it is used in (selected pairs only)."""
    return {r["request_id"]: interface_of(study, v) for v in (0, 1) for r in interface_requests(study, v)}
