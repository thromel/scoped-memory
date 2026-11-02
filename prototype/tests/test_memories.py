from __future__ import annotations

from .conftest import add_memories


def test_add_edit_remove_restore(client) -> None:
    (memory,) = add_memories(client, "  Lives in Edmonton.  ")
    assert memory["text"] == "Lives in Edmonton."
    assert memory["rules"] == []

    edited = client.put(f"/api/memories/{memory['id']}", json={"text": "Lives in Calgary."}).json()
    assert edited["text"] == "Lives in Calgary."

    removed = client.delete(f"/api/memories/{memory['id']}").json()
    assert client.get("/api/memories").json() == []

    client.post("/api/memories/restore", json=removed)
    client.post("/api/memories/restore", json=removed)  # Undo twice does not duplicate
    assert client.get("/api/memories").json() == [removed]  # same id and text come back


def test_empty_text_is_rejected(client) -> None:
    assert client.post("/api/memories", json={"text": "   "}).status_code == 422


def test_unknown_memory_is_404(client) -> None:
    assert client.put("/api/memories/missing", json={"text": "x"}).status_code == 404
    assert client.delete("/api/memories/missing").status_code == 404


def test_rules(client) -> None:
    (memory,) = add_memories(client, "Has two young kids.")
    rule = client.post(f"/api/memories/{memory['id']}/rules", json={"text": "Date nights"}).json()
    assert client.get("/api/memories").json()[0]["rules"] == [rule]

    assert client.delete(f"/api/memories/{memory['id']}/rules/{rule['id']}").json() == rule
    assert client.get("/api/memories").json()[0]["rules"] == []
    assert client.delete(f"/api/memories/{memory['id']}/rules/{rule['id']}").status_code == 404


def test_rule_helpers(client) -> None:
    (memory,) = add_memories(client, "Has two young kids.")
    suggested = client.post(
        f"/api/memories/{memory['id']}/suggest", json={"text": "Plan a date night", "request_no": 0}
    )
    assert len(suggested.json()["rules"]) == 3

    preview = client.post(f"/api/memories/{memory['id']}/preview", json={"text": "Date nights", "request_no": 0}).json()
    assert preview["items"]
    assert all(item["example"] for item in preview["items"])  # no requests yet, so only examples
    assert all(isinstance(item["stop"], bool) for item in preview["items"])

    fixed = client.post(
        f"/api/memories/{memory['id']}/fix-rule",
        json={"text": "Date nights", "request": "Plan a Saturday evening", "should_stop": True},
    )
    assert fixed.json()["rule"]
