"""Failures and clashes found by the Nov 28 review: one failed check, and two memory changes at once."""

import contextlib
import threading
import time

from scoped_memory.llm import MockClient
from scoped_memory.store import Store
from tests.conftest import add_memories, chat, log_events, make_client


class FailWithout(MockClient):
    """The answer written without "Fact number 1." fails, as a 5xx after retries would."""

    def complete(self, system, user, model, **kw):
        if "Fact number 1." not in system:
            raise OSError("gateway 502")
        return super().complete(system, user, model, **kw)


def test_one_failed_check_keeps_the_others_and_is_logged_as_failed(tmp_path):
    with make_client(tmp_path, FailWithout(delay=0)) as c:
        add_memories(c, "Fact number 1.", "Fact number 2.")
        n, _ = chat(c, "Plan my Saturday.")
        time.sleep(0.5)
        assert c.get(f"/api/effects/{n}?partial=true").status_code == 200
        assert c.get(f"/api/effects/{n}").status_code == 200
        assert any(e["event"] == "error_shown" and e.get("type") == "effect_check_failed" for e in log_events(tmp_path))


def test_two_removals_at_once_both_hold(tmp_path, monkeypatch):
    with make_client(tmp_path) as c:
        a, b = add_memories(c, "Alpha.", "Beta.")
        orig = Store.memories

        def slow(self):
            out = orig(self)
            time.sleep(0.2)
            return out

        monkeypatch.setattr(Store, "memories", slow)
        threads = [threading.Thread(target=c.delete, args=(f"/api/memories/{m['id']}",)) for m in (a, b)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        monkeypatch.setattr(Store, "memories", orig)
        assert c.get("/api/memories").json() == []
        assert len(c.get("/api/memories/removed").json()) == 2


# Second review (Nov 28, night): model pipeline and study flow.


def test_a_follow_up_after_redo_does_not_continue_from_the_replaced_answer(client, tmp_path):
    add_memories(client, "Fact number 1.")
    chat(client, "Plan my Saturday.")
    chat(client, "Plan my Saturday.", redo=True)
    chat(client, "Make it shorter.")
    sent = [e for e in log_events(tmp_path) if e["event"] == "request_sent"]
    assert [e["history_messages"] for e in sent] == [0, 0, 2]


class FailUsed(MockClient):
    def complete_json(self, system, user, model):
        if user.startswith("USED"):
            raise OSError("gateway 502")
        return super().complete_json(system, user, model)


def test_a_failed_used_check_does_not_break_polls(tmp_path):
    with make_client(tmp_path, FailUsed(delay=0)) as c:
        add_memories(c, "Fact number 1.", "Fact number 2.")
        n, _ = chat(c, "Plan my Saturday.")
        time.sleep(0.5)
        assert c.get(f"/api/effects/{n}?partial=true").status_code == 200
        assert c.get(f"/api/effects/{n}").status_code == 200
        assert any(e["event"] == "effects_shown" for e in log_events(tmp_path))


def test_not_for_this_answer_writes_again_when_the_answer_without_failed(tmp_path, monkeypatch):
    with make_client(tmp_path, FailWithout(delay=0)) as c:
        m1, _ = add_memories(c, "Fact number 1.", "Fact number 2.")
        n, _ = chat(c, "Plan my Saturday.")  # the answer without fact 1 fails
        time.sleep(0.5)
        monkeypatch.setattr(FailWithout, "complete", MockClient.complete)  # the gateway is back
        r = c.post(f"/api/regenerate/{n}", json={"exclude": [m1["id"]]})
        assert r.status_code == 200 and r.json()["answer"]


class Bracketed(MockClient):
    """Echoes ids as listed ("[id]"), with an invented id first."""

    def complete_json(self, system, user, model):
        out = super().complete_json(system, user, model)
        if user.startswith(("RELEVANT", "USED")):
            return {"ids": ["[zzzz]"] * 9 + [f"[{i}]" for i in out["ids"]]}
        return out


def test_relevant_and_used_read_bracketed_ids_and_skip_invented_ones(tmp_path):
    from scoped_memory.memory import relevant, used
    from scoped_memory.prompts import Prompts

    memories = [{"id": f"m{i}", "text": f"Fact {i}."} for i in range(3)]
    llm, prompts = Bracketed(delay=0), Prompts(Store(tmp_path, "x"))
    assert relevant(llm, prompts, memories, "Plan my Saturday.", "x") == memories
    assert used(llm, prompts, memories, "Plan my Saturday.", "An answer.", "x") == ["m2"]


def test_a_page_cannot_log_server_events_or_overwrite_the_interface(client, tmp_path):
    client.post("/api/log", json={"event": "effect_computed", "interface": "scoped_memory", "memory_id": "m1"})
    e = log_events(tmp_path)[-1]
    assert (e["event"], e["name"], e["interface"]) == ("client_event", "effect_computed", None)


def test_refuses_an_open_host_without_a_password():
    import pytest

    from scoped_memory.config import Config, ConfigError

    with pytest.raises(ConfigError):
        Config(mock=True, host="0.0.0.0").validate()
    Config(mock=True, host="0.0.0.0", researcher_password="x").validate()


# Third review (Nov 29, with GPT-6.2 Astra).


class FailThirdStream(MockClient):
    calls = 0

    def stream(self, *a, **kw):
        FailThirdStream.calls += 1
        if FailThirdStream.calls == 3:
            raise OSError("gateway 502")
        yield from super().stream(*a, **kw)


def test_a_failed_redo_does_not_drop_an_extra_exchange_on_retry(tmp_path):
    with make_client(tmp_path, FailThirdStream(delay=0)) as c:
        add_memories(c, "Fact number 1.")
        chat(c, "Plan my Saturday.")
        chat(c, "Make it shorter.")
        with contextlib.suppress(OSError):  # fails before any answer
            c.post("/api/chat", json={"text": "Make it shorter.", "redo": True})
        chat(c, "Make it shorter.", redo=True)  # the browser's retry
        sent = [e for e in log_events(tmp_path) if e["event"] == "request_sent"]
        assert [e["history_messages"] for e in sent] == [0, 2, 2, 2]
