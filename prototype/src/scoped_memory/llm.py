"""Model clients: Aleph (OpenAI-compatible chat completions) and a mock for tests and offline work."""

from __future__ import annotations

import contextlib
import json
import random
import re
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Iterator, Sequence
from typing import Any

Message = dict[str, str]  # {"role": "user" | "assistant", "content": ...}
_thread = threading.local()


def mark_background() -> None:
    """Mark this thread's model calls as background work (effect checks), which leaves room for calls a participant
    is waiting on: their answer and the steps before it."""
    _thread.background = True


def _close(raw: str, start: int) -> int:
    """Where the brace opened at start closes, counting braces (strings are not special: a rough bound is enough)."""
    depth = 0
    for j in range(start, len(raw)):
        depth += {"{": 1, "}": -1}.get(raw[j], 0)
        if depth == 0:
            return j
    return len(raw)


def parse_json_object(raw: str) -> dict[str, Any] | None:
    """The first {...} object in a model reply, or None. Each "{" is tried in turn: a greedy "{.*}" ran to the last "}"
    and lost a valid object when the prose around it had braces too (review, Nov 29)."""
    decoder, value, i, skip_to = json.JSONDecoder(), None, raw.find("{"), -1
    while i != -1:
        if i > skip_to:  # not inside an object that failed: its inner {...} is not the answer (retry instead)
            try:
                value = decoder.raw_decode(raw, i)[0]
                break
            except json.JSONDecodeError:
                skip_to = _close(raw, i)
        i = raw.find("{", i + 1)
    if value is None:
        return None
    return value if isinstance(value, dict) else None


class ChatClient:
    """Interface shared by the real and mock clients."""

    def stream(
        self, system: str, user: str, model: str, *, temperature: float = 0.7, history: Sequence[Message] = ()
    ) -> Iterator[str]:
        raise NotImplementedError

    def complete(
        self,
        system: str,
        user: str,
        model: str,
        *,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        history: Sequence[Message] = (),
    ) -> str:
        """One reply. history is the conversation before user, oldest first."""
        raise NotImplementedError

    def complete_json(self, system: str, user: str, model: str) -> dict[str, Any] | None:
        """A JSON-only helper call, retried once if the reply does not parse."""
        for _ in range(2):
            out = parse_json_object(self.complete(system, user, model, temperature=0))  # deterministic helpers
            if out is not None:
                return out
        return None


class AlephClient(ChatClient):
    """Calls to the Aleph server, at most max_calls at once across all participants. Until Nov 16 calls ran one at a
    time, because the server batched concurrent requests and batching changed temperature-0 answers. Since Nov 17 the
    server gives different answers to the same request anyway, so the outcome is judged on one answer (score.py) and
    calls can overlap; the limit and the pacing keep a group session from flooding the shared server."""

    def __init__(
        self, base_url: str, api_key: str, timeout: float = 120, max_calls: int = 14, per_second: float = 4
    ) -> None:
        self.max_calls = max_calls
        self._lock = threading.BoundedSemaphore(max_calls)
        self._background = threading.BoundedSemaphore(max(1, max_calls - 2))  # two calls stay free for answers
        self._pace = threading.Lock()
        self._next = 0.0  # when the next call may start
        self.interval = 1 / per_second  # the gateway answers 429 to bursts; 4 calls a second ran clean (Nov 19)
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.api_key = api_key
        self.timeout = timeout

    def running(self) -> int:
        """Model calls in progress now, for the live view."""
        return self.max_calls - self._lock._value  # ponytail: the semaphore's private count; fine for a glance

    def _wait_for_turn(self) -> None:
        """Space the starts of calls evenly, across all participants."""
        with self._pace:
            start = max(self._next, time.monotonic())
            self._next = start + self.interval
        time.sleep(max(0.0, start - time.monotonic()))

    def _open(self, model, system, user, *, stream: bool, temperature: float, max_tokens: int, history):
        self._wait_for_turn()
        body = {
            "model": model,
            "stream": stream,
            "max_tokens": max_tokens,  # on reasoning models this budget covers the thinking too
            "reasoning_effort": "low",
            "temperature": temperature,
            "messages": [{"role": "system", "content": system}, *history, {"role": "user", "content": user}],
        }
        req = urllib.request.Request(
            self.url,
            data=json.dumps(body).encode(),
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
        )
        return urllib.request.urlopen(req, timeout=self.timeout)

    @staticmethod
    def _retrying(call):
        """Run a request, retried up to 4 times (2, 4, 8, 16 s apart) when the connection drops, the server fails
        (5xx) or it says to slow down (429: the gateway limits bursts); other client errors are raised."""
        for attempt in range(5):
            try:
                return call()
            except OSError as e:  # URLError, HTTPError, connection resets and timeouts are all OSErrors
                fatal = isinstance(e, urllib.error.HTTPError) and e.code < 500 and e.code != 429
                if attempt == 4 or fatal:
                    raise
                time.sleep(2 ** (attempt + 1))
        raise AssertionError("unreachable")

    def stream(self, system, user, model, *, temperature=0.7, history=()) -> Iterator[str]:
        """The reply as it is written. Starting it is retried; once words have arrived, a failure is raised."""
        kwargs = {"stream": True, "temperature": temperature, "max_tokens": 2048, "history": history}
        with self._lock, self._retrying(lambda: self._open(model, system, user, **kwargs)) as resp:
            for raw in resp:  # server-sent events: "data: {...}"
                line = raw.decode().strip()
                if not line.startswith("data: ") or line == "data: [DONE]":
                    continue
                chunk = json.loads(line[6:])
                if "error" in chunk:
                    raise RuntimeError(chunk["error"])
                if not chunk.get("choices"):  # usage-only chunks
                    continue
                delta = chunk["choices"][0]["delta"].get("content")  # reasoning arrives separately and is skipped
                if delta:
                    yield delta

    def complete(self, system, user, model, *, temperature=0.7, max_tokens=2048, history=()) -> str:
        """One reply, retried as _retrying describes."""
        kwargs = {"stream": False, "temperature": temperature, "max_tokens": max_tokens, "history": history}

        def call() -> str:
            waiting = self._background if getattr(_thread, "background", False) else contextlib.nullcontext()
            with waiting, self._lock, self._open(model, system, user, **kwargs) as resp:
                return json.loads(resp.read())["choices"][0]["message"]["content"] or ""

        return self._retrying(call)


class MockClient(ChatClient):
    """Fake answers with no API calls. Helper calls are recognised by the first word of their default prompts."""

    def __init__(self, delay: float = 0.03, seed: int = 0, max_relevant: int = 4) -> None:
        self.delay = delay
        self.random = random.Random(seed)
        self.max_relevant = max_relevant

    def stream(self, system, user, model, *, temperature=0.7, history=()) -> Iterator[str]:
        remembered = system.count("\n- (saved")
        text = f"Mock answer to: {user.splitlines()[0]}\n\nI remember {remembered} things about you. "
        for word in text.split(" ") * 4:
            if self.delay:
                time.sleep(self.delay)
            yield word + " "

    def complete(self, system, user, model, *, temperature=0.7, max_tokens=2048, history=()) -> str:
        return "".join(MockClient(delay=0).stream(system, user, model))

    def complete_json(self, system: str, user: str, model: str) -> dict[str, Any] | None:
        if user.startswith("SUGGEST"):
            return {"rules": ["Plans for just you and Sam", "Evenings without the kids", "Dinners with friends"]}
        if user.startswith("REWRITE"):
            return {"rule": "Plans without the kids"}
        if user.startswith("RELEVANT"):
            return {"ids": re.findall(r"^\[(\w+)\]", user, re.M)[: self.max_relevant]}
        if user.startswith("USED"):
            return {"ids": re.findall(r"^\[(\w+)\]", user, re.M)[-1:]}
        if user.startswith("APPLIED"):
            return {"applied": self.random.choice(["yes", "no"]), "evidence": ""}
        if user.startswith("MATCH"):
            # A rule covers a request when they share a word of 4+ letters: deterministic, whatever the thread order.
            words = lambda t: set(re.findall(r"[a-z]{4,}", t.lower()))  # noqa: E731
            rules = re.findall(r"^(\d+)\. (.*)$", user, re.M)
            requests = re.findall(r"^R(\d+)\. (.*)$", user, re.M)
            return {"matches": [[int(i), int(j)] for i, q in requests for j, r in rules if words(q) & words(r)]}
        if user.startswith("COVERS"):
            return {"covers": True}
        if user.startswith("VERIFY"):  # an answer has the change if it remembers as many things as answer A did
            text, quote = user.split("Another answer recommended this: ")
            return {"has": "yes" if quote.split('"')[1] in text else "no"}
        if user.startswith("FOLLOWS"):
            return {"follows": "yes"}
        severity = self.random.choice(["a_lot", "detail", "no_meaningful_change"])
        return {"a_quote": self.quote(user), "severity": severity, "line": "I planned around this memory."}

    @staticmethod
    def quote(compare_prompt: str) -> str:
        """What answer A has that an answer without one memory lacks: how many things it remembers."""
        found = re.search(r"I remember \d+ things", compare_prompt)
        return found.group() if found else "mock"
