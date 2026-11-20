"""Requests in the current session (one conversation), and what each memory changed in their answers."""

from __future__ import annotations

import threading
from collections.abc import Callable
from concurrent.futures import Future
from dataclasses import dataclass, field
from typing import Any

from .llm import ChatClient, Message
from .prompts import Prompts
from .store import Memory

FALLBACK_LINE = "This memory changed parts of your answer. Turn it off to compare."
MAX_LINE_WORDS = 25

Effect = dict[str, Any]


@dataclass
class Turn:
    number: int
    text: str
    context: str  # what retrieval and the comparison see: this study request's messages so far, or just text
    memories: list[Memory]  # the memories in the prompt for this answer
    checked: list[Memory]  # checked for an effect: the likely ones, the target on study tasks, and any the answer used
    left_out: list[str]  # memory ids a rule kept out
    model: str
    history: list[Message]  # the conversation before this message
    without: dict[str, Future[str]]  # memory id -> the answer written without that memory
    again: dict[str, Callable[[], str]] = field(default_factory=dict)  # writes another answer without that memory
    task_id: str | None = None  # the study task this message belongs to
    turn_index: int = 1  # 1 for the request itself, 2+ for messages typed after its first answer
    prompt_versions: dict[str, str] = field(default_factory=dict)
    rule_hits: dict[str, str] = field(default_factory=dict)  # memory id -> the rule that kept it out
    no_longer: list[Memory] = field(default_factory=list)  # removed memories the relevance step would have picked
    answer: str | None = None
    judged: list[Future[Effect]] = field(default_factory=list)
    extra: Future[list[Future[Effect]]] | None = None  # comparisons for memories the answer used but were not picked
    used: list[str] | None = None  # memory ids the finished answer used; None if that check failed
    effects: list[Effect] | None = None
    unchanged: list[Effect] = field(default_factory=list)  # given to the model, no meaningful change


class Turns:
    """Numbered messages since the session or phase started, and the conversation they form.
    Each participant has their own."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._turns: dict[int, Turn] = {}
        self._counter = 0
        self._conversation: list[Turn] = []
        self.retrievals: dict[tuple, list[str]] = {}  # deterministic relevance step: (text, memories) -> ids

    @property
    def current(self) -> int:
        return self._counter

    def start(self, **fields: Any) -> Turn:
        with self._lock:
            self._counter += 1
            turn = Turn(number=self._counter, **fields)
            self._turns[turn.number] = turn
            self._conversation.append(turn)
            return turn

    def get(self, number: int) -> Turn | None:
        return self._turns.get(number)

    def history(self, task_id: str | None = None) -> list[Message]:
        """The conversation so far as chat messages, for the next answer: only this study request's messages when
        one is given (every study task starts a new conversation), else everything since New chat."""
        messages: list[Message] = []
        for t in self.of_task(task_id) if task_id else self._conversation:
            if t.answer is not None:  # a failed answer leaves nothing to continue from
                messages += [{"role": "user", "content": t.text}, {"role": "assistant", "content": t.answer}]
        return messages

    def of_task(self, task_id: str) -> list[Turn]:
        return [t for t in self._turns.values() if t.task_id == task_id]

    def new_conversation(self) -> None:
        with self._lock:
            self._conversation = []
            self.retrievals = {}

    def texts(self) -> list[str]:
        """The distinct requests so far, in order."""
        return list(dict.fromkeys(t.text for t in self._turns.values()))

    def reset(self) -> None:
        with self._lock:
            self._turns.clear()
            self._counter = 0
            self._conversation = []


def compare_one(llm: ChatClient, prompts: Prompts, turn: Turn, memory: Memory) -> Effect:
    """Whether one memory meaningfully changed the answer. Waits for the answer written without it."""
    without = turn.without[memory["id"]].result()
    out = llm.complete_json(
        prompts.get("json_system"),
        prompts.get("compare").format(request=turn.context, memory=memory["text"], answer=turn.answer, without=without),
        turn.model,
    )
    severity = (out or {}).get("severity")
    severity = severity if severity in ("a_lot", "detail") else "no_meaningful_change"
    quote = str((out or {}).get("a_quote") or "").strip()
    check = None
    if severity != "no_meaningful_change":
        # Two answers to the same request differ by chance, so one comparison is not evidence (noise check, Nov 19:
        # with nothing removed it still found a change in 106 of 131 checks). A change counts only if the answer
        # without the memory lacks it, it follows from the memory, and a second answer without the memory lacks it
        # too. Cheapest first; the first failure stops. (Until Nov 20 the middle step asked whether a second answer
        # with the memory had the same detail; that hid about half of the real effects.)
        def has(other: str) -> str | None:
            asked = prompts.get("verify").format(without=other, quote=quote)
            return (llm.complete_json(prompts.get("json_system"), asked, turn.model) or {}).get("has")

        def follows() -> str | None:
            asked = prompts.get("follows").format(request=turn.context, memory=memory["text"], quote=quote)
            return (llm.complete_json(prompts.get("json_system"), asked, turn.model) or {}).get("follows")

        again = turn.again.get(memory["id"])
        steps = (
            ("without", lambda: has(without), "no"),
            ("follows", follows, "yes"),
            ("without_again", (lambda: has(again())) if again else None, "no"),
        )
        check, held = {}, bool(quote)
        for name, ask, want in steps if quote else ():
            if ask is None:
                continue
            check[name] = ask()
            if check[name] != want:
                held = False
                break
        if not held:
            severity = "no_meaningful_change"
    line = ((out or {}).get("line") or "").strip()
    # "ANSWER A/B" are the comparison prompt's own labels; a line that repeats them gets the fallback line.
    line_ok = severity != "no_meaningful_change" and 0 < len(line.split()) <= MAX_LINE_WORDS and "ANSWER" not in line
    return {
        "memory_id": memory["id"],
        "memory_text": memory["text"],
        "severity": severity,
        "line": line if line_ok else FALLBACK_LINE,
        "line_ok": line_ok,
        "parsed": out is not None,
        "raw": out,  # the comparison output as returned, for the log
        "verify": check,  # which other answers have the change too (see above); None if no change was found
        "without": without,
    }


def unchanged_effects(judged: list[Effect]) -> list[Effect]:
    """Memories given to the model that made no meaningful change ("Used, no clear change")."""
    return [e for e in judged if e["severity"] == "no_meaningful_change"]


def shown_effects(judged: list[Effect]) -> list[Effect]:
    """Memories that changed the answer: "a lot" first, then in memory order."""
    # Ordering by position in the answer (as the spec asks) needs the comparison to quote where; not done yet.
    changed = (e for e in judged if e["severity"] != "no_meaningful_change")
    return sorted(changed, key=lambda e: e["severity"] != "a_lot")
