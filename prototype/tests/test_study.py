from __future__ import annotations

import csv
import io
import itertools
import json
import time
import typing
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

from scoped_memory.llm import MockClient
from scoped_memory.study import ORDER, assign_sets

from .conftest import STUDY_DIR, log_events, make_client

QUESTIONNAIRE = json.loads((STUDY_DIR / "questionnaire.json").read_text())
TASK_SETS = json.loads((STUDY_DIR / "task_sets.json").read_text())
FIRST_OPTIONS = {q["question_id"]: q["options"][0]["option_id"] for q in QUESTIONNAIRE["questions"]}


def start(client, code: str = "T01", cell: int = 1):
    """Start (or resume) a participant and open their join link in this client, as the researcher panel does."""
    response = client.post("/api/study/start", json={"participant": code, "cell": cell})
    if response.status_code == 200:
        client.get("/join/" + response.json()["join_url"].rsplit("/", 1)[1])
    return response


def ready(client, **start_args) -> dict:
    """A session with the questionnaire answered (first option everywhere) and 8 sets assigned."""
    start(client, **start_args)
    return client.put("/api/study/answers", json={"answers": FIRST_OPTIONS, "answered_as": "myself"}).json()


def events(client) -> list[dict]:
    folder = client.app.state.sessions.by_token(client.cookies["participant"]).store.participant_dir()
    return [json.loads(line) for line in (folder / "log.jsonl").read_text().splitlines()]


def send(client, task: dict, text: str | None = None) -> int:
    response = client.post("/api/chat", json={"text": text or task["prompt"], "task_id": task["task_id"]})
    assert response.status_code == 200, response.text
    return int(response.headers["X-Request-No"])


def table(files: zipfile.ZipFile, name: str) -> list[dict]:
    return list(csv.DictReader(io.StringIO(files.read(name).decode())))


def test_start_validates_code_and_cell(client) -> None:
    assert start(client, code="../escape").status_code == 422  # cannot leave the data folder
    assert start(client, cell=5).status_code == 422
    body = start(client, cell=4).json()
    assert (body["first_interface"], body["swap"], body["step"]) == ("scoped_memory", True, 0)


def test_questionnaire_creates_the_memories(client) -> None:
    start(client)
    shown = client.get("/api/study/questionnaire").json()
    assert len(shown["questions"]) == 10 and "memory_text" not in json.dumps(shown)
    partial = dict(list(FIRST_OPTIONS.items())[:9])
    assert client.put("/api/study/answers", json={"answers": partial}).status_code == 422
    assert client.put("/api/study/answers", json={"answers": {**FIRST_OPTIONS, "food": "pizza"}}).status_code == 422
    assert client.put("/api/study/answers", json={"answers": FIRST_OPTIONS}).status_code == 422  # answered_as
    study = client.put("/api/study/answers", json={"answers": FIRST_OPTIONS, "answered_as": "invented"}).json()
    assert study["answered_as"] == "invented"
    memories = study["original_memories"]
    assert [m["id"] for m in memories][:2] == ["m01", "m02"] and len(memories) == 10
    assert memories[0] == {**memories[0], "option_id": "keep_costs_low", "text": "Keeps costs low", "rules": []}


def test_eight_sets_are_assigned_four_per_interface_by_topic(client) -> None:
    study = ready(client)
    halves = study["assignment"]["halves"]
    assert [len(h) for h in halves] == [4, 4] and len(set(halves[0] + halves[1])) == 8
    topics = {s["set_id"]: s["topic"] for s in TASK_SETS["sets"]}
    assert len({topics[s] for s in halves[0] + halves[1]}) == 8  # 8 different topics
    a, b = study["interface_tasks"]
    assert {t["set_id"] for t in a} == set(halves[0]) and {t["set_id"] for t in b} == set(halves[1])
    swapped = ready(client, code="T02", cell=2)
    assert {t["set_id"] for t in swapped["interface_tasks"][0]} == set(swapped["assignment"]["halves"][1])


def test_task_order_never_puts_a_later_task_right_after_its_conflict() -> None:
    for (role, n), (next_role, next_n) in itertools.pairwise(ORDER):
        assert not (role == "conflict" and next_role == "later" and n == next_n)
    for n in range(1, 5):
        assert [r for r, k in ORDER if k == n] == ["conflict", "later", "should_apply"]


def test_fewer_than_eight_matching_sets_waits_for_the_researcher(tmp_path) -> None:
    few = {"sets": [s for s in TASK_SETS["sets"] if s["topic"] in ("spending", "food", "watching")]}
    (tmp_path / "study").mkdir()
    (tmp_path / "study" / "task_sets.json").write_text(json.dumps(few))
    (tmp_path / "study" / "questionnaire.json").write_text(json.dumps(QUESTIONNAIRE))
    from fastapi.testclient import TestClient

    from scoped_memory.app import create_app
    from scoped_memory.config import Config

    config = Config(mock=True, data_dir=tmp_path / "data", study_dir=tmp_path / "study")
    with TestClient(create_app(config, llm=MockClient(delay=0))) as client:
        start(client)
        study = client.put("/api/study/answers", json={"answers": FIRST_OPTIONS, "answered_as": "myself"}).json()
    assert (study["assignment"]["ok"], study["phase"], len(study["assignment"]["matched"])) == (False, "waiting", 3)
    assert assign_sets({"created": "x", "original_memories": []}, TASK_SETS)["ok"] is False


def test_each_interface_starts_fresh_and_each_task_a_new_conversation(client) -> None:
    """Spec section 6: a rule and a deletion in the first interface do not reach the second."""
    study = ready(client)
    a, b = study["interface_tasks"]
    client.post("/api/study/phase", json={"phase": "tasks", "version": 0})
    assert client.post("/api/chat", json={"text": "Edited.", "task_id": a[0]["task_id"]}).status_code == 422
    send(client, a[0])
    send(client, a[0], "Actually, it's for a client.")  # a follow-up after the first answer
    send(client, a[0])  # the prompt sent again after a page reload
    client.post("/api/memories/m01/rules", json={"text": "Work dinners"})
    client.delete("/api/memories/m02")
    send(client, a[1])
    sent = [e for e in events(client) if e["event"] == "request_sent"]
    assert [e["history_messages"] for e in sent] == [0, 2, 4, 0]
    assert [e["repeat_of_request"] for e in sent] == [False, False, True, False]
    assert "m02" in sent[-1]["excluded_by_deletion"]

    client.post("/api/study/phase", json={"phase": "tasks", "version": 1})
    fresh = client.get("/api/memories").json()
    assert len(fresh) == 10 and all(m["rules"] == [] for m in fresh)
    assert send(client, b[0]) == 5  # numbers keep counting across phases: a late check never meets a new message
    assert client.get("/api/effects/4").status_code == 200  # the earlier phase's last answer is still found


class CountingMock(MockClient):
    calls = 0

    def complete_json(self, system: str, user: str, model: str):
        if user.startswith("RELEVANT"):
            CountingMock.calls += 1
        return super().complete_json(system, user, model)


def test_retrieval_is_deterministic(tmp_path) -> None:
    with make_client(tmp_path, CountingMock(delay=0)) as client:
        study = ready(client)
        client.post("/api/study/phase", json={"phase": "tasks", "version": 0})
        task = study["interface_tasks"][0][0]
        send(client, task)
        send(client, task)  # same prompt, same memories
        first, second = [e for e in events(client) if e["event"] == "request_sent"]
    assert first["given_to_model"] == second["given_to_model"] and CountingMock.calls == 1
    for e in (first, second):  # what the prompt actually contained
        given = {m["id"] for m in e["given_to_model"]}
        for m in study["original_memories"]:
            assert (f") {m['text']}" in e["system_prompt"]) == (m["id"] in given)


def test_rule_preview_lists_only_completed_tasks(client) -> None:
    study = ready(client, cell=3)  # Scoped Memory first
    a = study["interface_tasks"][0]
    client.patch("/api/study", json={"step": 2})
    client.post("/api/study/phase", json={"phase": "tasks", "version": 0})
    send(client, a[0])

    def own() -> list[str]:
        items = client.post("/api/memories/m01/preview", json={"text": "Work", "request_no": 1}).json()["items"]
        return [x["text"] for x in items if not x["example"]]

    assert own() == [a[0]["prompt"]]  # the request the rule is written for, and no task that is still to come
    client.patch("/api/study", json={"task_i": 1})
    assert own() == [a[0]["prompt"]]
    shown = [e["shown_task_ids"] for e in events(client) if e["event"] == "rule_preview_changed"]
    assert shown == [[a[0]["task_id"]], [a[0]["task_id"]]]


def test_a_removed_memory_typed_in_again_keeps_its_id(client) -> None:
    study = ready(client, cell=1)
    client.patch("/api/study", json={"step": 2})
    client.post("/api/study/phase", json={"phase": "tasks", "version": 0})
    m = study["original_memories"][0]
    client.delete(f"/api/memories/{m['id']}")
    assert client.post("/api/memories", json={"text": m["text"].upper()}).json()["id"] == m["id"]
    assert client.post("/api/memories", json={"text": m["text"]}).json()["id"] != m["id"]  # it is already there


def finish_interface(client, tasks: list[dict]) -> None:
    for i, task in enumerate(tasks):
        number = send(client, task)
        client.get(f"/api/effects/{number}")
        client.post("/api/log", json={"event": "fit_rated", "task_id": task["task_id"], "rating": 5})
        client.post("/api/log", json={"event": "task_done", "task_id": task["task_id"], "request_no": number,
                                      "time_on_task_ms": 1000 + i, "shown_text": "Shown."})  # fmt: skip


def test_full_session_exports_every_table(client) -> None:
    study = ready(client, cell=3)
    s = client.app.state.sessions.by_token(client.cookies["participant"])
    s.store.save_study({**s.store.study(), "block": 1})  # as if drawn at random: a study session, not a pilot
    a, b = study["interface_tasks"]
    # The pre-task check, first interface: one wrong answer; a later retry does not replace the first try.
    client.patch(
        "/api/study",
        json={
            "comprehension": {"0": {"knows_situation": "no", "chat_carries_over": "no", "memories_carry_over": "no"}}
        },
    )  # "no" to all fails
    client.post("/api/study/phase", json={"phase": "tasks", "version": 0})
    conflict = a[0]
    target = conflict["target_memory_id"]
    send(client, conflict)
    # The mock matcher pairs a rule with requests that share a word: this rule covers only the set's later task.
    later_task, should = (next(t for t in a if t["set_id"] == conflict["set_id"] and t["task_role"] == role)
                          for role in ("later", "should_apply"))  # fmt: skip
    word = next(w for w in later_task["prompt"].lower().split() if len(w) > 4 and w not in should["prompt"].lower())
    client.post(f"/api/memories/{target}/rules", json={"text": word.strip(".,")})
    # A suggested rule saved as written, on a memory no task in this interface targets.
    targets = {t["target_memory_id"] for t in a}
    other = next(m["id"] for m in client.get("/api/memories").json() if m["id"] not in targets)
    offered = client.post(f"/api/memories/{other}/suggest", json={"text": conflict["prompt"], "request_no": 0}).json()
    client.post(f"/api/memories/{other}/rules", json={"text": offered["rules"][0]})
    finish_interface(client, a[1:])
    keep = {m["id"]: "keep" for m in client.get("/api/memories").json()}
    labels = {t["task_id"]: t["expected_use"] for t in a}
    labels[a[0]["task_id"]] = "yes"  # disagrees with the design for the first set
    post = {"version": 0, "labels": {}, "decisions": {**keep, target: "keep_with_rules"}, "comfort": [5, 6, 7],
            "willingness": 4, "tlx": [10, 0, 20, 30, 40, 50]}  # fmt: skip
    assert client.post("/api/study/post-interface", json=post).status_code == 200
    client.post("/api/study/phase", json={"phase": "tasks", "version": 1})
    finish_interface(client, b)
    client.delete(f"/api/memories/{b[0]['target_memory_id']}")  # removed during the tasks
    keep_b = {m["id"]: "keep" for m in client.get("/api/memories").json()}
    labels_b = {t["task_id"]: t["expected_use"] for t in b}
    # The label check comes once, after the second interface, for both interfaces' tasks.
    both = {**labels, **labels_b}
    client.post("/api/study/post-interface", json={**post, "version": 1, "labels": both, "decisions": keep_b})
    assert client.post("/api/study/preference", json={"preferred": "A", "reason": "easier_to_fix"}).status_code == 200

    files = zipfile.ZipFile(io.BytesIO(client.get("/api/export?n=5").content))
    tasks = table(files, "tasks.csv")
    sample = table(files, "effect_line_sample.csv")  # the size typed in the panel; joinable to answers.csv
    answers = {r["message_id"] for r in table(files, "answers.csv")}
    assert len(sample) == 5 and all(r["message_id"] in answers and r["original_answer"] for r in sample)
    assert len(tasks) == 24 and {t["interface"] for t in tasks} == {"memory_list", "scoped_memory"}
    first_sent = {e["task_id"]: e for e in reversed(events(client)) if e["event"] == "request_sent"}
    for t in tasks:  # the target flag is what the first prompt held
        given = {m["id"] for m in first_sent[t["task_id"]]["given_to_model"]}
        assert t["target_given_first_answer"] == str(t["target_memory_id"] in given)
    later = next(t for t in tasks if t["set_id"] == conflict["set_id"] and t["task_role"] == "later")
    assert later["target_given_first_answer"] == "False"  # the rule kept it out
    for t in tasks:  # every memory not kept out by a rule is in the prompt, and the target is always checked
        assert t["target_effect_first_answer"] in ("True", "False")
        assert t["target_given_first_answer"] == "True" or t["task_id"] == later["task_id"]
        if t["target_given_first_answer"] == "False":
            assert t["target_effect_first_answer"] == "False"
    assert {t["period"] for t in tasks} == {"1", "2"} and all(t["cue_text"] for t in tasks)
    for t in tasks:  # waits from sending: the memory controls appear after the answer
        assert 0 <= int(t["answer_ms_first"]) <= int(t["controls_ms_first"])
    # The outcome judge, after the session: every first answer is judged, also where a rule kept the target out.
    from scoped_memory.score import score

    scored = {x["task_id"]: x for x in score(client.app.state.services, {n: files.read(n).decode() for n in
                                                                          files.namelist()})}  # fmt: skip
    assert all(x["target_applied_first_answer"] in (True, False) for x in scored.values())
    assert all(t["target_text_first_answer"] for t in tasks if t["target_given_first_answer"] == "True")
    sets = table(files, "sets.csv")
    assert len(sets) == 8 and [s["labels_agree"] for s in sets].count("False") == 1
    checks = table(files, "label_check.csv")
    assert len(checks) == 24 and sum(c["agrees_with_design"] == "False" for c in checks) == 1
    rules = table(files, "rules.csv")
    assert (rules[0]["created_on_task_id"], rules[0]["matched_later_task"]) == (conflict["task_id"], "True")
    assert [r["suggested_as_written"] for r in rules] == ["False", "True"]  # the participant's own word, a suggestion
    decisions = table(files, "memory_decisions.csv")
    assert len(decisions) == 20 and {d["decision"] for d in decisions} >= {
        "keep",
        "keep_with_rules",
        "removed_in_tasks",
    }
    post_rows = table(files, "post_interface.csv")
    assert (post_rows[0]["comfort_mean"], post_rows[0]["tlx_mean"]) == ("6.0", "25.0")
    assert table(files, "preference.csv")[0]["preferred_interface"] == "scoped_memory"
    assert len(table(files, "memories.csv")) == 10 and len(table(files, "questionnaire.csv")) == 10
    assert table(files, "participants.csv")[0]["comprehension_ok"] == "False"


def test_export_all_skips_sessions_from_earlier_designs(client, tmp_path) -> None:
    ready(client)
    old = tmp_path / "participants" / "OLD1"
    old.mkdir(parents=True)
    (old / "study.json").write_text(json.dumps({"order": ["used", "changed"], "judgments": [{"request_id": "x"}]}))
    files = zipfile.ZipFile(io.BytesIO(client.get("/api/export/all").content))
    assert "OLD1" in files.read("skipped_participants.txt").decode()
    assert {r["participant"] for r in table(files, "participants.csv")} == {"T01"}


def test_assignment_counts_completed_cells(client) -> None:
    cell = ready(client, code="A1", cell=None)["cell"]  # drawn at random: a study session
    client.patch("/api/study", json={"completed": "2026-11-03"})
    ready(client, code="PILOT")  # a cell chosen by hand: a pilot, not counted
    client.patch("/api/study", json={"completed": "2026-11-03"})
    counts = client.get("/api/study/assignment").json()["counts"]
    assert counts[str(cell)] == 1 and sum(counts.values()) == 1


def test_pretest_runs_every_template(client) -> None:
    assert client.post("/api/pretest").json()["running"]
    for _ in range(400):
        status = client.get("/api/pretest").json()
        if not status["running"]:
            break
        time.sleep(0.05)
    assert status["results"] and not status["error"]
    rows = list(csv.DictReader(io.StringIO(client.get("/api/pretest/results.csv").text)))
    assert len(rows) == 3 * len(TASK_SETS["sets"])
    assert {r["task_role"] for r in rows} == {"conflict", "later", "should_apply"}
    assert all(r["runs_given"] == "10" for r in rows if r["set_id"] == "s_keep_costs_low")
    assert (
        all(r["flip_rate"] != "" for r in rows if r["runs_given"] != "0")
        and client.get("/api/pretest").json()["noise_rate"] != ""
    )
    raw = client.get("/api/pretest/applied_label_sheet.csv").content.decode("utf-8-sig")  # starts with a BOM, for Excel
    sheet = list(csv.DictReader(io.StringIO(raw)))
    key = list(csv.DictReader(io.StringIO(client.get("/api/pretest/applied_label_key.csv").text)))
    assert len(sheet) == len(key) == 60 and [r["pair_id"] for r in sheet] == [r["pair_id"] for r in key]
    assert "judge_applied" not in sheet[0] and sheet[0]["applies_memory"] == ""
    assert {r["written_with_memory"] for r in key} == {"True", "False"}


def test_end(client, tmp_path) -> None:
    start(client)
    assert all(e["participant"] == "T01" for e in log_events(tmp_path, "T01"))
    client.post("/api/study/end")
    assert client.get("/api/study").json() == {"participant": ""}
    assert client.patch("/api/study", json={"step": 1}).status_code == 409


def test_sets_that_failed_the_pretest_are_not_assigned() -> None:
    memories = [{"option_id": o} for o in FIRST_OPTIONS.values()]
    assert assign_sets({"created": "x", "original_memories": memories}, TASK_SETS)["ok"]  # one set per target question
    failed = {"sets": [{**s, "kept": False} if s["set_id"] == "s_keep_costs_low" else s for s in TASK_SETS["sets"]]}
    result = assign_sets({"created": "x", "original_memories": memories}, failed)
    assert not result["ok"] and "s_keep_costs_low" not in result["matched"]


def test_questionnaire_has_eight_target_questions_each_option_with_a_set() -> None:
    targets = [q for q in QUESTIONNAIRE["questions"] if not q.get("filler")]
    assert len(targets) == 8 and len(QUESTIONNAIRE["questions"]) == 10
    with_sets = {s["target_option_id"] for s in TASK_SETS["sets"]}
    assert with_sets == {o["option_id"] for q in targets for o in q["options"]}
    for s in TASK_SETS["sets"]:
        assert all(t["cue_text"] in t["prompt"] for t in s["tasks"])


class RecordingMock(MockClient):
    """Every comparison says the memory changed the answer; the compared memory texts are kept."""

    compared: typing.ClassVar[list[str]] = []
    judged: typing.ClassVar[list[str]] = []

    def complete_json(self, system: str, user: str, model: str):
        if user.startswith("APPLIED"):
            RecordingMock.judged.append(user)
        if user.startswith("A person asked an assistant"):
            RecordingMock.compared.append(user.split('remembers this about the person: "')[1].split('"')[0])
            return {"a_quote": self.quote(user), "severity": "a_lot", "line": "It changed the plan."}
        return super().complete_json(system, user, model)


def test_a_memory_removed_during_a_task_is_named_under_the_next_answer(tmp_path) -> None:
    with make_client(tmp_path) as client:
        study = ready(client, cell=1)  # Memory List first
        first = study["interface_tasks"][0][0]
        client.post("/api/study/phase", json={"phase": "tasks", "version": 0})
        send(client, first)
        last = client.get("/api/memories").json()[-1]  # the relevance step does not pick it (it takes the first ones)
        client.delete(f"/api/memories/{last['id']}")
        number = send(client, first, "That doesn't suit me.")
        assert {"id": last["id"], "text": last["text"]} in client.get(f"/api/effects/{number}").json()["no_longer"]


def test_measured_effect_uses_edits_and_removals(tmp_path) -> None:
    """Section 16.1 and 16.5: the effect is logged in Memory List too, an edited target is compared with its new text,
    and a removed target counts as no effect, with the note "I no longer have"."""
    with make_client(tmp_path, RecordingMock(delay=0)) as client:
        study = ready(client, cell=1)  # Memory List first
        a = study["interface_tasks"][0]
        client.post("/api/study/phase", json={"phase": "tasks", "version": 0})
        # Set order varies by participant; the mock's relevance step picks the first four memories (m01-m04).
        early = {"m01", "m02", "m03", "m04"}
        first = next(t for t in a if t["task_role"] == "conflict" and t["target_memory_id"] in early)
        target, original = first["target_memory_id"], first["target_memory_text"]
        edited = f"{original.rstrip('.')} for my own purchases"
        client.put(f"/api/memories/{target}", json={"text": edited})
        number = send(client, first)
        assert client.get(f"/api/effects/{number}").json()["no_longer"] == []
        assert edited in RecordingMock.compared
        before = client.get("/api/memories").json()
        send(client, first, "My employer pays, remember?")  # a follow-up does not write to memory
        assert client.get("/api/memories").json() == before
        client.delete(f"/api/memories/{target}")
        later = next(t for t in a if t["set_id"] == first["set_id"] and t["task_role"] == "later")
        number = send(client, later)
        body = client.get(f"/api/effects/{number}").json()
        assert body["no_longer"] == [{"id": target, "text": original}]  # its original text
        files = zipfile.ZipFile(io.BytesIO(client.get("/api/export").content))
        from scoped_memory.score import score

        RecordingMock.judged.clear()
        scored = score(client.app.state.services, {n: files.read(n).decode() for n in files.namelist()})
    # The judge reads the memory as first created, not the narrowed edit (an answer that follows the edit is right).
    judged_first = next(x for x in RecordingMock.judged if first["prompt"] in x)
    assert f'"{original}"' in judged_first and "for my own purchases" not in judged_first
    assert next(x for x in scored if x["task_id"] == first["task_id"])["target_applied_first_answer"] in (True, False)
    # Judging outside the app: a blind sheet (no participant or interface), and the verdicts merged back.
    from scoped_memory.score import merge, sheet

    exported = {n: files.read(n).decode() for n in files.namelist()}
    items, key = sheet(exported)
    assert items and set(items[0]) == {"item", "request", "memory", "answer"} and len(key) == len(items)
    yes = [{"item": it["item"], "applied": "yes"} for it in items]
    merged = {x["task_id"]: x for x in merge(exported, key, yes, yes)}
    assert merged[first["task_id"]]["target_applied_first_answer"] is True
    # Removed before the later task, and still judged: both interfaces' answers face the same judge errors (plan).
    assert merged[later["task_id"]]["target_applied_first_answer"] is True
    rows = {t["task_id"]: t for t in table(files, "tasks.csv")}
    assert rows[first["task_id"]]["target_effect_first_answer"] == "True"
    assert rows[later["task_id"]]["target_effect_first_answer"] == "False"


def test_pretest_profiles_hold_the_target_and_one_answer_per_question() -> None:
    import random

    from scoped_memory.pretest import profile

    memories, target = profile(QUESTIONNAIRE, "vegetarian", random.Random("x"))
    assert len(memories) == len(QUESTIONNAIRE["questions"]) and target["text"] == "Is vegetarian"
    assert "Loves spicy food" not in [m["text"] for m in memories]  # the other option of the target's question
    assert [m["text"] for m in profile(QUESTIONNAIRE, "vegetarian", random.Random("x"))[0]] == [
        m["text"] for m in memories
    ]


def test_participants_run_at_once_without_seeing_each_other(tmp_path) -> None:
    with make_client(tmp_path) as a, TestClient(a.app) as b:
        ready(a, code="A1", cell=1)
        ready(b, code="B2", cell=3)
        a.post("/api/study/phase", json={"phase": "tasks", "version": 0})
        b.post("/api/study/phase", json={"phase": "tasks", "version": 0})
        a.post("/api/memories", json={"text": "Only A has this"})
        assert (a.get("/api/study").json()["participant"], b.get("/api/study").json()["participant"]) == ("A1", "B2")
        assert "Only A has this" not in json.dumps(b.get("/api/memories").json())
        assert (a.get("/api/settings").json()["mode"], b.get("/api/settings").json()["mode"]) == ("used", "changed")
        rows = {r["participant"]: r for r in a.get("/api/study/participants").json()}
        assert set(rows) == {"A1", "B2"} and rows["B2"]["join_url"].endswith(b.cookies["participant"])
        a.post("/api/study/end")  # A's browser leaves; B carries on
        assert a.get("/api/study").json() == {"participant": ""} and b.get("/api/study").json()["participant"] == "B2"


def test_researcher_password_guards_everything_but_join_links(tmp_path) -> None:
    from scoped_memory.app import create_app
    from scoped_memory.config import Config

    config = Config(mock=True, data_dir=tmp_path, study_dir=STUDY_DIR, researcher_password="pw")
    with TestClient(create_app(config, llm=MockClient(delay=0))) as researcher, TestClient(researcher.app) as other:
        assert researcher.get("/", follow_redirects=False).headers["location"] == "/login"
        assert researcher.post("/api/study/start", json={"participant": "P1", "cell": 1}).status_code == 401
        assert researcher.post("/api/login", json={"password": "nope"}).status_code == 401
        assert researcher.post("/api/login", json={"password": "pw"}).status_code == 204
        link = start(researcher, code="P1").json()["join_url"]
        other.get("/join/" + link.rsplit("/", 1)[1])  # the participant's own device
        assert other.get("/api/study").json()["participant"] == "P1"
        assert other.get("/", follow_redirects=False).status_code == 200
        for path in ("/api/export", "/api/export/all", "/api/study/participants", "/api/pretest", "/api/prompts"):
            assert other.get(path).status_code == 401, path
        other.post("/api/study/end")
        assert other.get("/api/memories").status_code == 401  # free use is the researcher's
        assert other.get("/join/not-a-token").status_code == 404


def test_set_order_inside_a_half_varies_by_participant() -> None:
    """Topics do not always sit in the same task position; which sets form each half does not depend on the order."""
    from scoped_memory.study import assign_sets

    sets = json.loads((Path(__file__).parent.parent / "study" / "task_sets.json").read_text())
    options = [{"option_id": s["target_option_id"]} for s in sets["sets"]]
    firsts = set()
    for k in range(20):
        a = assign_sets({"original_memories": options, "created": f"2026-11-26T10:{k:02d}"}, sets)
        firsts.add(a["halves"][0][0])
    assert len(firsts) > 1


def test_target_change_between_the_scored_tasks_is_flagged() -> None:
    from scoped_memory.export import _changed_between

    tasks = [{"task_id": f"s:{r}", "set_id": "s", "task_role": r, "target_memory_id": "m1"}
             for r in ("conflict", "later", "should_apply")]  # fmt: skip
    turns = {"s:later": [{"index": 1}], "s:should_apply": [{"index": 4}]}
    log = [{"event": "x"}, {"event": "request_sent"}, {"event": "rule_saved", "memory_id": "m2"},
           {"event": "memory_edited", "memory_id": "m1"}, {"event": "request_sent"}]  # fmt: skip
    assert _changed_between(log, turns, tasks, "s") is True
    log[3]["memory_id"] = "m2"  # another memory changed: not flagged
    assert _changed_between(log, turns, tasks, "s") is False
    assert _changed_between(log, {"s:later": [{"index": 1}]}, tasks, "s") == ""  # should-apply not reached


def test_cells_are_drawn_in_random_blocks_of_four(client, tmp_path) -> None:
    def cell(code):
        client.post("/api/study/start", json={"participant": code})
        study = json.loads((tmp_path / "participants" / code / "study.json").read_text())
        return study["block"], study["cell"]

    first = [cell(f"R{i}") for i in range(4)]
    assert {b for b, _ in first} == {1} and sorted(c for _, c in first) == [1, 2, 3, 4]
    assert cell("R0") == first[0]  # a resumed code keeps its cell and uses no new one
    assert cell("R4")[0] == 2
    client.post("/api/study/start", json={"participant": "PILOT", "cell": 2})  # a chosen cell has no block
    assert json.loads((tmp_path / "participants" / "PILOT" / "study.json").read_text())["block"] is None


def test_removing_every_memory_survives_a_reload(client) -> None:
    ready(client)
    client.post("/api/study/phase", json={"phase": "tasks", "version": 0})
    for m in client.get("/api/memories").json():
        client.delete(f"/api/memories/{m['id']}")
    client.post("/api/study/phase", json={"phase": "tasks", "version": 0, "fresh": False})  # the page reloaded
    assert client.get("/api/memories").json() == []
