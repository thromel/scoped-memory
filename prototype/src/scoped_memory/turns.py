"""Requests in the current session, and what each memory changed in their answers."""

from __future__ import annotations

import threading
from concurrent.futures import Future
from dataclasses import dataclass, field
from typing import Any

from .llm import ChatClient
from .prompts import Prompts
from .store import Memory

FALLBACK_LINE = "This memory changed parts of your answer. Turn it off to compare."
MAX_LINE_WORDS = 25

Effect = dict[str, Any]


@dataclass
class Turn:
    number: int
    text: str
    memories: list[Memory]  # the memories in the prompt for this answer
    left_out: list[str]  # memory ids a rule kept out
    model: str
    without: dict[str, Future[str]]  # memory id -> the answer written without that memory
    answer: str | None = None
    judged: list[Future[Effect]] = field(default_factory=list)
    effects: list[Effect] | None = None


class Turns:
    """Numbered requests since the session or phase started. One participant at a time."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._turns: dict[int, Turn] = {}
        self._counter = 0

    @property
    def current(self) -> int:
        return self._counter

    def start(self, **fields: Any) -> Turn:
        with self._lock:
            self._counter += 1
            turn = Turn(number=self._counter, **fields)
            self._turns[turn.number] = turn
            return turn

    def get(self, number: int) -> Turn | None:
        return self._turns.get(number)

    def texts(self) -> list[str]:
        """The distinct requests so far, in order."""
        return list(dict.fromkeys(t.text for t in self._turns.values()))

    def reset(self) -> None:
        with self._lock:
            self._turns.clear()
            self._counter = 0


def compare_one(llm: ChatClient, prompts: Prompts, turn: Turn, memory: Memory) -> Effect:
    """How much one memory changed the answer. Waits for the answer written without it."""
    without = turn.without[memory["id"]].result()
    out = llm.complete_json(
        prompts.get("json_system"),
        prompts.get("compare").format(request=turn.text, memory=memory["text"], answer=turn.answer, without=without),
        turn.model,
    )
    severity = (out or {}).get("severity")
    line = ((out or {}).get("line") or "").strip()
    line_ok = 0 < len(line.split()) <= MAX_LINE_WORDS
    return {
        "memory_id": memory["id"],
        "memory_text": memory["text"],
        "severity": severity if severity in ("a_lot", "detail") else "none",
        "line": line if line_ok else FALLBACK_LINE,
        "line_ok": line_ok,
        "parsed": out is not None,
        "without": without,
    }


def shown_effects(judged: list[Effect]) -> list[Effect]:
    """Memories that changed the answer: "a lot" first, then in memory order."""
    # Ordering by position in the answer (as the spec asks) needs the comparison to quote where; not done yet.
    return sorted((e for e in judged if e["severity"] != "none"), key=lambda e: e["severity"] != "a_lot")
