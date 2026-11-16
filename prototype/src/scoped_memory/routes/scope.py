"""Scoped Memory with scope_method "cards" (spec section 15): the fork under an answer, and Boundary Cards."""

from __future__ import annotations

import random
import uuid

from fastapi import APIRouter, HTTPException

from ..memory import find_memory
from ..schemas import CardLabelsIn, CardsStartIn, ForkPickIn
from ..scope import Cards, fork_for, same_situation
from ..services import ServicesDep
from ..study import all_tasks

router = APIRouter(prefix="/api", tags=["scope"])

# ponytail: in-memory, one participant at a time like Turns; card runs and forks are lost on a server restart.
FORKS: dict[int, dict | None] = {}
CARD_RUNS: dict[str, dict] = {}
SIMILAR_CACHE: dict[tuple[str, str], bool] = {}


def _cards_on(s) -> bool:
    settings = s.store.settings()
    return settings["mode"] == "changed" and settings["scope_method"] == "cards"


def _task(s, task_id: str | None) -> dict | None:
    study = s.store.study() or {}
    return all_tasks(study).get(task_id or "") if study.get("assignment") else None


def _save_example(s, memory_id: str, text: str, label: str) -> None:
    """A request the person sorted with a fork pick, kept with the memory."""
    memories = s.store.memories()
    memory = find_memory(memories, memory_id)
    if memory is not None:
        memory.setdefault("scope_examples", []).append({"text": text, "label": label})
        s.store.save_memories(memories)


@router.get("/fork/{number}")
def fork(number: int, s: ServicesDep) -> dict:
    """At most one fork for an answer: the memory that changed the recommendation most, unless the person already
    picked "with memory" for a request of the same type."""
    turn = s.turns.get(number)
    if turn is None or turn.effects is None:
        raise HTTPException(404, "No memory details for this request yet")
    if not _cards_on(s) or turn.turn_index != 1:
        return {"fork": None}
    if number in FORKS:
        return {"fork": FORKS[number]}
    memories = {m["id"]: m for m in s.store.memories()}
    order = [m["id"] for m in turn.memories]  # retrieval order breaks ties
    eligible = []
    for e in turn.effects:
        kept_before = [
            x["text"] for x in memories.get(e["memory_id"], {}).get("scope_examples", []) if x["label"] == "use"
        ]
        if not any(same_situation(s.llm, s.prompts, turn.model, turn.text, k, SIMILAR_CACHE) for k in kept_before):
            eligible.append(e)
    jobs = [
        (
            e,
            s.pool.submit(
                fork_for, s.llm, s.prompts, turn.model, turn.text, turn.answer, e["memory_text"], e["without"]
            ),
        )
        for e in eligible
    ]
    found = [(e, f.result()) for e, f in jobs]
    found = [(e, f) for e, f in found if f]
    if not found:
        FORKS[number] = None
        return {"fork": None}
    e, f = max(found, key=lambda x: (x[1]["change_strength"], -order.index(x[0]["memory_id"])))
    task = _task(s, turn.task_id)
    shown = {
        "memory_id": e["memory_id"],
        "memory_text": e["memory_text"],
        **f,
        "button_order": random.sample(["with", "without"], 2),
        "is_target_memory": bool(task and task.get("target_memory_id") == e["memory_id"]),
    }
    FORKS[number] = shown
    s.log("fork_shown", request_no=number, **shown)
    return {"fork": shown}


@router.post("/fork/{number}/pick")
def fork_pick(number: int, body: ForkPickIn, s: ServicesDep) -> dict:
    turn, shown = s.turns.get(number), FORKS.get(number)
    if turn is None or not shown or shown["memory_id"] != body.memory_id:
        raise HTTPException(404, "No fork for this request")
    s.log(
        "fork_pick",
        request_no=number,
        memory_id=body.memory_id,
        pick=body.pick,
        button_order=body.button_order,
        ms_to_pick=body.ms_to_pick,
        is_target_memory=shown["is_target_memory"],
    )
    if body.pick != "not_sure":
        _save_example(s, body.memory_id, turn.text, "use" if body.pick == "with" else "dont_use")
    return {"ok": True}


@router.post("/cards/start")
def cards_start(body: CardsStartIn, s: ServicesDep) -> dict:
    memory = find_memory(s.store.memories(), body.memory_id)
    turn = s.turns.get(body.request_no)
    if memory is None or turn is None:
        raise HTTPException(404, "No such memory or request")
    study = s.store.study() or {}
    avoid = [t["prompt"] for t in all_tasks(study).values()] if study.get("assignment") else []
    run = Cards(s.llm, s.prompts, turn.model, memory["text"], turn.text, avoid=avoid)
    cards = run.first_cards()
    sid = uuid.uuid4().hex[:8]
    CARD_RUNS[sid] = {
        "run": run,
        "memory_id": body.memory_id,
        "request_no": body.request_no,
        "cards": cards,
        "extra_done": False,
    }
    s.log(
        "cards_shown",
        request_no=body.request_no,
        memory_id=body.memory_id,
        cards_sid=sid,
        opened_from=body.opened_from,
        hypotheses=run.hypotheses,
        cards=[{"id": c["id"], "text": c["text"], "votes": c["votes"]} for c in cards],
    )
    return {"sid": sid, "request": turn.text, "cards": [{"id": c["id"], "text": c["text"]} for c in cards]}


@router.post("/cards/{sid}/labels")
def cards_labels(sid: str, body: CardLabelsIn, s: ServicesDep) -> dict:
    """Labels for every card shown so far: 2 extra cards when the labels need them, else the rule."""
    entry = CARD_RUNS.get(sid)
    if entry is None:
        raise HTTPException(404, "These cards are no longer open")
    run, cards = entry["run"], entry["cards"]
    if any(c["id"] not in body.labels for c in cards):
        raise HTTPException(422, "Label every card first")
    for c in cards:
        if c.get("label") != body.labels[c["id"]]:
            c["label"] = body.labels[c["id"]]
            s.log(
                "card_labelled",
                request_no=entry["request_no"],
                memory_id=entry["memory_id"],
                cards_sid=sid,
                card_id=c["id"],
                text=c["text"],
                label=c["label"],
                ms_to_label=body.ms.get(c["id"]),
                is_extra=bool(c.get("is_extra")),
                hypothesis_votes=c["votes"],
            )
    if not entry["extra_done"]:
        entry["extra_done"] = True
        extra = run.extra_cards(cards)
        if extra:
            cards += extra
            s.log(
                "cards_extra_shown",
                request_no=entry["request_no"],
                memory_id=entry["memory_id"],
                cards_sid=sid,
                cards=[{"id": c["id"], "text": c["text"], "votes": c["votes"]} for c in extra],
            )
            return {"extra": [{"id": c["id"], "text": c["text"]} for c in extra]}
    rule, consistent = run.induce(cards)
    cases = [{"text": run.request, "label": "dont_use"}, *({"text": c["text"], "label": c["label"]} for c in cards)]
    s.log(
        "rule_induced",
        request_no=entry["request_no"],
        memory_id=entry["memory_id"],
        cards_sid=sid,
        rule_text=rule,
        labels_consistent=consistent,
        n_retries=run.retries,
        n_cards=len(cards),
    )
    return {
        "rule": rule,
        "labels_consistent": consistent,
        "stop": [c["text"] for c in cases if c["label"] == "dont_use"],
        "keep": [c["text"] for c in cases if c["label"] == "use"],
        "cards": cases,
    }


@router.post("/cards/{sid}/skip")
def cards_skip(sid: str, s: ServicesDep) -> dict:
    entry = CARD_RUNS.pop(sid, None)
    if entry:
        s.log("cards_skipped", request_no=entry["request_no"], memory_id=entry["memory_id"], cards_sid=sid)
    return {"ok": True}
