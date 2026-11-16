"""AlephClient.complete retries dropped connections and server errors, not client errors."""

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
    c = client_with([ConnectionResetError(), urllib.error.HTTPError("u", 502, "bad", {}, None), OK], monkeypatch)
    assert c.complete("s", "u", "m") == "hi"


def test_client_errors_are_not_retried(monkeypatch) -> None:
    c = client_with([urllib.error.HTTPError("u", 401, "no", {}, None), OK], monkeypatch)
    with pytest.raises(urllib.error.HTTPError):
        c.complete("s", "u", "m")
