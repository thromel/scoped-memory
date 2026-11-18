from __future__ import annotations

from typing import Any

from scoped_memory.llm import MockClient
from scoped_memory.memory import MAX_RELEVANT

from .conftest import add_memories, chat, log_events, make_client

FACTS = [f"Fact number {i}." for i in range(1, 9)]


class MatchEverything(MockClient):
    """Every rule covers every request, so rule handling is deterministic."""

    def complete_json(self, system: str, user: str, model: str) -> dict[str, Any] | None:
        if user.startswith("MATCH"):
            return {"matches": [[1, 1]]}
        return super().complete_json(system, user, model)


def test_answer_streams_and_numbers_requests(client) -> None:
    first, answer = chat(client, "Plan my Saturday.")
    second, _ = chat(client, "Suggest a podcast.")
    assert answer.startswith("Mock answer to: Plan my Saturday.")
    assert (first, second) == (1, 2)


def test_all_memories_in_the_prompt_and_likely_ones_checked(client, tmp_path) -> None:
    add_memories(client, *FACTS)
    number, answer = chat(client, "Plan my Saturday.")
    assert f"I remember {len(FACTS)} things" in answer
    sent = next(e for e in log_events(tmp_path) if e["event"] == "request_sent")
    assert len(sent["given_to_model"]) == len(FACTS) and len(sent["checked_for_effect"]) == MAX_RELEVANT
    body = client.get(f"/api/effects/{number}").json()
    assert len(body["effects"]) + len(body["unchanged"]) == MAX_RELEVANT


def test_effects_and_regenerate(client) -> None:
    memories = add_memories(client, *FACTS[:3])
    number, _ = chat(client, "Plan my Saturday.")
    body = client.get(f"/api/effects/{number}").json()
    assert body["left_out"] == []
    ids = {m["id"] for m in memories}
    for effect in body["effects"]:
        assert effect["memory_id"] in ids
        assert effect["severity"] in ("a_lot", "detail")
        assert effect["without"].startswith("Mock answer")
    assert client.get(f"/api/effects/{number}").json() == body  # computed once, then reused

    regenerated = client.post(f"/api/regenerate/{number}", json={"exclude": [m["id"] for m in memories[:2]]}).json()
    assert "I remember 1 things" in regenerated["answer"]


def test_unknown_request_is_404(client) -> None:
    assert client.get("/api/effects/99").status_code == 404
    assert client.post("/api/regenerate/99", json={"exclude": []}).status_code == 404


def test_rules_apply_only_in_changed_mode(tmp_path) -> None:
    with make_client(tmp_path, MatchEverything(delay=0)) as client:
        (kids,) = add_memories(client, "Has two young kids.")
        client.post(f"/api/memories/{kids['id']}/rules", json={"text": "Date nights"})

        client.put("/api/settings", json={"mode": "changed"})
        number, _ = chat(client, "Plan a date night.")
        assert client.get(f"/api/effects/{number}").json()["left_out"] == [kids["id"]]

        client.put("/api/settings", json={"mode": "used"})
        number, _ = chat(client, "Plan a date night.")
        assert client.get(f"/api/effects/{number}").json()["left_out"] == []


def test_settings_validation(client) -> None:
    assert client.put("/api/settings", json={"mode": "loud"}).status_code == 422
    assert client.put("/api/settings", json={"model": "gpt-9"}).status_code == 400
    settings = client.put("/api/settings", json={"model": "qwen35-122b", "model_picker": False}).json()
    assert (settings["model"], settings["model_picker"]) == ("qwen35-122b", False)


def test_client_events_cannot_overwrite_identity(client, tmp_path) -> None:
    client.post("/api/log", json={"event": "fit_rated", "rating": 5, "participant": "someone-else"})
    event = log_events(tmp_path)[-1]
    assert (event["event"], event["rating"], event["participant"]) == ("fit_rated", 5, "P00")
