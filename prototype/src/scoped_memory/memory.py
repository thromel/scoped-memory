"""Memories: building the assistant prompt, retrieving the relevant ones, and applying rules."""

from __future__ import annotations

import uuid
from collections.abc import Iterable, Sequence
from datetime import date

from .llm import ChatClient
from .prompts import Prompts
from .store import Memory

MAX_RELEVANT = 4  # products retrieve a few memories per request rather than inserting all of them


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
    """The memories worth putting in the prompt for this request (the retrieval step memory products use)."""
    if len(memories) <= 1:
        return memories
    facts = "\n".join(f"[{m['id']}] {m['text']}" for m in memories)
    out = llm.complete_json(
        prompts.get("json_system"), prompts.get("relevant").format(request=text, k=MAX_RELEVANT, facts=facts), model
    )
    if out is None:  # the helper failed: fall back to all memories rather than none
        return memories
    ids = [i for i in out.get("ids", []) if isinstance(i, str)][:MAX_RELEVANT]
    return [m for m in memories if m["id"] in ids]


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


def with_cards(rule: str, cases: Sequence[dict]) -> str:
    """The rule as the matcher sees it once it has labelled cards: the cards are its examples."""
    dont = "; ".join(f'"{c["text"]}"' for c in cases if c["label"] == "dont_use")
    use = "; ".join(f'"{c["text"]}"' for c in cases if c["label"] == "use")
    examples = [
        f"It covers requests like {dont}" if dont else "",
        f"It does not cover requests like {use}" if use else "",
    ]
    examples = [e for e in examples if e]
    return f"{rule} ({'. '.join(examples)})" if examples else rule


def left_out_by_rules(
    llm: ChatClient, prompts: Prompts, memories: list[Memory], text: str, model: str
) -> dict[str, str]:
    """Memories that one of their rules says not to use for this request: memory id -> the rule's id."""
    rules = [(m["id"], r) for m in memories for r in m.get("rules", [])]
    hits = match(llm, prompts, [with_cards(r["text"], r.get("cards", [])) for _, r in rules], [text], model)
    return {rules[j][0]: rules[j][1]["id"] for _, j in sorted(hits)}
