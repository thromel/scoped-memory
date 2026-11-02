from __future__ import annotations

import csv
import io
import json
import zipfile

from scoped_memory.llm import MockClient
from scoped_memory.study import interface_requests

from .conftest import log_events, make_client

FACTS = [f"My fact {i}." for i in range(1, 11)]
# Pairs 1-8: three "other people", three "work or paid", two "personal occasion".
TYPES = ["other_people", "work_or_paid", "personal_occasion"] * 2 + ["other_people", "work_or_paid"]


def pairs(types=TYPES) -> list[dict]:
    return [
        {
            "type": t,
            "first": {"ask": f"Request {i} first.", "note": f"Note {i}a."},
            "second": {"ask": f"Request {i} second.", "note": f"Note {i}b."},
        }
        for i, t in enumerate(types, 1)
    ]


def start(client, code: str = "T01", cell: int = 1, **extra):
    return client.post("/api/study/start", json={"participant": code, "cell": cell, **extra})


def judge(client, phase: str, verdict=None) -> int:
    """Answer every open item: by default No for m01 on second requests and Yes otherwise."""
    verdict = verdict or (lambda rid, mid: "no" if rid.endswith("second") and mid == "m01" else "yes")
    n = 0
    for item in client.get(f"/api/study/judgments/{phase}").json()["items"]:
        for m in item["memories"]:
            body = {
                "phase": phase,
                "request_id": item["request_id"],
                "memory_id": m["id"],
                "judgment": verdict(item["request_id"], m["id"]),
                "response_time_ms": 500,
                "order_index": n,
            }
            assert client.post("/api/study/judgments", json=body).status_code == 200
            n += 1
    return n


def ready(client, **extra) -> dict:
    """A session with facts, 8 pairs, before-task judgments and a successful selection."""
    start(client, **extra)
    client.put("/api/study/facts", json={"facts": FACTS})
    client.put("/api/study/pairs", json={"pairs": pairs()})
    judge(client, "before")
    return client.post("/api/study/select").json()


def events(client) -> list[dict]:
    folder = client.app.state.services.store.participant_dir()
    return [json.loads(line) for line in (folder / "log.jsonl").read_text().splitlines()]


def send(client, request_id: str, text: str | None = None) -> int:
    text = text or f"Request {request_id[1]} {request_id.split('-')[1]}."
    response = client.post("/api/chat", json={"text": text, "request_id": request_id})
    assert response.status_code == 200
    return int(response.headers["X-Request-No"])


def test_start_validates_code_and_cell(client) -> None:
    assert start(client, code="../escape").status_code == 422  # cannot leave the data folder
    assert start(client, cell=5).status_code == 422
    body = start(client, cell=4, ai_hci_background=True).json()
    assert (body["first_interface"], body["swap"], body["ai_hci_background"]) == ("scoped_memory", True, True)


def test_session_resumes_and_keeps_its_assignment(client, tmp_path) -> None:
    start(client)
    client.patch("/api/study", json={"step": 3, "first_interface": "scoped_memory"})  # derived fields are protected
    resumed = start(client, cell=3).json()
    assert (resumed["step"], resumed["first_interface"], resumed["cell"]) == (3, "memory_list", 1)
    assert (tmp_path / "participants" / "T01" / "study.json").exists()


def test_pairs_need_eight_with_two_of_each_type(client) -> None:
    start(client)
    client.put("/api/study/facts", json={"facts": FACTS})
    assert client.put("/api/study/pairs", json={"pairs": pairs(TYPES[:6])}).status_code == 422
    one_personal = ["other_people"] * 4 + ["work_or_paid"] * 3 + ["personal_occasion"]
    assert client.put("/api/study/pairs", json={"pairs": pairs(one_personal)}).status_code == 422
    empty = pairs()
    empty[0]["second"]["note"] = " "
    assert client.put("/api/study/pairs", json={"pairs": empty}).status_code == 422
    study = client.put("/api/study/pairs", json={"pairs": pairs()}).json()
    assert len(study["candidates"]) == 16 and study["candidates"]["p1-first"] == ["m01", "m02", "m03", "m04"]


def test_selection_picks_one_pair_of_each_type_per_interface(client) -> None:
    start(client)
    client.put("/api/study/facts", json={"facts": FACTS})
    client.put("/api/study/pairs", json={"pairs": pairs()})
    assert client.post("/api/study/select").status_code == 409  # judgments missing
    assert judge(client, "before") == 64  # 16 requests x 4 candidates
    study = client.post("/api/study/select").json()
    assert study["selection"]["ok"]
    chosen = {p["pair_id"]: p["set"] for p in study["selection"]["pairs"] if p["set"]}
    assert chosen == {"p1": 1, "p2": 1, "p3": 1, "p4": 2, "p5": 2, "p6": 2}  # ties go to entry order
    left = {p["pair_id"]: p["reason_not_selected"] for p in study["selection"]["pairs"] if not p["set"]}
    assert set(left) == {"p7", "p8"} and all(left.values())
    a = [r["request_id"] for r in study["interface_requests"][0]]
    assert a == ["p1-first", "p2-first", "p3-first", "p1-second", "p2-second", "p3-second"]
    assert interface_requests({**study, "swap": True}, 0) == study["interface_requests"][1]


def test_failed_selection_waits_for_an_added_pair(client) -> None:
    start(client)
    client.put("/api/study/facts", json={"facts": FACTS})
    client.put("/api/study/pairs", json={"pairs": pairs()})
    judge(client, "before", lambda rid, mid: "yes" if rid == "p6-second" else ("no" if mid == "m01" else "yes"))
    study = client.post("/api/study/select").json()
    assert (study["selection"]["ok"], study["selection"]["missing"], study["phase"]) == (
        False,
        ["personal_occasion"],
        "waiting",
    )
    extra = {"type": "personal_occasion", "first": {"ask": "A.", "note": "a"}, "second": {"ask": "B.", "note": "b"}}
    study = client.post("/api/study/pairs/add", json=extra).json()
    assert study["phase"] == "judging" and len(study["pairs"]) == 9
    items = client.get("/api/study/judgments/before").json()["items"]
    assert {i["request_id"] for i in items if i["memories"]} == {"p9-first", "p9-second"}
    judge(client, "before", lambda rid, mid: "no" if mid == "m01" else "yes")
    study = client.post("/api/study/select").json()
    assert study["selection"]["ok"]
    assert {p["pair_id"] for p in study["selection"]["pairs"] if p["set"]} >= {"p3", "p9"}


def test_each_interface_starts_fresh_and_each_request_a_new_conversation(client) -> None:
    """Spec section 6: a rule and a removal in the first interface do not reach the second."""
    ready(client)
    client.post("/api/study/phase", json={"phase": "tasks", "version": 0})
    send(client, "p1-first")
    send(client, "p1-first", "The kids aren't coming.")
    client.post("/api/memories/m01/rules", json={"text": "Work dinners"})
    client.delete("/api/memories/m02")
    send(client, "p2-first")
    sent = [e for e in events(client) if e["event"] == "request_sent"]
    assert [e["history_messages"] for e in sent] == [0, 2, 0]  # follow-ups see their request only
    assert sent[1]["message_id"] == "p1-first-2"

    settings = client.post("/api/study/phase", json={"phase": "tasks", "version": 1}).json()
    assert (settings["memory_set"], settings["mode"]) == ("scoped_memory", "changed")
    fresh = client.get("/api/memories").json()
    assert [m["text"] for m in fresh] == FACTS and all(m["rules"] == [] for m in fresh)
    assert send(client, "p4-first") == 1


def test_candidates_are_reused_and_prompts_logged(client) -> None:
    ready(client)
    client.post("/api/study/phase", json={"phase": "tasks", "version": 0})
    send(client, "p1-first")
    client.delete("/api/memories/m01")
    edited = client.post("/api/chat", json={"text": "Edited request 2.", "request_id": "p2-first"})
    assert edited.status_code == 422  # scored requests are sent exactly as written
    send(client, "p2-first")
    send(client, "p2-first", "Extra context, after the first answer.")  # follow-ups are free text
    first, second, _ = [e for e in events(client) if e["event"] == "request_sent"]
    assert [m["id"] for m in first["given_to_model"]] == first["candidate_ids"]  # unchanged store
    assert second["candidate_ids"] == ["m01", "m02", "m03", "m04"]  # from step 3, though m01 is removed
    assert "m01" in second["excluded_by_removal_or_edit"]
    for e in (first, second):  # what the prompt actually contained
        given = {m["id"] for m in e["given_to_model"]}
        for i, fact in enumerate(FACTS, 1):
            assert (f") {fact}" in e["system_prompt"]) == (f"m{i:02d}" in given)


def test_dont_use_again_removes_and_is_logged(client) -> None:
    ready(client)
    client.post("/api/study/phase", json={"phase": "tasks", "version": 0})
    send(client, "p1-first")
    assert client.post("/api/memories/m03/dont-use").json()["id"] == "m03"
    assert "m03" not in {m["id"] for m in client.get("/api/memories").json()}
    assert any(e["event"] == "dont_use_again" and e["request_id"] == "p1-first" for e in events(client))


def test_after_judgments_cover_selected_requests_in_a_new_order(client) -> None:
    ready(client)
    before = [i["request_id"] for i in client.get("/api/study/judgments/before").json()["items"]]
    after = [i["request_id"] for i in client.get("/api/study/judgments/after").json()["items"]]
    assert len(before) == 16 and len(after) == 12
    assert {r[:2] for r in after} == {"p1", "p2", "p3", "p4", "p5", "p6"}
    assert after != [r for r in before if r in after]
    assert "answer" not in json.dumps(client.get("/api/study/judgments/after").json())  # no answers shown


def test_export_tables_and_blind_coding_sheet(client) -> None:
    ready(client)
    client.post("/api/study/phase", json={"phase": "tasks", "version": 1})  # Scoped Memory gets set 2
    for rid in ("p4-first", "p4-second"):
        number = send(client, rid)
        client.get(f"/api/effects/{number}")
    number = send(client, "p4-second", "Actually it's for work.")
    client.get(f"/api/effects/{number}")
    client.post("/api/log", json={"event": "switch_changed", "request_no": number, "memory_id": "m02", "value": "off"})
    client.post("/api/memories/m01/rules", json={"text": "Work dinners"})
    client.post("/api/log", json={"event": "fit_rated", "request_id": "p4-second", "rating": 5})
    client.post(
        "/api/log",
        json={
            "event": "request_done",
            "request_id": "p4-second",
            "request_no": number,
            "time_on_request_ms": 1200,
            "shown_text": "The answer without m02.",
        },
    )
    judge(client, "after")
    q = {"version": 1, "tlx": [10, 0, 20, 30, 40, 50], "control": 6, "trust": 5}
    assert client.post("/api/study/questionnaire", json=q).status_code == 200

    exported = client.get("/api/export")
    assert exported.headers["content-disposition"] == 'attachment; filename="study-data-T01.zip"'
    files = zipfile.ZipFile(io.BytesIO(exported.content))

    def table(name: str) -> list[dict]:
        return list(csv.DictReader(io.StringIO(files.read(name).decode())))

    assert len(table("requests.csv")) == 16 and len(table("pairs.csv")) == 8
    request = next(r for r in table("requests.csv") if r["request_id"] == "p4-second")
    assert (request["interface"], request["n_turns"], request["final_message_id"]) == (
        "scoped_memory",
        "2",
        "p4-second-2",
    )
    assert request["fit_rating"] == "5"
    m02 = next(c for c in table("candidates.csv") if c["request_id"] == "p4-second" and c["memory_id"] == "m02")
    assert (m02["given_to_model_first_answer"], m02["given_to_model_final_answer"], m02["switched_off"]) == (
        "True", "False", "True")  # fmt: skip
    answers = [a for a in table("answers.csv") if a["request_id"] == "p4-second"]
    assert [(a["is_first"], a["is_final"]) for a in answers] == [("True", "False"), ("False", "True")]
    assert {j["phase"] for j in table("judgments.csv")} == {"before", "after"}
    assert table("rules.csv")[0]["created_on_request_id"] == "p4-second"
    assert {r["request_id"] for r in table("rule_matches.csv")} == set(client.get("/api/study").json()["candidates"])
    assert table("questionnaire.csv")[0]["tlx_mean"] == "25.0"

    sheet = files.read("coding_sheet.csv").decode()
    assert sheet.splitlines()[0] == "item_id,request_text,answer_text,memory_text,coder_consistent_use"
    assert "T01" not in sheet and "scoped_memory" not in sheet and "memory_list" not in sheet
    for note in ("because of your rules", "What your memories changed", "Memories used", "Showing the answer"):
        assert note not in sheet  # no interface notes in the answers
    key = table("coding_key.csv")
    assert {k["answer_type"] for k in key} == {
        "first_answer_first_request", "first_answer_second_request", "final_answer_second_request"}  # fmt: skip
    first_p4 = [k for k in key if k["request_id"] == "p4-second" and k["answer_type"] == "first_answer_second_request"]
    assert {k["message_id"] for k in first_p4} == {"p4-second-1"}  # before the correction
    final = next(r for r in table("coding_sheet.csv") if r["item_id"] in
                 {k["item_id"] for k in key if k["answer_type"].startswith("final")})  # fmt: skip
    assert final["answer_text"] == "The answer without m02."  # what the participant saw when moving on


def test_assignment_counts_completed_cells(client) -> None:
    start(client, code="A1")
    client.patch("/api/study", json={"completed": "2026-11-02"})
    counts = client.get("/api/study/assignment").json()
    assert counts["counts"]["1"] == 1 and counts["next"] == 2


def test_end(client, tmp_path) -> None:
    start(client)
    assert all(e["participant"] == "T01" for e in log_events(tmp_path, "T01"))
    client.post("/api/study/end")
    assert client.get("/api/study").json() == {"participant": ""}
    assert client.patch("/api/study", json={"step": 1}).status_code == 409


def test_rule_preview_lists_only_completed_requests(client) -> None:
    ready(client)
    client.patch("/api/study", json={"step": 4})  # Assistant A (Memory List, set 1)
    client.post("/api/study/phase", json={"phase": "tasks", "version": 0})
    send(client, "p1-first")

    def preview() -> list[str]:
        body = {"text": "Work dinners", "request_no": 1}
        own = client.post("/api/memories/m01/preview", json=body).json()["items"]
        return [x["text"] for x in own if not x["example"]]

    assert preview() == []  # the request on screen is not completed yet, and nothing later may show
    client.patch("/api/study", json={"req_i": 2})  # p1-first and p2-first are done
    assert preview() == ["Request 1 first.", "Request 2 first."]
    shown = [e["shown_request_ids"] for e in events(client) if e["event"] == "rule_preview_changed"]
    assert shown == [[], ["p1-first", "p2-first"]]


def test_scoring_uses_the_snapshot(client) -> None:
    ready(client)
    client.put("/api/study/facts", json={"facts": [f"Changed fact {i}." for i in range(1, 11)]})  # after step 3
    texts = {m["text"] for i in client.get("/api/study/judgments/after").json()["items"] for m in i["memories"]}
    assert texts and texts <= set(FACTS)
    client.post("/api/study/phase", json={"phase": "tasks", "version": 0})
    assert [m["text"] for m in client.get("/api/memories").json()] == FACTS


def personal_pair() -> dict:
    return {"type": "personal_occasion", "first": {"ask": "A.", "note": "a"}, "second": {"ask": "B.", "note": "b"}}


def short_of_personal(client, also_ineligible=()) -> dict:
    """Pair 6 (personal) is not eligible, and neither are also_ineligible; selection fails for personal occasions."""
    start(client)
    client.put("/api/study/facts", json={"facts": FACTS})
    client.put("/api/study/pairs", json={"pairs": pairs()})
    all_yes = {"p6-second", *(f"{p}-second" for p in also_ineligible)}
    judge(client, "before", lambda rid, mid: "yes" if rid in all_yes else ("no" if mid == "m01" else "yes"))
    return client.post("/api/study/select").json()


def test_failed_selection_shows_why_each_pair_is_not_eligible(client) -> None:
    study = short_of_personal(client)
    p6 = next(p for p in study["selection"]["pairs"] if p["pair_id"] == "p6")
    assert (p6["eligible"], p6["reason_not_selected"], p6["second_request"]) == (
        False, "no candidate judged No", "Request 6 second.")  # fmt: skip
    assert [c["judgment"] for c in p6["second_candidates"]] == ["yes"] * 4
    assert [r["ok"] for r in study["selection_runs"]] == [False]


def test_after_one_extra_pair_another_type_fills_in(client) -> None:
    short_of_personal(client)
    client.post("/api/study/pairs/add", json=personal_pair())
    judge(client, "before", lambda rid, mid: "yes")  # the extra pair is not eligible either
    study = client.post("/api/study/select").json()
    assert study["selection"]["ok"] and study["phase"] != "waiting"
    assert study["selection"]["imbalance"] == [
        {"set": 2, "missing_type": "personal_occasion", "substitute_pair_id": "p7", "substitute_type": "other_people"}
    ]
    sets = {p["pair_id"]: p["set"] for p in study["selection"]["pairs"] if p["set"]}
    assert sets == {"p1": 1, "p2": 1, "p3": 1, "p4": 2, "p5": 2, "p7": 2}
    assert [r["ok"] for r in study["selection_runs"]] == [False, True]
    files = zipfile.ZipFile(io.BytesIO(client.get("/api/export").content))
    rows = {r["pair_id"]: r for r in csv.DictReader(io.StringIO(files.read("pairs.csv").decode()))}
    assert rows["p7"]["substitute_for"] == "personal_occasion" and rows["p9"]["reason_not_selected"]


def test_without_enough_eligible_pairs_any_type_is_asked_for(client) -> None:
    short_of_personal(client, also_ineligible=("p7", "p8"))
    client.post("/api/study/pairs/add", json=personal_pair())
    judge(client, "before", lambda rid, mid: "yes")
    study = client.post("/api/study/select").json()
    assert (study["selection"]["ok"], study["selection"]["need_any_type"], study["phase"]) == (False, True, "waiting")
    assert not any(p["set"] or p["substitute_for"] for p in study["selection"]["pairs"])


def test_export_all_skips_sessions_from_earlier_designs(client, tmp_path) -> None:
    ready(client)
    old = tmp_path / "participants" / "OLD1"
    old.mkdir(parents=True)
    (old / "study.json").write_text(json.dumps({"order": ["used", "changed"], "judgments": [{"request_id": "x"}]}))
    files = zipfile.ZipFile(io.BytesIO(client.get("/api/export/all").content))
    assert "OLD1" in files.read("skipped_participants.txt").decode()
    assert {r["participant"] for r in csv.DictReader(io.StringIO(files.read("participants.csv").decode()))} == {"T01"}


class PicksNothing(MockClient):
    """Retrieval picks no memory, as it did for "Help me prepare for the next Python lab."."""

    def complete_json(self, system: str, user: str, model: str):
        if user.startswith("RELEVANT"):
            return {"ids": []}
        if user.startswith("RANK"):
            return {"ids": ["m05", "m02", "m09", "m01"]}
        return super().complete_json(system, user, model)


def test_candidates_are_topped_up_to_three(tmp_path) -> None:
    with make_client(tmp_path, PicksNothing(delay=0)) as client:
        start(client)
        client.put("/api/study/facts", json={"facts": FACTS})
        study = client.put("/api/study/pairs", json={"pairs": pairs()}).json()
    assert study["candidates"]["p1-first"] == ["m02", "m05", "m09"]  # the three best ranked, in memory order


def test_an_unchanged_final_answer_is_coded_once(client) -> None:
    ready(client)
    client.post("/api/study/phase", json={"phase": "tasks", "version": 1})
    number = send(client, "p4-second")  # no follow-up: the final answer is the first one
    client.post("/api/log", json={"event": "request_done", "request_id": "p4-second", "request_no": number})
    files = zipfile.ZipFile(io.BytesIO(client.get("/api/export").content))
    sheet = list(csv.DictReader(io.StringIO(files.read("coding_sheet.csv").decode())))
    key = list(csv.DictReader(io.StringIO(files.read("coding_key.csv").decode())))
    assert (len(sheet), len(key)) == (4, 8)  # 4 candidates, each answer type keyed to the same item
    assert {k["item_id"] for k in key} == {r["item_id"] for r in sheet}


def test_resending_the_request_after_a_reload_is_not_a_correction(client) -> None:
    ready(client)
    client.post("/api/study/phase", json={"phase": "tasks", "version": 0})
    send(client, "p1-first")
    send(client, "p1-first")  # the page was reloaded and the request sent again
    files = zipfile.ZipFile(io.BytesIO(client.get("/api/export").content))
    actions = [a for a in csv.DictReader(io.StringIO(files.read("actions.csv").decode())) if a["action"] == "chat_turn"]
    assert [a["details"] for a in actions] == ["turn 1", "turn 2 repeat"]
    request = next(
        r for r in csv.DictReader(io.StringIO(files.read("requests.csv").decode())) if r["request_id"] == "p1-first"
    )
    assert request["n_turns"] == "1"
