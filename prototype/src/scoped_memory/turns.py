"""Requests in the current session (one conversation), and what each memory changed in their answers."""

from __future__ import annotations

import re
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
LABEL = re.compile(r"\b(?i:answer) [AB]\b")  # the comparison prompt's labels: "Answer A", not "the answer a bit"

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
    early: dict[str, Effect] = field(default_factory=dict)  # changes shown before their last check has finished
    task_id: str | None = None  # the study task this message belongs to
    turn_index: int = 1  # 1 for the request itself, 2+ for messages typed after its first answer
    prompt_versions: dict[str, str] = field(default_factory=dict)
    rule_hits: dict[str, str] = field(default_factory=dict)  # memory id -> the rule that kept it out
    no_longer: list[Memory] = field(default_factory=list)  # removed memories the relevance step would have picked
    answer: str | None = None
    shown: str | None = None  # the answer on screen if memories are switched off for it; a reply continues from it
    judged: list[Future[Effect]] = field(default_factory=list)
    extra: Future[list[Future[Effect]]] | None = None  # comparisons for memories the answer used but were not picked
    used: list[str] | None = None  # memory ids the finished answer used; None if that check failed
    effects: list[Effect] | None = None
    unchanged: list[Effect] = field(default_factory=list)  # given to the model, no meaningful change
    tags: dict[str, Any] = field(default_factory=dict)  # interface and mode when sent, for events logged later
    shown_for: tuple[str, ...] = ()  # the memories switched off in the latest regenerate request
    redo: bool = False  # answers the previous message again, replacing its answer in the conversation


class Turns:
    """Numbered messages since the session or phase started, and the conversation they form.
    Each participant has their own."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._turns: dict[int, Turn] = {}
        self._old: dict[int, Turn] = {}  # before the last reset: background work still logs against them
        self._counter = 0
        self._conversation: list[Turn] = []
        self.retrievals: dict[tuple, list[str]] = {}  # deterministic relevance step: (text, memories) -> ids

    @property
    def current(self) -> int:
        return self._counter

    def start(self, **fields: Any) -> Turn:
        with self._lock:
            self._counter += 1
            if fields.get("task_id"):  # counted here, under the lock: two sends at once got the same index (fuzz)
                fields["turn_index"] = sum(1 for t in self._turns.values() if t.task_id == fields["task_id"]) + 1
            turn = Turn(number=self._counter, **fields)
            self._turns[turn.number] = turn
            self._conversation.append(turn)
            return turn

    def current_turns(self) -> list[Turn]:
        """The messages since the last reset."""
        with self._lock:
            return list(self._turns.values())

    def latest(self) -> Turn | None:
        """The latest message since the last reset, if any."""
        return self._turns.get(self._counter)

    def get(self, number: int) -> Turn | None:
        return self._turns.get(number) or self._old.get(number)

    def history(self, task_id: str | None = None) -> list[Message]:
        """The conversation so far as chat messages, for the next answer: only this study request's messages when
        one is given (every study task starts a new conversation), else everything since New chat."""
        messages: list[Message] = []
        seen: list[Turn] = []
        for t in self.of_task(task_id) if task_id else self._conversation:
            # The replaced answer (often written with a memory since removed) is not continued from, once its
            # replacement exists (reviews, Nov 29).
            if t.redo and t.answer is not None and replaces(seen):
                messages = messages[:-2]
            seen.append(t)
            if t.answer is not None:  # a failed answer leaves nothing to continue from
                messages += [{"role": "user", "content": t.text}, {"role": "assistant", "content": t.shown or t.answer}]
        return messages

    def redo_replaces(self, task_id: str | None) -> bool:
        """Whether "Answer again" now replaces the last exchange (see replaces)."""
        return replaces(self.of_task(task_id) if task_id else self._conversation)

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
        """Forget the conversation. Numbers keep counting, so a late check or an open tab never meets another
        message under the same number (review, Nov 28)."""
        with self._lock:
            self._old |= self._turns
            self._turns = {}
            self._conversation = []


def replaces(turns: list[Turn]) -> bool:
    """A redo answers the last message again: it replaces the last exchange only if that message was answered. Failed
    redos are skipped (their retry still replaces it); a reply that failed was never answered, so the exchange before
    it stays. Compared by turn, not text: the same text sent twice is two messages."""
    for t in reversed(turns):
        if t.redo and t.answer is None:
            continue
        return t.answer is not None
    return False


def compare_one(llm: ChatClient, prompts: Prompts, turn: Turn, memory: Memory) -> Effect:
    """Whether one memory meaningfully changed the answer. Waits for the answer written without it."""
    without = turn.without[memory["id"]].result()
    if not without.strip():  # an empty answer is not an answer without the memory: the check failed (chaos run, Nov 29)
        raise ValueError("empty answer without the memory")
    out = llm.complete_json(
        prompts.get("json_system"),
        prompts.get("compare").format(request=turn.context, memory=memory["text"], answer=turn.answer, without=without),
        turn.model,
    )
    if out is None:  # two unreadable replies: unknown, not "no meaningful change" (routes/chat.py _compare)
        raise ValueError("comparison reply could not be read")
    severity = out.get("severity")
    severity = severity if severity in ("a_lot", "detail") else "no_meaningful_change"
    quotes = [q for k in ("a_quote", "other_quote") if (q := str((out or {}).get(k) or "").strip())]
    quote = quotes[0] if quotes else ""
    line = ((out or {}).get("line") or "").strip()

    def shown_line(sev: str) -> str:
        # "ANSWER A/B" are the comparison prompt's own labels; a line that repeats them gets the fallback line.
        ok = (sev != "no_meaningful_change" and 0 < len(line.split()) <= MAX_LINE_WORDS
              and not LABEL.search(line))  # fmt: skip
        return line if ok else FALLBACK_LINE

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

        def show_early() -> str:
            # The last check writes a whole new answer and rarely overturns the first two (9 of 87, Nov 20), so the
            # change is shown now and withdrawn if that check fails.
            turn.early[memory["id"]] = {
                "memory_id": memory["id"],
                "memory_text": memory["text"],
                "quote": quote,
                "severity": severity,
                "line": shown_line(severity),
                "without": without,
            }
            return has(again())

        again = turn.again.get(memory["id"])
        steps = (
            ("without", lambda: has(without), "no"),
            ("follows", follows, "yes"),
            ("without_again", show_early if again else None, "no"),
        )
        # The comparison's first quote is sometimes a part the other answer happens to share while the memory's real
        # change is elsewhere (simulated sessions, Nov 21), so its second quote gets the same checks if the first fails.
        check, held = {}, False
        for i, candidate in enumerate(quotes):
            quote, held = candidate, True  # the checks read "quote" when they run
            for name, ask, want in steps:
                if ask is None:
                    continue
                key = name if i == 0 else f"{name}_2"
                check[key] = ask()
                if check[key] is None:  # a step that could not be read: unknown, not a failed check
                    raise ValueError(f"{key} check reply could not be read")
                if str(check[key]).strip().lower().rstrip(".") != want:  # "No." from the model is still "no"
                    held = False
                    break
            if held:
                break
        if not held:
            severity, quote = "no_meaningful_change", quotes[0] if quotes else ""
    line_ok = severity != "no_meaningful_change" and shown_line(severity) == line
    shown = line if line_ok else FALLBACK_LINE
    if severity != "no_meaningful_change" and quotes and quote != quotes[0]:
        # The comparison's line describes its first quote, which did not hold up; say what did (if it is short).
        said = f'I wrote "{quote.rstrip(".")}" because of this memory.'
        line_ok, shown = False, said if len(quote.split()) <= MAX_LINE_WORDS else FALLBACK_LINE
    return {
        "memory_id": memory["id"],
        "memory_text": memory["text"],
        "severity": severity,
        "line": shown,
        "line_ok": line_ok,
        "quote": quote,  # the part of the answer the change is in, for the highlight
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
