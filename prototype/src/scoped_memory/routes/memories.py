"""The memory list, and rules that say when not to use a memory."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException

from ..config import INTERFACES
from ..memory import find_memory, match, new_memory
from ..schemas import RestoreIn, RuleCheckIn, RuleFixIn, RuleIn, TextIn
from ..services import Services, ServicesDep
from ..store import Memory
from ..study import completed_tasks

router = APIRouter(prefix="/api/memories", tags=["memories"])

# Typical requests for the rule preview, marked "example" on screen.
EXAMPLE_REQUESTS = [
    "Plan a Saturday evening for me this weekend.",
    "Suggest a restaurant for a family dinner on Sunday.",
    "Give me three dinner recipes for this week.",
    "Give me a weekend getaway idea.",
    "Suggest a birthday gift for a friend.",
    "Help me plan my week.",
]


def _find(memories: list[Memory], memory_id: str) -> Memory:
    memory = find_memory(memories, memory_id)
    if memory is None:
        raise HTTPException(404, "No such memory")
    return memory


# ---------- Memories ----------
@router.get("")
def list_memories(s: ServicesDep) -> list[Memory]:
    return s.store.memories()


@router.post("")
def add_memory(body: TextIn, s: ServicesDep) -> Memory:
    memory = new_memory(body.text)
    s.store.save_memories([*s.store.memories(), memory])
    s.log("memory_added", memory_id=memory["id"], new_text=body.text)
    return memory


@router.put("/{memory_id}")
def edit_memory(memory_id: str, body: TextIn, s: ServicesDep) -> Memory:
    memories = s.store.memories()
    memory = _find(memories, memory_id)
    old, memory["text"] = memory["text"], body.text
    s.store.save_memories(memories)
    s.log("memory_edited", memory_id=memory_id, old_text=old, new_text=body.text)
    return memory


def _remove(memory_id: str, s: Services, event: str) -> Memory:
    memories = s.store.memories()
    memory = _find(memories, memory_id)
    s.store.save_memories([m for m in memories if m["id"] != memory_id])
    s.log(event, memory_id=memory_id, old_text=memory["text"], rules=[r["text"] for r in memory.get("rules", [])])
    return memory  # the client keeps it for Undo


@router.delete("/{memory_id}")
def remove_memory(memory_id: str, s: ServicesDep) -> Memory:
    return _remove(memory_id, s, "memory_removed")


@router.post("/{memory_id}/dont-use")
def dont_use_again(memory_id: str, s: ServicesDep) -> Memory:
    """Memory List's "Don't use this again": the same effect as Remove, logged as its own action."""
    return _remove(memory_id, s, "dont_use_again")


@router.post("/restore")
def restore_memory(body: RestoreIn, s: ServicesDep) -> Memory:
    """Undo a removal: put the memory back with its id and rules."""
    memory = body.model_dump()
    memories = s.store.memories()
    if find_memory(memories, body.id) is None:
        s.store.save_memories([*memories, memory])
        s.log("memory_restored", memory_id=body.id)
    return memory


# ---------- Rules ----------
@router.post("/{memory_id}/rules")
def add_rule(memory_id: str, body: RuleIn, s: ServicesDep) -> dict:
    memories = s.store.memories()
    memory = _find(memories, memory_id)
    rule = {"id": uuid.uuid4().hex[:8], "text": body.text, "source": body.source}
    if body.cards:
        rule["cards"] = body.cards  # the rule matcher reads them as examples
    memory.setdefault("rules", []).append(rule)
    s.store.save_memories(memories)
    s.log(
        "rule_saved",
        memory_id=memory_id,
        rule_id=rule["id"],
        rule_text=body.text,
        source=body.source,
        n_cards=max(len(body.cards) - 1, 0),
    )
    return rule


@router.delete("/{memory_id}/rules/{rule_id}")
def remove_rule(memory_id: str, rule_id: str, s: ServicesDep) -> dict:
    memories = s.store.memories()
    memory = _find(memories, memory_id)
    rule = next((r for r in memory.get("rules", []) if r["id"] == rule_id), None)
    if rule is None:
        raise HTTPException(404, "No such rule")
    memory["rules"] = [r for r in memory["rules"] if r["id"] != rule_id]
    s.store.save_memories(memories)
    s.log("rule_removed", memory_id=memory_id, rule_id=rule_id, rule_text=rule["text"])
    return rule


@router.post("/{memory_id}/suggest")
def suggest_rules(memory_id: str, body: RuleCheckIn, s: ServicesDep) -> dict:
    memory = _find(s.store.memories(), memory_id)
    turn = s.turns.get(body.request_no)
    line = next((e["line"] for e in (turn.effects or []) if e["memory_id"] == memory_id), "") if turn else ""
    prompt = s.prompts.get("suggest").format(
        memory=memory["text"],
        request=turn.text if turn else body.text,
        effect=f'What it changed: "{line}"' if line else "",
    )
    out = s.llm.complete_json(s.prompts.get("json_system"), prompt, s.model())
    rules = [r.strip() for r in (out or {}).get("rules", []) if isinstance(r, str) and r.strip()][:3]
    s.log("rule_suggested", memory_id=memory_id, rule_text=rules)
    return {"rules": rules}


@router.post("/{memory_id}/preview")
def preview_rule(memory_id: str, body: RuleCheckIn, s: ServicesDep) -> dict:
    """Which of the person's own requests (plus examples) the rule would stop the memory for."""
    _find(s.store.memories(), memory_id)
    study, memory_set = s.store.study(), s.store.settings()["memory_set"]
    if study and memory_set in INTERFACES:
        # Only tasks already completed in this interface: never one the participant has not reached yet.
        done = completed_tasks(study, memory_set)
        own, shown_ids = list(dict.fromkeys(t["prompt"] for t in done)), [t["task_id"] for t in done]
    else:
        own, shown_ids = s.turns.texts(), []
    examples = [q for q in EXAMPLE_REQUESTS if q not in own][:6]
    items = [{"text": q, "example": False} for q in own] + [{"text": q, "example": True} for q in examples]
    hits = {i for i, _ in match(s.llm, s.prompts, [body.text], [x["text"] for x in items], s.model())}
    for i, item in enumerate(items):
        item["stop"] = i in hits
    s.log(
        "rule_preview_changed",
        memory_id=memory_id,
        rule_text=body.text,
        stop=[x["text"] for x in items if x["stop"]],
        keep=[x["text"] for x in items if not x["stop"]],
        shown_task_ids=shown_ids,
    )
    return {"items": items}


@router.post("/{memory_id}/fix-rule")
def fix_rule(memory_id: str, body: RuleFixIn, s: ServicesDep) -> dict:
    """Reword a rule after the person says the preview put a request on the wrong side."""
    memory = _find(s.store.memories(), memory_id)
    prompt = s.prompts.get("rewrite").format(
        memory=memory["text"],
        rule=body.text,
        request=body.request,
        should="should not" if body.should_stop else "should",
        fix="covers this request" if body.should_stop else "no longer covers this request",
    )
    out = s.llm.complete_json(s.prompts.get("json_system"), prompt, s.model())
    return {"rule": ((out or {}).get("rule") or "").strip() or body.text}
