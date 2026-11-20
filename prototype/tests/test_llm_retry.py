"""AlephClient retries dropped connections, server errors and "slow down" (429), not other client errors."""

import io
import urllib.error

import pytest

from scoped_memory import llm
from scoped_memory.llm import AlephClient


def client_with(responses, monkeypatch) -> AlephClient:
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    c = AlephClient("http://x", "k")
    calls = iter(responses)

    def fake_open(*args, **kwargs):
        r = next(calls)
        if isinstance(r, Exception):
            raise r
        return io.BytesIO(r)

    monkeypatch.setattr(c, "_open", fake_open)
    return c


OK = b'{"choices": [{"message": {"content": "hi"}}]}'


def test_retries_a_reset_connection(monkeypatch) -> None:
    resets = [ConnectionResetError(), urllib.error.HTTPError("u", 502, "bad", {}, None), ConnectionResetError()]
    c = client_with([*resets, ConnectionResetError(), OK], monkeypatch)
    assert c.complete("s", "u", "m") == "hi"
    c = client_with([ConnectionResetError()] * 5 + [OK], monkeypatch)
    with pytest.raises(ConnectionResetError):  # five failures in a row: give up
        c.complete("s", "u", "m")


def test_client_errors_are_not_retried(monkeypatch) -> None:
    c = client_with([urllib.error.HTTPError("u", 401, "no", {}, None), OK], monkeypatch)
    with pytest.raises(urllib.error.HTTPError):
        c.complete("s", "u", "m")


def test_slow_down_is_retried_also_when_starting_a_streamed_answer(monkeypatch) -> None:
    busy = urllib.error.HTTPError("u", 429, "Rate Limit Exceeded", {}, None)
    assert client_with([busy, busy, OK], monkeypatch).complete("s", "u", "m") == "hi"
    words = b'data: {"choices": [{"delta": {"content": "hi"}}]}\ndata: [DONE]\n'
    assert "".join(client_with([busy, words], monkeypatch).stream("s", "u", "m")) == "hi"
