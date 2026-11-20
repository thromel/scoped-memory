from __future__ import annotations

import re
from typing import Any

from scoped_memory.llm import MockClient
from scoped_memory.memory import MAX_EXTRA, MAX_RELEVANT
from scoped_memory.turns import FALLBACK_LINE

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
    # The mock answer "uses" the last memory, which the relevance step did not pick: it is checked after the answer,
    # and a memory the answer did not use is not listed as "used, no clear change".
    shown = {e["memory_id"] for e in body["effects"] + body["unchanged"]}
    last = sent["given_to_model"][-1]["id"]
    assert last in shown and last not in sent["checked_for_effect"]
    assert all(e["memory_id"] == last for e in body["unchanged"])
    shown_log = next(e for e in log_events(tmp_path) if e["event"] == "effects_shown")
    assert shown_log["used_in_answer"] == [last] and shown_log["checked_after_answer"] == [last]


def test_redo_answers_again_without_the_earlier_answer(client, tmp_path) -> None:
    add_memories(client, *FACTS[:2])
    chat(client, "Plan my Saturday.")
    chat(client, "Plan my Saturday.", redo=True)
    sent = [e for e in log_events(tmp_path) if e["event"] == "request_sent"]
    assert sent[1]["redo"] and sent[1]["history_messages"] == 0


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


class MatchFirstOnly(MockClient):
    """The first rule check matches every rule, later ones match none (as the real matcher did on a longer reply)."""

    calls = 0

    def complete_json(self, system: str, user: str, model: str) -> dict[str, Any] | None:
        if user.startswith("MATCH"):
            self.calls += 1
            return {"matches": [[1, 1]] if self.calls == 1 else []}
        return super().complete_json(system, user, model)


def test_a_rule_that_matched_still_holds_after_a_reply(tmp_path) -> None:
    with make_client(tmp_path, MatchFirstOnly(delay=0)) as client:
        (kids,) = add_memories(client, "Has two young kids.")
        client.post(f"/api/memories/{kids['id']}/rules", json={"text": "Date nights"})
        client.put("/api/settings", json={"mode": "changed"})
        chat(client, "Plan a date night.", task_id="t1")
        number, _ = chat(client, "Somewhere with live music, please.", task_id="t1")
        assert client.get(f"/api/effects/{number}").json()["left_out"] == [kids["id"]]
        match = [e for e in log_events(tmp_path) if e["event"] == "rule_match"][-1]
        rule = client.get("/api/memories").json()[0]["rules"][0]
        assert match["carried_from_earlier"] == {kids["id"]: rule["id"]}
        client.delete(f"/api/memories/{kids['id']}/rules/{rule['id']}")  # a removed rule is not carried over
        number, _ = chat(client, "And a quiet table.", task_id="t1")
        assert client.get(f"/api/effects/{number}").json()["left_out"] == []


class UsesEverything(MockClient):
    """The answer "uses" every memory, and every effect line repeats the comparison prompt's labels."""

    def complete_json(self, system: str, user: str, model: str) -> dict[str, Any] | None:
        if user.startswith("USED"):
            return {"ids": re.findall(r"^\[(\w+)\]", user, re.M)[::-1]}
        if "ANSWER A:" in user:
            return {"a_quote": self.quote(user), "severity": "detail", "line": "I added spicy dishes to ANSWER A."}
        return super().complete_json(system, user, model)


def test_extra_checks_are_capped_and_leaked_labels_hidden(tmp_path) -> None:
    with make_client(tmp_path, UsesEverything(delay=0)) as client:
        add_memories(client, *FACTS)
        number, _ = chat(client, "Plan my Saturday.")
        body = client.get(f"/api/effects/{number}").json()
        shown = next(e for e in log_events(tmp_path) if e["event"] == "effects_shown")
        assert len(shown["checked_after_answer"]) == MAX_EXTRA
        assert body["effects"] and all(e["line"] == FALLBACK_LINE for e in body["effects"])


class AlsoWithout(MockClient):
    """Every comparison finds a change, but the answer without the memory has the same thing."""

    def complete_json(self, system: str, user: str, model: str) -> dict[str, Any] | None:
        if user.startswith("VERIFY"):
            return {"has": "yes"}
        if "ANSWER A:" in user:
            return {"a_quote": "a quiet cafe", "severity": "a_lot", "line": "I planned dinner at a quiet cafe."}
        return super().complete_json(system, user, model)


def test_a_change_the_answer_without_the_memory_also_has_is_not_shown(tmp_path) -> None:
    with make_client(tmp_path, AlsoWithout(delay=0)) as client:
        add_memories(client, *FACTS)
        number, _ = chat(client, "Plan my Saturday.")
        body = client.get(f"/api/effects/{number}").json()
        computed = [e for e in log_events(tmp_path) if e["event"] == "effect_computed"]
        assert body["effects"] == [] and body["unchanged"]
        assert computed and all(e["verify"] == {"without": "yes"} for e in computed)
        assert all(e["severity"] == "no_meaningful_change" for e in computed)


class ByChance(MockClient):
    """Every comparison finds a change that the answer without the memory lacks, but it has nothing to do with the
    memory."""

    def complete_json(self, system: str, user: str, model: str) -> dict[str, Any] | None:
        if user.startswith("VERIFY"):
            return {"has": "no"}
        if user.startswith("FOLLOWS"):
            return {"follows": "no"}
        if "ANSWER A:" in user:
            return {"a_quote": "a quiet cafe", "severity": "a_lot", "line": "I planned dinner at a quiet cafe."}
        return super().complete_json(system, user, model)


def test_a_change_that_does_not_follow_from_the_memory_is_not_shown(tmp_path) -> None:
    with make_client(tmp_path, ByChance(delay=0)) as client:
        add_memories(client, *FACTS)
        number, _ = chat(client, "Plan my Saturday.")
        assert client.get(f"/api/effects/{number}").json()["effects"] == []
        computed = [e for e in log_events(tmp_path) if e["event"] == "effect_computed"]
        assert computed and all(e["verify"] == {"without": "no", "follows": "no"} for e in computed)


def test_a_change_that_holds_up_is_shown(tmp_path) -> None:
    with make_client(tmp_path, UsesEverything(delay=0)) as client:
        add_memories(client, *FACTS)
        number, _ = chat(client, "Plan my Saturday.")
        assert client.get(f"/api/effects/{number}").json()["effects"]
        held = {"without": "no", "follows": "yes", "without_again": "no"}
        assert all(e["verify"] == held for e in log_events(tmp_path) if e["event"] == "effect_computed")
