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


# Fourth review (Nov 29): researcher side.


def test_two_starts_of_one_code_use_one_allocation_slot(tmp_path, monkeypatch):
    import json

    from scoped_memory.routes import study as study_routes

    with make_client(tmp_path) as c:
        orig = study_routes._allocate

        def slow(*a):
            time.sleep(0.2)
            return orig(*a)

        monkeypatch.setattr(study_routes, "_allocate", slow)
        threads = [threading.Thread(target=c.post, args=("/api/study/start",), kwargs={"json": {"participant": "R1"}})
                   for _ in range(2)]  # fmt: skip
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert json.loads((tmp_path / "allocation.json").read_text())["given"] == ["R1"]


# Fifth review (Nov 29): text from people and the model.


def test_json_is_found_when_the_reply_has_other_braces():
    from scoped_memory.llm import parse_json_object

    assert parse_json_object('Here: {"ids": ["a"]} (ids like {id})') == {"ids": ["a"]}
    assert parse_json_object('I think {maybe}. {"covers": true}') == {"covers": True}
    assert parse_json_object("no object") is None


def test_label_sheets_are_safe_to_open_in_excel():
    from scoped_memory.export import to_csv

    text = to_csv([{"a": "=HYPERLINK(1)", "b": "- a list", "c": "Café 日本"}], ["a", "b", "c"], for_people=True)
    assert text.startswith("﻿") and "'=HYPERLINK(1)" in text and "'- a list" in text and "Café 日本" in text
    assert not to_csv([{"a": "=1"}], ["a"]).startswith("﻿")  # analysis tables stay as they are


def test_a_removed_memory_typed_back_with_other_spacing_keeps_its_id(client):
    from tests.test_study import ready

    ready(client)
    client.post("/api/study/phase", json={"phase": "tasks", "version": 0})  # the interface's memories exist now
    m = client.get("/api/memories").json()[0]
    client.delete(f"/api/memories/{m['id']}")
    retyped = m["text"].upper().replace(" ", "  ", 1).rstrip(".") + "."  # other case, a double space inside
    again = client.post("/api/memories", json={"text": retyped}).json()
    assert again["id"] == m["id"]


class EmptyWithout(MockClient):
    """The answer written without "Fact number 1." comes back empty the first time only."""

    def __init__(self, **kw):
        super().__init__(**kw)
        self.empty_once = True

    def complete(self, system, user, model, **kw):
        if "Fact number 1." not in system and "Fact number 2." in system and self.empty_once:
            self.empty_once = False
            return ""
        return super().complete(system, user, model, **kw)


def test_an_empty_answer_without_a_memory_is_written_again(tmp_path):
    with make_client(tmp_path, EmptyWithout(delay=0)) as c:
        m1, _ = add_memories(c, "Fact number 1.", "Fact number 2.")
        n, answer = chat(c, "Plan my Saturday.")
        time.sleep(0.5)
        shown = c.post(f"/api/regenerate/{n}", json={"exclude": [m1["id"]]}).json()["answer"]
        assert shown.strip() and shown != answer  # written again: not empty, not the answer with the memory


class FailSecondStream(MockClient):
    calls = 0

    def stream(self, *a, **kw):
        FailSecondStream.calls += 1
        if FailSecondStream.calls == 2:
            raise OSError("gateway 502")
        yield from super().stream(*a, **kw)


def test_answering_a_failed_reply_again_keeps_the_exchange_before_it(tmp_path):
    with make_client(tmp_path, FailSecondStream(delay=0)) as c:
        add_memories(c, "Fact number 1.")
        chat(c, "Plan my Saturday.")
        with contextlib.suppress(OSError):
            c.post("/api/chat", json={"text": "Make it shorter."})  # the reply fails
        chat(c, "Make it shorter.", redo=True)  # "Answer again with your changes" on the failed reply
        chat(c, "Thanks, and a backup plan?")
        sent = [e for e in log_events(tmp_path) if e["event"] == "request_sent"]
        assert [e["history_messages"] for e in sent] == [0, 2, 2, 4]


# Sixth review (Nov 29): the post-study pipeline.


def test_verdicts_read_as_excel_saves_them_and_bad_rows_are_reported(capsys):
    from scoped_memory.score import verdicts_of

    rows = [{"item": "J1", "applied": "TRUE"}, {"item": "J2", "applied": "n "}, {"item": "J3", "applied": "maybe"},
            {"item": "J2", "applied": "y"}]  # fmt: skip
    got = verdicts_of(rows, {"J1", "J2", "J3", "J4"}, "pass 1")
    assert got == {"J1": True, "J2": True, "J3": ""}
    err = capsys.readouterr().err
    assert "1 items missing: J4" in err and "given twice" in err and "not yes/no" in err


def test_review_six_edge_cases():
    from scoped_memory.llm import parse_json_object
    from scoped_memory.turns import Turn, replaces

    # a malformed outer object is retried, not answered by its inner one
    assert parse_json_object('{"ids": ["a",], "x": {"ids": ["zz"]}}') is None
    assert parse_json_object('I think {maybe}. {"covers": true}') == {"covers": True}
    # the same text sent twice: answering the failed second one again keeps the first exchange
    t = lambda answer, redo=False: Turn(1, "X", "", [], [], [], "", [], {}, answer=answer, redo=redo)  # noqa: E731
    assert replaces([t("a"), t(None)]) is False
    assert replaces([t("a"), t(None, redo=True)]) is True  # a failed redo: its retry still replaces "a"


def test_an_ordinary_line_is_not_a_label():
    from scoped_memory.turns import LABEL

    assert not LABEL.search("I kept the answer a bit shorter since you like brief replies.")
    assert LABEL.search("Answer A suggests a cheaper hotel") and LABEL.search("unlike ANSWER B")


# Seventh review (Nov 29): chaos run.


class UnreadableFollows(MockClient):
    """The "does the change follow from the memory" step never gives a readable reply."""

    def complete_json(self, system, user, model):
        return None if user.startswith("FOLLOWS") else super().complete_json(system, user, model)


def test_a_check_with_an_unreadable_step_is_failed_not_no_change(tmp_path):
    with make_client(tmp_path, UnreadableFollows(delay=0)) as c:
        add_memories(c, "Fact number 1.", "Fact number 2.")
        n, _ = chat(c, "Plan my Saturday.")
        c.get(f"/api/effects/{n}")
        computed = [e for e in log_events(tmp_path) if e["event"] == "effect_computed"]
        # every comparison that found a change ran the unreadable step: failed, none a "no change" with a None step
        assert any(e["failed"] for e in computed)
        assert not any(e["verify"] and None in e["verify"].values() for e in computed)


def test_events_after_a_phase_switch_carry_the_new_interface_and_a_repeat_replaces_the_run(client):
    import io
    import zipfile

    from tests.test_study import events, ready, send, table

    study = ready(client, cell=1)
    a = study["interface_tasks"][0]
    client.post("/api/study/phase", json={"phase": "tasks", "version": 0})
    send(client, a[0])
    client.post("/api/study/phase", json={"phase": "tasks", "version": 1})
    started = [e for e in events(client) if e["event"] == "phase_started"]
    assert started[-1]["interface"] == study["order"][1]  # not the interface of the last message
    client.post("/api/study/phase", json={"phase": "tasks", "version": 0})  # "Repeat this step" on interface A
    second = send(client, a[0])
    s = client.app.state.sessions.by_token(client.cookies["participant"])
    s.store.save_study({**s.store.study(), "block": 1})
    files = zipfile.ZipFile(io.BytesIO(client.get("/api/export").content))
    mine = [r for r in table(files, "answers.csv") if r["task_id"] == a[0]["task_id"]]
    assert len(mine) == 1  # the abandoned run's answer is gone: the first answer is the repeated run's
    assert second > 1


# CI on main (Nov 30): an export read a log line still being appended by a background check.


def test_an_export_skips_a_log_line_still_being_written(client, tmp_path):
    from tests.test_study import ready

    ready(client, code="X1")
    log = tmp_path / "participants" / "X1" / "log.jsonl"
    with log.open("a") as f:
        f.write('{"event": "half_writ')  # a background check mid-append
    assert client.get("/api/export").status_code == 200


# Randomized stress test (Dec 1).


def test_fuzz_findings_hold(client, tmp_path):
    from tests.test_study import ready, send

    study = ready(client, code="F1")
    a = study["interface_tasks"][0]
    client.post("/api/study/phase", json={"phase": "tasks", "version": 0})
    n = send(client, a[0])
    # a preview for a request from before a phase restart
    client.post("/api/study/phase", json={"phase": "tasks", "version": 0, "fresh": True})
    assert client.post("/api/memories/m01/preview", json={"text": "Work trips", "request_no": n}).status_code == 200
    # a retyped removed memory is back in the list and not also under Removed
    m01 = next(m for m in client.get("/api/memories").json() if m["id"] == "m01")
    client.delete("/api/memories/m01")
    client.post("/api/memories", json={"text": m01["text"]})
    assert all(m["id"] != "m01" for m in client.get("/api/memories/removed").json())
    # browser events with odd identifiers are logged without them, and export still works
    assert client.post("/api/log", json={"event": "switch_changed", "request_no": [1], "task_id": ["x"],
                                         "memory_id": ["m01"]}).status_code == 200  # fmt: skip
    assert client.get("/api/export").status_code == 200
    # progress fields are checked
    assert client.patch("/api/study", json={"task_i": "3"}).status_code == 422
    assert client.patch("/api/study", json={"step": -1}).status_code == 422
    assert client.patch("/api/study", json={"task_i": 1}).status_code == 200


def test_two_sends_at_once_get_their_own_message_numbers(client, tmp_path):
    from tests.test_study import events, ready

    task = ready(client, code="F2")["interface_tasks"][0][0]
    client.post("/api/study/phase", json={"phase": "tasks", "version": 0})
    body = {"text": task["prompt"], "task_id": task["task_id"]}
    threads = [threading.Thread(target=client.post, args=("/api/chat",), kwargs={"json": body}) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    ids = [e["message_id"] for e in events(client) if e["event"] == "request_sent"]
    assert len(ids) == 4 and len(set(ids)) == 4


class EmptyStream(MockClient):
    def stream(self, *a, **kw):
        return iter(())


def test_an_empty_answer_is_a_failure_not_an_answer(tmp_path):
    with make_client(tmp_path, EmptyStream(delay=0)) as c:
        add_memories(c, "Fact number 1.")
        with contextlib.suppress(RuntimeError):
            c.post("/api/chat", json={"text": "Plan my Saturday."})
        logged = [e["event"] for e in log_events(tmp_path)]
        assert "answer_shown" not in logged and "error_shown" in logged
