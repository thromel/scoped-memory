from __future__ import annotations

from scoped_memory.llm import MockClient

from .conftest import add_memories, chat, make_client


def test_add_edit_remove_restore(client) -> None:
    (memory,) = add_memories(client, "  Lives in Edmonton.  ")
    assert memory["text"] == "Lives in Edmonton."
    assert memory["rules"] == []

    edited = client.put(f"/api/memories/{memory['id']}", json={"text": "Lives in Calgary."}).json()
    assert edited["text"] == "Lives in Calgary."

    removed = client.delete(f"/api/memories/{memory['id']}").json()
    assert client.get("/api/memories").json() == []
    assert client.get("/api/memories/removed").json() == [removed]  # listed for Restore

    client.post("/api/memories/restore", json=removed)
    client.post("/api/memories/restore", json=removed)  # Undo twice does not duplicate
    assert client.get("/api/memories").json() == [removed]  # same id and text come back
    assert client.get("/api/memories/removed").json() == []


def test_empty_text_is_rejected(client) -> None:
    assert client.post("/api/memories", json={"text": "   "}).status_code == 422


def test_unknown_memory_is_404(client) -> None:
    assert client.put("/api/memories/missing", json={"text": "x"}).status_code == 404
    assert client.delete("/api/memories/missing").status_code == 404


def test_rules(client) -> None:
    (memory,) = add_memories(client, "Has two young kids.")
    rule = client.post(f"/api/memories/{memory['id']}/rules", json={"text": "Date nights"}).json()
    assert client.get("/api/memories").json()[0]["rules"] == [rule]
    again = client.post(f"/api/memories/{memory['id']}/rules", json={"text": "date nights "}).json()
    assert again == rule  # no duplicate

    assert client.delete(f"/api/memories/{memory['id']}/rules/{rule['id']}").json() == rule
    assert client.get("/api/memories").json()[0]["rules"] == []
    assert client.delete(f"/api/memories/{memory['id']}/rules/{rule['id']}").status_code == 404


def test_rule_helpers(client) -> None:
    (memory,) = add_memories(client, "Has two young kids.")
    suggested = client.post(
        f"/api/memories/{memory['id']}/suggest", json={"text": "Plan a date night", "request_no": 0}
    )
    assert len(suggested.json()["rules"]) == 3  # none covers the request, so all are offered
    covering = client.post(
        f"/api/memories/{memory['id']}/suggest", json={"text": "Suggest dinners out", "request_no": 0}
    )
    assert covering.json()["rules"] == ["Dinners with friends"]  # only the suggestion that covers the request

    preview = client.post(f"/api/memories/{memory['id']}/preview", json={"text": "Date nights", "request_no": 0}).json()
    assert preview["items"]
    assert all(item["example"] for item in preview["items"])  # no requests yet, so only examples
    assert all(isinstance(item["stop"], bool) for item in preview["items"])

    fixed = client.post(
        f"/api/memories/{memory['id']}/fix-rule",
        json={"text": "Date nights", "request": "Plan a Saturday evening", "should_stop": True},
    )
    assert fixed.json()["rule"]


def test_a_match_counts_only_if_it_is_confirmed_on_its_own(tmp_path) -> None:
    class Doubtful(MockClient):
        def complete_json(self, system, user, model):
            if user.startswith("COVERS"):
                return {"covers": "recipes" not in user}
            return super().complete_json(system, user, model)

    client = make_client(tmp_path, Doubtful(delay=0))
    (memory,) = add_memories(client, "Has two young kids.")
    preview = client.post(f"/api/memories/{memory['id']}/preview", json={"text": "Dinner plans", "request_no": 0})
    stop = {item["text"] for item in preview.json()["items"] if item["stop"]}
    assert stop == {"Suggest a restaurant for a family dinner on Sunday."}  # not the dinner recipes


def test_the_one_click_rule_covers_the_request_it_is_offered_on(client) -> None:
    (memory,) = add_memories(client, "Has two young kids.")
    number, _ = chat(client, "Suggest dinners out")
    url = f"/api/memories/{memory['id']}/quick"
    quick = client.post(url, json={"text": "Suggest dinners out", "request_no": number}).json()
    assert quick["rule"] == "Dinners with friends"
    assert quick["stops"] or quick["keeps"]  # the check line has something to say
    number, _ = chat(client, "Plan a date night")
    none = client.post(url, json={"text": "Plan a date night", "request_no": number}).json()
    assert none["rule"] is None  # no suggestion covers it, so the menu has no one-click item


def test_preview_counts_the_memorys_earlier_rules(client) -> None:
    """A request an earlier rule of the same memory already stops is listed under "stop", not "keep"."""
    (memory,) = add_memories(client, "Has two young kids.")
    client.post(f"/api/memories/{memory['id']}/rules", json={"text": "Birthday gifts"})
    preview = client.post(f"/api/memories/{memory['id']}/preview", json={"text": "Weekend getaways", "request_no": 0})
    stop = {item["text"] for item in preview.json()["items"] if item["stop"]}
    assert "Suggest a birthday gift for a friend." in stop  # by the earlier rule (the mock matches on a shared word)
    assert "Give me a weekend getaway idea." in stop  # by the new rule
