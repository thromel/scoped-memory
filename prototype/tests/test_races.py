"""Failures and clashes found by the Nov 28 review: one failed check, and two memory changes at once."""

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
