"""Model clients: Aleph (OpenAI-compatible chat completions) and a mock for tests and offline work."""

from __future__ import annotations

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
JSON_OBJECT = re.compile(r"\{.*\}", re.S)


def parse_json_object(raw: str) -> dict[str, Any] | None:
    """The first {...} object in a model reply, or None."""
    m = JSON_OBJECT.search(raw)
    if not m:
        return None
    try:
        value = json.loads(m.group(0))
    except json.JSONDecodeError:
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
    calls can overlap; the limit keeps a group session from flooding the shared server."""

    def __init__(self, base_url: str, api_key: str, timeout: float = 120, max_calls: int = 6) -> None:
        self._lock = threading.BoundedSemaphore(max_calls)
        self.url = base_url.rstrip("/") + "/chat/completions"
        self.api_key = api_key
        self.timeout = timeout

    def _open(self, model, system, user, *, stream: bool, temperature: float, max_tokens: int, history):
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

    def stream(self, system, user, model, *, temperature=0.7, history=()) -> Iterator[str]:
        with (
            self._lock,
            self._open(
                model, system, user, stream=True, temperature=temperature, max_tokens=2048, history=history
            ) as resp,
        ):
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
        """One reply, retried up to 4 times (2, 4, 8, 16 s apart) when the connection drops or the server fails (5xx);
        client errors are raised."""
        for attempt in range(5):
            try:
                with (
                    self._lock,
                    self._open(
                        model,
                        system,
                        user,
                        stream=False,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        history=history,
                    ) as resp,
                ):
                    return json.loads(resp.read())["choices"][0]["message"]["content"] or ""
            except OSError as e:  # URLError, HTTPError, connection resets and timeouts are all OSErrors
                if attempt == 4 or (isinstance(e, urllib.error.HTTPError) and e.code < 500):
                    raise
                time.sleep(2 ** (attempt + 1))
        raise AssertionError("unreachable")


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
        if user.startswith("VERIFY"):
            return {"has": "no"}
        severity = self.random.choice(["a_lot", "detail", "no_meaningful_change"])
        return {"a_quote": "mock", "severity": severity, "line": "I planned around this memory."}
