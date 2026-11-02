"""Study 2 plan: the participant's original memories, their 12 requests in 6 pairs, which interface gets which
request set, and the items for the judgment screen. Pure functions over the saved study state."""

from __future__ import annotations

import random
from datetime import date
from typing import Any

from .config import INTERFACES
from .store import Memory

PAIR_TYPES = ("other_people", "work_or_paid", "personal_occasion")
POSITIONS = ("first", "second")

Study = dict[str, Any]
Request = dict[str, Any]


def original_memories(facts: list[str]) -> list[Memory]:
    """The step-2 facts with stable ids (m01, m02, ...), shared by both interfaces, judgments and analysis."""
    today = date.today().isoformat()
    return [{"id": f"m{i:02d}", "text": t, "saved": today, "rules": []} for i, t in enumerate(facts, 1)]


def build_requests(pairs: list[dict[str, Any]]) -> list[Request]:
    """One record per request. For each pair type, the pair entered first goes to set 1, the other to set 2."""
    seen: dict[str, int] = {}
    out = []
    for i, pair in enumerate(pairs, 1):
        seen[pair["type"]] = seen.get(pair["type"], 0) + 1
        for position in POSITIONS:
            out.append(
                {
                    "request_id": f"p{i}-{position}",
                    "pair_id": f"p{i}",
                    "pair_type": pair["type"],
                    "position": position,
                    "set": seen[pair["type"]],
                    "text": pair[position]["ask"],
                    "private_note": pair[position]["note"],
                }
            )
    return out


def set_for(study: Study, version: int) -> int:
    """The request set the interface at this position uses: Assistant A gets set 1 unless sets are swapped."""
    return 1 + (version ^ int(bool(study.get("swap"))))


def interface_requests(study: Study, version: int) -> list[Request]:
    """The six requests for one interface: the first requests of its 3 pairs, then the second ones, in pair order."""
    mine = [r for r in study.get("requests", []) if r["set"] == set_for(study, version)]
    return [r for position in POSITIONS for r in mine if r["position"] == position]


def interface_of(study: Study, version: int) -> str:
    first = study["first_interface"]
    return first if version == 0 else next(i for i in INTERFACES if i != first)


def ident_set(study: Study, phase: str) -> int:
    """Identification set for "pre" (step 4) or "post" (step 7)."""
    return 1 + ((phase == "post") ^ bool(study.get("swap_ident")))


def judgment_items(study: Study, sent: dict[str, dict[str, Any]], seed: str) -> list[dict[str, Any]]:
    """Every (request, candidate memory) pair from all requests, in a random order of requests and of memories within
    each request. sent maps request id -> {"text": as sent, "candidate_ids": [...]}; requests never sent or with no
    candidates are left out. The order is seeded by the participant code, so a resumed screen keeps it."""
    rng = random.Random(seed)
    memories = {m["id"]: m["text"] for m in study.get("original_memories", [])}
    items = []
    for r in study.get("requests", []):
        got = sent.get(r["request_id"])
        ids = [i for i in (got or {}).get("candidate_ids") or [] if i in memories]
        if not ids:
            continue
        rng.shuffle(ids)
        items.append(
            {
                "request_id": r["request_id"],
                "text": got["text"],
                "private_note": r["private_note"],
                "memories": [{"id": i, "text": memories[i]} for i in ids],
            }
        )
    rng.shuffle(items)
    return items


def shared_facts_order(facts: list[dict[str, Any]], seed: str) -> list[dict[str, Any]]:
    """The step-8 facts in a random order, each with its requests in a random order. Seeded, so a resumed screen
    keeps the same order."""
    rng = random.Random(f"shared-{seed}")
    out = [{**f, "requests": rng.sample(f["requests"], len(f["requests"]))} for f in facts]
    rng.shuffle(out)
    return out


def cell(study: Study) -> str:
    """Counterbalancing cell: first interface x request-set swap."""
    return f"{study['first_interface']}|{'swap' if study.get('swap') else 'no_swap'}"


CELLS = [f"{i}|{s}" for i in INTERFACES for s in ("no_swap", "swap")]
