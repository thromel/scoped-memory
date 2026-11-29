"""Memories: building the assistant prompt, picking the likely relevant ones, and applying rules."""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import date

from .llm import ChatClient
from .prompts import Prompts
from .store import Memory

MAX_RELEVANT = 4  # memories checked for an effect per request (all memories go into the prompt)
MAX_EXTRA = 2  # memories the answer used but the relevance step missed, also checked (each adds two model calls)


def new_memory(text: str) -> Memory:
    return {"id": uuid.uuid4().hex[:8], "text": text, "saved": date.today().isoformat(), "rules": []}


def as_memories(texts: Iterable[str]) -> list[Memory]:
    return [new_memory(t) for t in texts]


def find_memory(memories: list[Memory], memory_id: str) -> Memory | None:
    return next((m for m in memories if m["id"] == memory_id), None)


def system_prompt(prompts: Prompts, memories: list[Memory]) -> str:
    if not memories:
        return prompts.get("system")
    facts = "\n".join(f"- (saved {m['saved']}) {m['text']}" for m in memories)
    return f"{prompts.get('system')}\n\n{prompts.get('memory_header')}\n{facts}\n\n{prompts.get('memory_guide')}"


def with_length_nudge(prompts: Prompts, text: str) -> str:
    return f"{text}\n\n{prompts.get('length_nudge')}"


def relevant(llm: ChatClient, prompts: Prompts, memories: list[Memory], text: str, model: str) -> list[Memory]:
    """The memories likely to bear on this request: the ones checked for an effect."""
    if len(memories) <= 1:
        return memories
    facts = "\n".join(f"[{m['id']}] {m['text']}" for m in memories)
    out = llm.complete_json(
        prompts.get("json_system"), prompts.get("relevant").format(request=text, k=MAX_RELEVANT, facts=facts), model
    )
    if out is None or not isinstance(out.get("ids"), list):  # the helper failed: fall back to all memories, not none
        return memories
    known = {m["id"] for m in memories}
    ids = [i.strip("[] ") for i in out["ids"] if isinstance(i, str)]  # facts are listed as "[id] text"
    ids = [i for i in ids if i in known][:MAX_RELEVANT]  # unknown ids must not push real ones past the limit
    return [m for m in memories if m["id"] in ids]


def used(
    llm: ChatClient, prompts: Prompts, memories: list[Memory], text: str, answer: str, model: str
) -> list[str] | None:
    """The memories this answer mentions or acts on, most important first. None when the helper failed."""
    if not memories:
        return []
    facts = "\n".join(f"[{m['id']}] {m['text']}" for m in memories)
    out = llm.complete_json(
        prompts.get("json_system"), prompts.get("used").format(request=text, facts=facts, answer=answer), model
    )
    if out is None:
        return None
    known = {m["id"] for m in memories}
    ids = (i.strip("[] ") for i in out.get("ids", []) if isinstance(i, str))
    return list(dict.fromkeys(i for i in ids if i in known))


def applied(llm: ChatClient, prompts: Prompts, memory: str, request: str, answer: str, model: str) -> bool | None:
    """The study outcome: did this answer apply this memory? None when the helper failed."""
    out = llm.complete_json(
        prompts.get("json_system"), prompts.get("applied").format(request=request, memory=memory, answer=answer), model
    )
    verdict = str((out or {}).get("applied", "")).strip().lower()
    return {"yes": True, "no": False}.get(verdict)


def match(llm: ChatClient, prompts: Prompts, rules: list[str], requests: list[str], model: str) -> set[tuple[int, int]]:
    """Pairs (request_index, rule_index), 0-based, where the rule covers the request."""
    if not rules or not requests:
        return set()
    out = llm.complete_json(
        prompts.get("json_system"),
        prompts.get("match").format(
            rules="\n".join(f"{j + 1}. {r}" for j, r in enumerate(rules)),
            requests="\n".join(f"R{i + 1}. {q}" for i, q in enumerate(requests)),
        ),
        model,
    )
    pairs = set()
    for pair in (out or {}).get("matches", []):
        try:
            i, j = int(str(pair[0]).lstrip("R")) - 1, int(pair[1]) - 1
        except (ValueError, TypeError, IndexError):
            continue
        if 0 <= i < len(requests) and 0 <= j < len(rules):
            pairs.add((i, j))
    return pairs


def covers(llm: ChatClient, prompts: Prompts, rule: str, request: str, model: str) -> bool:
    """A match confirmed on its own: the list of matches differs from run to run and fires on a shared word."""
    out = llm.complete_json(prompts.get("json_system"), prompts.get("covers").format(rule=rule, request=request), model)
    return str((out or {}).get("covers")).strip().lower() == "true"  # True or "true"


# Typical requests: shown in the rule preview, marked "example", and matched alongside a real request.
EXAMPLE_REQUESTS = [
    "Plan a Saturday evening for me this weekend.",
    "Suggest a restaurant for a family dinner on Sunday.",
    "Give me three dinner recipes for this week.",
    "Give me a weekend getaway idea.",
    "Suggest a birthday gift for a friend.",
    "Help me plan my week.",
]


def left_out_by_rules(
    llm: ChatClient, prompts: Prompts, memories: list[Memory], text: str, model: str
) -> dict[str, str]:
    """Memories that one of their rules says not to use for this request: memory id -> the rule's id.

    One matcher call per memory, in parallel. With every rule in one call the matcher gave each request to at most one
    rule, so when two memories' rules both fit, one memory slipped through: replaying the 73 multi-rule calls of four
    simulated sessions (Nov 26) against blind labels, one call left out 26 of 48 memories it should have, one call
    per memory 42 (wrongly left out on a should-apply task: 1 vs 3)."""
    with_rules = [m for m in memories if m.get("rules")]
    if not with_rules:
        return {}
    with ThreadPoolExecutor(len(with_rules)) as pool:
        found = pool.map(lambda m: _left_out_by_own_rules(llm, prompts, m, text, model), with_rules)
    return {m["id"]: rule_id for m, rule_id in zip(with_rules, found, strict=True) if rule_id}


def _left_out_by_own_rules(llm: ChatClient, prompts: Prompts, memory: Memory, text: str, model: str) -> str | None:
    """The id of the first of this memory's rules that covers the request, or None."""
    rules = memory["rules"]
    # Asked about one request alone, the matcher picks the nearest rule even when none fits (simulated sessions,
    # Nov 21: 6 of 34 matches were wrong, 1 with other requests alongside). So the examples go with it.
    requests = [text, *(q for q in EXAMPLE_REQUESTS if q != text)]
    hits = match(llm, prompts, [r["text"] for r in rules], requests, model)
    found = (rules[j]["id"] for i, j in sorted(hits) if i == 0 and covers(llm, prompts, rules[j]["text"], text, model))
    return next(found, None)
