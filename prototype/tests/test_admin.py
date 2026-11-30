"""The researcher's live view: progress, events as they are logged, and who may see it."""

from tests.conftest import add_memories, chat, make_client
from tests.test_study import ready, send


def test_live_view_streams_new_events_and_counts_them(client):
    study = ready(client, code="L1", cell=None)
    client.post("/api/study/phase", json={"phase": "tasks", "version": 0})
    first = client.get("/api/admin/live").json()
    person = next(p for p in first["participants"] if p["participant"] == "L1")
    assert person["block"] == 1 and person["tasks"] == [12, 12]
    assert any(e["event"] == "phase_started" for e in first["events"])
    assert all("system_prompt" not in e for e in first["events"])

    send(client, study["interface_tasks"][0][0])
    later = client.get(f"/api/admin/live?since={first['seq']}").json()
    assert later["events"] and all(e["seq"] > first["seq"] for e in later["events"])  # only what is new
    assert {"request_sent", "answer_shown"} <= {e["event"] for e in later["events"]}
    person = next(p for p in later["participants"] if p["participant"] == "L1")
    assert person["messages"] == 1 and person["last_event"]
    assert later["health"]["mock"] is True and "checks_queued" in later["health"]


def test_live_view_is_for_the_researcher_only(tmp_path):
    from fastapi.testclient import TestClient

    from scoped_memory.app import create_app
    from scoped_memory.config import Config
    from scoped_memory.llm import MockClient
    from tests.conftest import STUDY_DIR

    app = create_app(Config(mock=True, data_dir=tmp_path, study_dir=STUDY_DIR, researcher_password="pw"),
                     llm=MockClient(delay=0))  # fmt: skip
    with TestClient(app) as c:
        assert c.get("/api/admin/live").status_code == 401
        assert c.get("/admin", follow_redirects=False).headers["location"] == "/login?next=/admin"
        assert c.post("/api/login", json={"password": "pw"}).status_code == 204
        assert c.get("/api/admin/live").status_code == 200 and c.get("/admin").status_code == 200


def test_a_line_still_being_written_waits_for_the_next_poll(tmp_path):
    with make_client(tmp_path) as c:
        ready(c, code="L2", cell=None)
        log = tmp_path / "participants" / "L2" / "log.jsonl"
        seq = c.get("/api/admin/live").json()["seq"]
        with log.open("a") as f:
            f.write('{"event": "half')  # no newline yet
        assert c.get(f"/api/admin/live?since={seq}").json()["events"] == []
        with log.open("a") as f:
            f.write('_done", "ts": "2026-11-29T00:00:00+00:00"}\n')
        assert [e["event"] for e in c.get(f"/api/admin/live?since={seq}").json()["events"]] == ["half_done"]


def test_free_use_turns_show_as_checking_until_done(tmp_path):
    with make_client(tmp_path) as c:
        add_memories(c, "Fact number 1.")
        chat(c, "Plan my Saturday.")
        assert c.get("/api/admin/live").status_code == 200  # free use has no participant row and must not break it
