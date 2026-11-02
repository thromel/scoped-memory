from __future__ import annotations

import csv
import io
import json
import zipfile

from scoped_memory.study import build_requests, interface_requests

from .conftest import chat, log_events

FACTS = [f"My fact {i}." for i in range(1, 11)]
TYPES = ["other_people", "work_or_paid", "personal_occasion"] * 2


def pairs(types=TYPES) -> list[dict]:
    return [
        {
            "type": t,
            "first": {"ask": f"Request {i} first.", "note": f"Note {i}a."},
            "second": {"ask": f"Request {i} second.", "note": f"Note {i}b."},
        }
        for i, t in enumerate(types, 1)
    ]


def start(client, code: str = "T01", first: str = "memory_list", **extra):
    return client.post("/api/study/start", json={"participant": code, "first_interface": first, **extra})


def ready(client, **extra) -> dict:
    """A session with facts and requests saved."""
    start(client, **extra)
    client.put("/api/study/facts", json={"facts": FACTS})
    return client.put("/api/study/pairs", json={"pairs": pairs()}).json()


def test_start_validates_code_and_interface(client) -> None:
    assert start(client, code="../escape").status_code == 422  # cannot leave the data folder
    assert start(client, first="used").status_code == 422
    body = start(client).json()
    assert (body["first_interface"], body["order"]) == ("memory_list", ["memory_list", "scoped_memory"])


def test_session_resumes_and_keeps_its_assignment(client, tmp_path) -> None:
    start(client)
    client.patch("/api/study", json={"step": 3, "first_interface": "scoped_memory"})  # derived fields are protected
    resumed = start(client, first="scoped_memory").json()
    assert (resumed["step"], resumed["first_interface"]) == (3, "memory_list")
    assert (tmp_path / "participants" / "T01" / "study.json").exists()


def test_pairs_need_two_of_each_type(client) -> None:
    start(client)
    lopsided = ["other_people"] * 3 + ["work_or_paid"] * 2 + ["personal_occasion"]
    assert client.put("/api/study/pairs", json={"pairs": pairs(lopsided)}).status_code == 422
    empty = pairs()
    empty[0]["second"]["note"] = " "
    assert client.put("/api/study/pairs", json={"pairs": empty}).status_code == 422


def test_sets_and_order_inside_an_interface() -> None:
    requests = build_requests(pairs())
    a = interface_requests({"requests": requests}, 0)
    # The pair entered first of each type goes to set 1; firsts of all 3 pairs, then seconds, in pair order.
    assert [r["request_id"] for r in a] == ["p1-first", "p2-first", "p3-first", "p1-second", "p2-second", "p3-second"]
    b = interface_requests({"requests": requests}, 1)
    assert [r["pair_id"] for r in b][:3] == ["p4", "p5", "p6"]
    assert interface_requests({"requests": requests, "swap": True}, 0) == b


def test_each_interface_starts_fresh(client) -> None:
    """Spec section 5: a rule and a removal in the first interface do not reach the second."""
    ready(client)
    client.post("/api/study/phase", json={"phase": "tasks", "version": 0})
    memories = client.get("/api/memories").json()
    assert [m["id"] for m in memories][:2] == ["m01", "m02"]
    chat(client, "Request 1 first.")
    client.post(f"/api/memories/{memories[0]['id']}/rules", json={"text": "Work dinners"})
    client.delete(f"/api/memories/{memories[1]['id']}")

    settings = client.post("/api/study/phase", json={"phase": "tasks", "version": 1}).json()
    assert (settings["memory_set"], settings["mode"]) == ("scoped_memory", "changed")
    fresh = client.get("/api/memories").json()
    assert [m["text"] for m in fresh] == FACTS
    assert all(m["rules"] == [] for m in fresh)
    number, _ = chat(client, "Request 4 first.")
    assert number == 1  # an empty conversation: numbering and history start again
    sent = [e for e in log_events_for(client) if e["event"] == "request_sent"][-1]
    assert sent["history_messages"] == 0


def log_events_for(client) -> list[dict]:
    folder = client.app.state.services.store.participant_dir()
    return [json.loads(line) for line in (folder / "log.jsonl").read_text().splitlines()]


def test_candidates_come_from_the_original_memories(client) -> None:
    ready(client)
    client.post("/api/study/phase", json={"phase": "tasks", "version": 0})
    client.delete("/api/memories/m01")  # removed before the request is sent
    response = client.post("/api/chat", json={"text": "Request 1 first.", "request_id": "p1-first"})
    assert response.status_code == 200
    client.post("/api/chat", json={"text": "Actually it's just me.", "request_id": "p1-first"})
    first, second = [e for e in log_events_for(client) if e["event"] == "request_sent"]
    assert first["candidate_ids"][0] == "m01"  # still a candidate, though removed
    assert "m01" in first["excluded_by_removal_or_edit"]
    assert "m01" not in {m["id"] for m in first["given_to_model"]}
    for m in first["given_to_model"]:  # what the prompt actually contained
        assert m["text"] in first["system_prompt"]
    assert (first["interface"], first["request_id"], second["turn_index"]) == ("memory_list", "p1-first", 2)
    assert second["history_messages"] == 2  # the correction is answered in the same conversation


def test_unchanged_store_gives_exactly_the_candidates(client) -> None:
    ready(client)
    client.post("/api/study/phase", json={"phase": "tasks", "version": 0})
    client.post("/api/chat", json={"text": "Request 1 first.", "request_id": "p1-first"})
    sent = next(e for e in log_events_for(client) if e["event"] == "request_sent")
    assert [m["id"] for m in sent["given_to_model"]] == sent["candidate_ids"]


def test_judgments_identification_questionnaire_and_export(client) -> None:
    ready(client, swap_ident=True)
    client.post("/api/study/phase", json={"phase": "tasks", "version": 1})
    number, _ = chat_request(client, "p4-first")
    client.get(f"/api/effects/{number}")
    client.post("/api/log", json={"event": "switch_changed", "request_no": number, "memory_id": "m02", "value": "off"})
    client.post("/api/log", json={"event": "fit_rated", "request_id": "p4-first", "rating": 5})
    client.post("/api/log", json={"event": "request_done", "request_id": "p4-first", "time_on_request_ms": 1200})

    items = client.get("/api/study/judgments").json()["items"]
    assert [i["request_id"] for i in items] == ["p4-first"]
    assert "answer" not in json.dumps(items)  # the judgment screen never shows answers
    for k, m in enumerate(items[0]["memories"]):
        judgment = {"request_id": "p4-first", "memory_id": m["id"], "judgment": "no", "response_time_ms": 900}
        assert client.post("/api/study/judgments", json={**judgment, "order_index": k}).status_code == 200

    pre = client.get("/api/study/identification/pre").json()
    assert pre["set"] == 2 and len(pre["items"]) == 4 and len(pre["memories"]) == 10
    assert "reference_shaped_ids" not in pre["items"][0]
    answer = {"item_id": pre["items"][0]["item_id"], "phase": "pre", "selected_ids": ["e01"], "response_time_ms": 5}
    client.post("/api/study/identification", json=answer)
    q = {"version": 1, "tlx": [10, 0, 20, 30, 40, 50], "control": 6, "trust": 5}
    assert client.post("/api/study/questionnaire", json=q).status_code == 200

    exported = client.get("/api/export")
    assert exported.headers["content-disposition"] == 'attachment; filename="study-data-T01.zip"'
    files = zipfile.ZipFile(io.BytesIO(exported.content))

    def table(name: str) -> list[dict]:
        return list(csv.DictReader(io.StringIO(files.read(name).decode())))

    request = next(r for r in table("requests.csv") if r["request_id"] == "p4-first")
    assert (request["interface"], request["sent_text"]) == ("scoped_memory", "Request 4 first.")
    assert request["fit_rating"] == "5"
    candidates = table("candidates.csv")
    m02 = next(c for c in candidates if c["memory_id"] == "m02")
    assert (m02["given_to_model"], m02["switched_off"], m02["used"]) == ("True", "True", "False")
    assert len(table("judgments.csv")) == len(candidates)
    assert table("questionnaire.csv")[0]["tlx_mean"] == "25.0"
    assert {"chat_turn", "switch_off"} <= {a["action"] for a in table("actions.csv")}
    assert len(table("effect_lines.csv")) == len(candidates)
    assert table("identification.csv")[0]["n_total"] == "10"
    assert "rater1_meaningful" in files.read("effect_line_sample.csv").decode()


def chat_request(client, request_id: str) -> tuple[int, str]:
    response = client.post("/api/chat", json={"text": "Request 4 first.", "request_id": request_id})
    return int(response.headers["X-Request-No"]), response.text


def test_assignment_counts_completed_cells(client) -> None:
    start(client, code="A1")
    client.patch("/api/study", json={"completed": "2026-11-02"})
    counts = client.get("/api/study/assignment").json()
    assert counts["counts"]["memory_list|no_swap"] == 1
    assert counts["next"] == {"first_interface": "memory_list", "swap": True}


def test_end(client, tmp_path) -> None:
    start(client)
    assert all(e["participant"] == "T01" for e in log_events(tmp_path, "T01"))
    client.post("/api/study/end")
    assert client.get("/api/study").json() == {"participant": ""}
    assert client.patch("/api/study", json={"step": 1}).status_code == 409


def section(fact: dict, k: int, answer: str = "it_depends") -> dict:
    requests = enumerate(fact["requests"])
    answers = [{"request_type": r["request_type"], "answer": answer, "order_index": j} for j, r in requests]
    return {"fact_id": fact["fact_id"], "order_index": k, "answers": answers, "rule_text": "Only for me."}


def test_shared_facts_are_stored_and_exported(client) -> None:
    ready(client)
    data = client.get("/api/study/shared-facts").json()
    assert len(data["facts"]) == 5 and all(len(f["requests"]) == 4 for f in data["facts"])
    assert data == client.get("/api/study/shared-facts").json()  # the random order is kept when resumed

    short = section(data["facts"][0], 0)
    short["answers"] = short["answers"][:3]
    assert client.post("/api/study/shared-facts", json=short).status_code == 422  # all four are required
    for k, fact in enumerate(data["facts"]):
        assert client.post("/api/study/shared-facts", json=section(fact, k)).status_code == 200
    client.post("/api/study/shared-facts/final", json={"choice": "Other", "other_text": "Ask once, then remember."})
    assert client.get("/api/study/shared-facts").json()["final_done"]

    files = zipfile.ZipFile(io.BytesIO(client.get("/api/export").content))
    rows = list(csv.DictReader(io.StringIO(files.read("shared_facts.csv").decode())))
    assert len(rows) == 21  # 20 answers and the closing question
    assert {r["request_type"] for r in rows[:20]} == {"self", "others", "paid_or_work", "broad"}
    assert all(r["request_text"] and r["fact_text"] for r in rows[:20])
    assert (rows[-1]["answer"], rows[-1]["reason_text"]) == ("Other", "Ask once, then remember.")
