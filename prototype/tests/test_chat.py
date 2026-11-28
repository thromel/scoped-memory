from __future__ import annotations

import re
import time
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


def test_used_memory_beyond_the_checks_is_still_named(client, tmp_path, monkeypatch) -> None:
    import scoped_memory.routes.chat as chat_route

    monkeypatch.setattr(chat_route, "MAX_EXTRA", 0)  # the used memory the relevance step missed goes unchecked
    add_memories(client, *FACTS)
    number, _ = chat(client, "Plan my Saturday.")
    body = client.get(f"/api/effects/{number}").json()
    (named,) = [e for e in body["unchanged"] if e.get("unchecked")]
    assert "without" not in named
    shown = next(e for e in log_events(tmp_path) if e["event"] == "effects_shown")
    assert shown["used_unchecked_ids"] == [named["memory_id"]]
    # "Not for this answer" on it writes the answer without it now
    assert client.post(f"/api/regenerate/{number}", json={"exclude": [named["memory_id"]]}).json()["answer"]
    regenerated = next(e for e in log_events(tmp_path) if e["event"] == "answer_regenerated")
    assert named["memory_id"] not in {m["id"] for m in regenerated["given_to_model"]}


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
    # One memory off shows its answer written earlier, and a reply continues from the answer on screen.
    turn = client.app.state.services.turns.get(number)
    one = client.post(f"/api/regenerate/{number}", json={"exclude": [memories[0]["id"]]}).json()["answer"]
    assert one == turn.without[memories[0]["id"]].result() == turn.shown
    assert client.app.state.services.turns.history()[-1]["content"] == one
    assert client.post(f"/api/regenerate/{number}", json={"exclude": []}).json()["answer"] == turn.answer
    assert turn.shown is None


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


def test_effects_can_be_read_while_they_are_checked(tmp_path) -> None:
    """The live view polls with partial=true: never an error, each checked memory in exactly one list, and the same
    result as the waiting call once everything is done."""
    with make_client(tmp_path, UsesEverything(delay=0)) as client:
        add_memories(client, *FACTS)
        number, _ = chat(client, "Plan my Saturday.")
        for _ in range(200):
            body = client.get(f"/api/effects/{number}?partial=true").json()
            ids = [e["memory_id"] for e in body["effects"] + body["unchanged"]] + [m["id"] for m in body["checking"]]
            assert len(ids) == len(set(ids))
            if body["done"]:
                break
            time.sleep(0.02)
        final = client.get(f"/api/effects/{number}").json()
        assert body["done"] and body["effects"] == final["effects"] and all(e["quote"] for e in final["effects"])


def test_a_second_quote_is_checked_when_the_first_is_in_the_other_answer() -> None:
    from concurrent.futures import Future
    from types import SimpleNamespace

    from scoped_memory.llm import MockClient
    from scoped_memory.prompts import SPECS
    from scoped_memory.turns import compare_one

    class Llm(MockClient):
        def complete_json(self, system, user, model):
            if user.startswith(("VERIFY", "FOLLOWS")):
                return super().complete_json(system, user, model)
            quotes = {"a_quote": "a walk", "other_quote": "a vegetarian picnic"}
            return {**quotes, "severity": "detail", "line": "I planned a walk."}

    without = Future()
    without.set_result("Take a walk, then have a picnic.")
    prompts = SimpleNamespace(get=lambda name: SPECS[name].default)
    turn = SimpleNamespace(context="Plan my day", answer="Take a walk, then have a vegetarian picnic.", model="m",
                           without={"m1": without}, again={"m1": lambda: "Take a walk."}, early={})  # fmt: skip
    effect = compare_one(Llm(), prompts, turn, {"id": "m1", "text": "Is vegetarian"})
    assert effect["severity"] == "detail" and effect["quote"] == "a vegetarian picnic"
    assert effect["verify"] == {"without": "yes", "without_2": "no", "follows_2": "yes", "without_again_2": "no"}
    # The comparison's line described the first quote, so the line names the part that held up.
    assert not effect["line_ok"] and effect["line"] == 'I wrote "a vegetarian picnic" because of this memory.'
