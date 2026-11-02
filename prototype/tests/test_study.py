from __future__ import annotations

from .conftest import add_memories, chat, log_events

FACTS = [f"My fact {i}." for i in range(1, 11)]


def start(client, code: str = "T01", order: tuple[str, str] = ("used", "changed")):
    return client.post("/api/study/start", json={"participant": code, "order": list(order)})


def test_start_validates_code_and_order(client) -> None:
    assert start(client, code="../escape").status_code == 422  # cannot leave the data folder
    assert start(client, order=("used", "used")).status_code == 400
    assert start(client, order=("used", "loud")).status_code == 422


def test_session_is_isolated_and_resumable(client, tmp_path) -> None:
    add_memories(client, "A free-use memory.")
    body = start(client).json()
    assert (body["participant"], body["step"], body["order"]) == ("T01", 0, ["used", "changed"])
    assert client.get("/api/memories").json() == []  # free-use memories are not visible

    client.patch("/api/study", json={"step": 3, "facts": FACTS})
    resumed = start(client, order=("changed", "hidden")).json()
    assert (resumed["step"], resumed["order"]) == (3, ["used", "changed"])  # order is fixed once started
    assert (tmp_path / "participants" / "T01" / "study.json").exists()


def test_phases_load_the_right_memories_and_version(client) -> None:
    start(client)
    client.patch("/api/study", json={"facts": FACTS})

    practice = client.post("/api/study/phase", json={"phase": "practice", "version": 1}).json()
    assert (practice["memory_set"], practice["mode"]) == ("practice", "changed")
    assert "Lives in Edmonton." in [m["text"] for m in client.get("/api/memories").json()]  # the example person

    tasks = client.post("/api/study/phase", json={"phase": "tasks", "version": 0}).json()
    assert (tasks["memory_set"], tasks["mode"]) == ("own", "used")
    memories = client.get("/api/memories").json()
    assert [m["text"] for m in memories] == FACTS
    assert all(m["rules"] == [] for m in memories)  # every version starts without rules


def test_export_and_end(client, tmp_path) -> None:
    start(client)
    client.patch("/api/study", json={"facts": FACTS})
    client.post("/api/study/phase", json={"phase": "tasks", "version": 0})
    chat(client, "Plan my Saturday.")

    exported = client.get("/api/export")
    assert exported.headers["content-disposition"] == 'attachment; filename="scoped-memory-T01.json"'
    data = exported.json()
    assert data["participant"] == "T01"
    assert data["study"]["facts"] == FACTS
    assert {"study_started", "phase_started", "request_sent", "answer_shown"} <= {e["event"] for e in data["log"]}
    assert all(e["participant"] == "T01" for e in log_events(tmp_path, "T01"))

    client.post("/api/study/end")
    assert client.get("/api/study").json() == {"participant": ""}
    assert client.patch("/api/study", json={"step": 1}).status_code == 409
