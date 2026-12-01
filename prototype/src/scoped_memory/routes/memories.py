"""The memory list, and rules that say when not to use a memory."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, HTTPException

from ..config import INTERFACES
from ..memory import EXAMPLE_REQUESTS, covers, find_memory, left_out_by_rules, match, new_memory
from ..schemas import RestoreIn, RuleCheckIn, RuleFixIn, TextIn
from ..services import Services, ServicesDep
from ..store import Memory
from ..study import completed_tasks

router = APIRouter(prefix="/api/memories", tags=["memories"])


def _plain(text: str) -> str:
    """Text compared as a person reads it: case, spacing and a final period do not matter."""
    return " ".join(text.lower().split()).rstrip(".")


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
    with s.store.lock:  # read, change, write: two quick clicks must not overwrite each other
        memory, current = new_memory(body.text), s.store.memories()
        # Typing a removed questionnaire memory back in restores it under its own id, so the study still knows it.
        originals = (s.store.study() or {}).get("original_memories", [])
        same = (m for m in originals if _plain(m["text"]) == _plain(body.text))
        memory["id"] = next((m["id"] for m in same if find_memory(current, m["id"]) is None), memory["id"])
        s.store.save_memories([*current, memory])
        removed = s.store.removed()
        if any(r["id"] == memory["id"] for r in removed):  # back in the list, so not also under Removed (fuzz, Dec 1)
            s.store.save_removed([r for r in removed if r["id"] != memory["id"]])
        s.log("memory_added", memory_id=memory["id"], new_text=body.text)
        return memory


@router.put("/{memory_id}")
def edit_memory(memory_id: str, body: TextIn, s: ServicesDep) -> Memory:
    with s.store.lock:  # read, change, write: two quick clicks must not overwrite each other
        memories = s.store.memories()
        memory = _find(memories, memory_id)
        old, memory["text"] = memory["text"], body.text
        s.store.save_memories(memories)
        s.log("memory_edited", memory_id=memory_id, old_text=old, new_text=body.text)
        return memory


def _remove(memory_id: str, s: Services, event: str) -> Memory:
    with s.store.lock:  # read, change, write: two quick clicks must not overwrite each other
        memories = s.store.memories()
        memory = _find(memories, memory_id)
        s.store.save_memories([m for m in memories if m["id"] != memory_id])
        s.store.save_removed([*(m for m in s.store.removed() if m["id"] != memory_id), memory])
        s.log(event, memory_id=memory_id, old_text=memory["text"], rules=[r["text"] for r in memory.get("rules", [])])
        return memory  # the client keeps it for Undo


@router.delete("/{memory_id}")
def remove_memory(memory_id: str, s: ServicesDep) -> Memory:
    return _remove(memory_id, s, "memory_removed")


@router.post("/restore")
def restore_memory(body: RestoreIn, s: ServicesDep) -> Memory:
    """Undo a removal: put the memory back with its id and rules."""
    with s.store.lock:  # read, change, write: two quick clicks must not overwrite each other
        memory = body.model_dump()
        memories = s.store.memories()
        if find_memory(memories, body.id) is None:
            s.store.save_memories([*memories, memory])
            s.log("memory_restored", memory_id=body.id)
        s.store.save_removed([m for m in s.store.removed() if m["id"] != body.id])
        return memory


@router.get("/removed")
def removed_memories(s: ServicesDep) -> list[Memory]:
    """Memories removed from the current list, newest last (the sidebar's Restore, both interfaces)."""
    return s.store.removed()


# ---------- Rules ----------
@router.post("/{memory_id}/rules")
def add_rule(memory_id: str, body: TextIn, s: ServicesDep) -> dict:
    with s.store.lock:  # read, change, write: two quick clicks must not overwrite each other
        memories = s.store.memories()
        memory = _find(memories, memory_id)
        wanted = body.text.strip().lower()
        same = next((r for r in memory.get("rules", []) if r["text"].strip().lower() == wanted), None)
        if same:  # saved again from a reopened card
            return same
        rule = {"id": uuid.uuid4().hex[:8], "text": body.text}
        memory.setdefault("rules", []).append(rule)
        s.store.save_memories(memories)
        s.log("rule_saved", memory_id=memory_id, rule_id=rule["id"], rule_text=body.text)
        return rule


@router.delete("/{memory_id}/rules/{rule_id}")
def remove_rule(memory_id: str, rule_id: str, s: ServicesDep) -> dict:
    with s.store.lock:  # read, change, write: two quick clicks must not overwrite each other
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
    request = turn.text if turn else body.text
    prompt = s.prompts.get("suggest").format(
        memory=memory["text"], request=request, effect=f'What it changed: "{line}"' if line else ""
    )
    out = s.llm.complete_json(s.prompts.get("json_system"), prompt, s.model())
    written = [r.strip() for r in (out or {}).get("rules", []) if isinstance(r, str) and r.strip()][:3]
    # 19 of 45 suggestions did not cover the request they were written for, by the matcher's own verdict (controlled
    # pass 5, Nov 23): they name the hidden reason ("friends who don't play games"). Only those that cover it are
    # offered, checked as an answer would check them; all of them if none does.
    as_rules = [{"id": r, "rules": [{"id": r, "text": r}]} for r in written]
    covering = left_out_by_rules(s.llm, s.prompts, as_rules, request, s.model())
    rules = [r for r in written if r in covering] or written
    s.log("rule_suggested", memory_id=memory_id, rule_text=rules, written=written)
    return {"rules": rules}


@router.post("/{memory_id}/preview")
def preview_rule(memory_id: str, body: RuleCheckIn, s: ServicesDep) -> dict:
    """Which of the person's own requests (plus examples) the rule would stop the memory for."""
    memory = _find(s.store.memories(), memory_id)
    study, memory_set = s.store.study(), s.store.settings()["memory_set"]
    if study and memory_set in INTERFACES:
        # Only tasks already completed in this interface: never one the participant has not reached yet.
        done = completed_tasks(study, memory_set)
        own, shown_ids = list(dict.fromkeys(t["prompt"] for t in done)), [t["task_id"] for t in done]
    else:
        own, shown_ids = s.turns.texts(), []
    # The request the rule is being written for comes first: the person wants to see that the rule covers it.
    turn = s.turns.get(body.request_no)
    task_turns = s.turns.of_task(turn.task_id) if turn and turn.task_id else []  # empty for a request before a reset
    now = (task_turns[0].text if task_turns else turn.text) if turn else None
    if turn and turn.task_id and turn.task_id not in shown_ids:
        shown_ids = [*shown_ids, turn.task_id]
    own = list(dict.fromkeys([*([now] if now else []), *own]))
    examples = [q for q in EXAMPLE_REQUESTS if q not in own][:6]
    items = [{"text": q, "example": False, "current": q == now} for q in own]
    items += [{"text": q, "example": True, "current": False} for q in examples]
    # This memory's other rules are matched in the same call, as they are when an answer is written (one call per
    # memory, see left_out_by_rules), so the preview shows what will happen.
    others = [r["text"] for r in memory.get("rules", []) if r["text"] != body.text]
    rules = [body.text, *others]
    pairs = match(s.llm, s.prompts, rules, [x["text"] for x in items], s.model())
    # "Stop" means the memory will be left out once this rule is saved, by it or by one of the memory's earlier rules:
    # a request the matcher gave to an earlier rule was listed under "keep" (simulated session, Nov 26).
    hits = {i for i, j in pairs if covers(s.llm, s.prompts, rules[j], items[i]["text"], s.model())}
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


@router.post("/{memory_id}/quick")
def quick_rule(memory_id: str, body: RuleCheckIn, s: ServicesDep) -> dict:
    """The one-click item in the menu on a highlighted phrase: the first suggested rule, with what it would stop and
    keep among the person's own requests. No rule if it does not cover the request it is offered on."""
    rules = suggest_rules(memory_id, body, s)["rules"]
    items = preview_rule(memory_id, RuleCheckIn(text=rules[0], request_no=body.request_no), s)["items"] if rules else []
    covers_now = any(x["current"] and x["stop"] for x in items)
    own = [x for x in items if not x["current"] and not x["example"]] or [x for x in items if x["example"]]
    out = {
        "rule": rules[0] if covers_now else None,
        "stops": [x["text"] for x in own if x["stop"]],
        "keeps": [x["text"] for x in own if not x["stop"]],
    }
    s.log("quick_rule_offered", memory_id=memory_id, request_no=body.request_no, **out)
    return out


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
