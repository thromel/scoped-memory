"""Study sessions: one participant at a time, each with their own folder, plus export."""

from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from importlib import resources
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from .. import export
from ..config import INTERFACES, MODELS
from ..memory import as_memories
from ..schemas import (
    FactsIn,
    IdentificationIn,
    JudgmentIn,
    PairsIn,
    PhaseIn,
    QuestionnaireIn,
    SharedFactIn,
    SharedFinalIn,
    StudyStartIn,
)
from ..services import Services, ServicesDep
from ..study import (
    CELLS,
    build_requests,
    cell,
    ident_set,
    interface_of,
    interface_requests,
    judgment_items,
    original_memories,
    shared_facts_order,
)

router = APIRouter(prefix="/api", tags=["study"])

# Fields only the server writes; a progress update cannot overwrite them.
DERIVED = {"first_interface", "order", "swap", "swap_ident", "created", "original_memories", "requests",
           "judgments", "identification", "questionnaires", "judgment_items", "shared_facts",
           "shared_final"}  # fmt: skip


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _practice_memories() -> list[str]:
    """The example person's memories for the practice request, never the participant's own."""
    return json.loads(resources.files("scoped_memory").joinpath("practice_memories.json").read_text())["memories"]


def _identification(s: Services) -> dict[str, Any]:
    """The researcher's identification file (example user and 8 answers)."""
    path = s.config.study_dir / "identification_items.json"
    if not path.exists():
        raise HTTPException(500, f"Missing {path}")
    return json.loads(path.read_text())


def _shared_facts(s: Services) -> dict[str, Any]:
    """The researcher's step-8 file: facts, their four requests, and the closing question."""
    path = s.config.study_dir / "shared_facts.json"
    if not path.exists():
        raise HTTPException(500, f"Missing {path}")
    return json.loads(path.read_text())


def _study(s: Services) -> dict[str, Any]:
    study = s.store.study()
    if study is None:
        raise HTTPException(409, "No study session")
    return study


def _study_view(s: Services) -> dict[str, Any]:
    study = s.store.study() or {}
    view = {"participant": s.store.settings()["participant"], **study}
    if study.get("requests"):
        view["interface_requests"] = [interface_requests(study, v) for v in (0, 1)]
    return view


@router.get("/study")
def get_study(s: ServicesDep) -> dict:
    return _study_view(s)


@router.post("/study/start")
def start_study(body: StudyStartIn, s: ServicesDep) -> dict:
    """Start a participant's session, or resume it if their folder already exists."""
    s.store.update_settings(participant=body.participant, memory_set="own")
    s.turns.reset()
    if s.store.study() is not None:
        s.log("study_resumed")
        return _study_view(s)
    first = body.first_interface
    s.store.save_study(
        {
            "first_interface": first,
            "order": [first, next(i for i in INTERFACES if i != first)],
            "swap": body.swap,
            "swap_ident": body.swap_ident,
            "step": 0,
            "phase": "tutorial",
            "req_i": 0,
            "created": _now(),
        }
    )
    s.log("study_started", first_interface=first, swap=body.swap, swap_ident=body.swap_ident)
    return _study_view(s)


@router.post("/study/end")
def end_study(s: ServicesDep) -> dict:
    s.log("study_left")
    s.store.update_settings(participant="", memory_set="own")
    s.turns.reset()
    return {"ok": True}


@router.patch("/study")
def patch_study(changes: dict[str, Any], s: ServicesDep) -> dict:
    """Save the participant's progress (step, phase, req_i, consent, completed)."""
    study = _study(s)
    s.store.save_study({**study, **{k: v for k, v in changes.items() if k not in DERIVED}})
    return _study_view(s)


@router.put("/study/facts")
def save_facts(body: FactsIn, s: ServicesDep) -> dict:
    """The step-2 facts, kept unchanged as the original memories both interfaces start from."""
    study = _study(s)
    s.store.save_study({**study, "facts": body.facts, "original_memories": original_memories(body.facts)})
    s.log("facts_saved", count=len(body.facts))
    return _study_view(s)


@router.put("/study/pairs")
def save_pairs(body: PairsIn, s: ServicesDep) -> dict:
    pairs = [p.model_dump() for p in body.pairs]
    study = _study(s)
    s.store.save_study({**study, "pairs": pairs, "requests": build_requests(pairs)})
    s.log("requests_saved", pair_types=[p["type"] for p in pairs])
    return _study_view(s)


@router.post("/study/phase")
def start_phase(body: PhaseIn, s: ServicesDep) -> dict:
    """Load the right memory store and mode: the example person's memories for practice; for tasks, the interface's
    own store, which starts as a fresh copy of the original memories with no rules and an empty conversation."""
    study = _study(s)
    iface = interface_of(study, body.version)
    mode = INTERFACES[iface]
    if body.phase == "practice":
        s.store.update_settings(memory_set="practice", mode=mode)
        s.store.save_memories(as_memories(_practice_memories()))
        s.turns.reset()
    else:
        s.store.update_settings(memory_set=iface, mode=mode)
        if body.fresh or not s.store.memories():
            s.store.save_memories(copy.deepcopy(study.get("original_memories", [])))
            s.turns.reset()
    s.log("phase_started", phase=body.phase, version=body.version + 1, fresh=body.fresh)
    return {**s.store.settings(), "models": MODELS}


# ---------- Judgments, identification, questionnaires ----------
@router.get("/study/judgments")
def get_judgments(s: ServicesDep) -> dict:
    """The (request, candidate memory) items, built once from the log and kept in the study file."""
    study = _study(s)
    if "judgment_items" not in study:
        study["judgment_items"] = judgment_items(study, export.sent_requests(s.store.read_log()), study["created"])
        s.store.save_study(study)
    return {"items": study["judgment_items"], "done": study.get("judgments", [])}


@router.post("/study/judgments")
def add_judgment(body: JudgmentIn, s: ServicesDep) -> dict:
    study = _study(s)
    answer = body.model_dump()
    study["judgments"] = [
        j for j in study.get("judgments", []) if (j["request_id"], j["memory_id"]) != (body.request_id, body.memory_id)
    ] + [answer]
    s.store.save_study(study)
    s.log("judgment_given", **answer)
    return {"ok": True}


@router.get("/study/identification/{phase}")
def get_identification(phase: str, s: ServicesDep) -> dict:
    """The example user and the 4 answers for this phase, without the reference answers."""
    if phase not in ("pre", "post"):
        raise HTTPException(404, "No such phase")
    study, ident = _study(s), _identification(s)
    number = ident_set(study, phase)
    items = [{k: v for k, v in i.items() if k != "reference_shaped_ids"} for i in ident["items"] if i["set"] == number]
    done = [a["item_id"] for a in study.get("identification", []) if a["phase"] == phase]
    return {"set": number, "memories": ident["example_user"]["memories"], "items": items, "done": done}


@router.post("/study/identification")
def add_identification(body: IdentificationIn, s: ServicesDep) -> dict:
    study = _study(s)
    answer = {**body.model_dump(), "set": ident_set(study, body.phase)}
    study["identification"] = [a for a in study.get("identification", []) if a["item_id"] != body.item_id] + [answer]
    s.store.save_study(study)
    s.log("identification_answered", **answer)
    return {"ok": True}


@router.post("/study/questionnaire")
def add_questionnaire(body: QuestionnaireIn, s: ServicesDep) -> dict:
    study = _study(s)
    iface = interface_of(study, body.version)
    answer = body.model_dump(exclude={"version"})
    study.setdefault("questionnaires", {})[iface] = answer
    s.store.save_study(study)
    s.log("questionnaire_answered", questionnaire_interface=iface, **answer)
    return {"ok": True}


@router.get("/study/shared-facts")
def get_shared_facts(s: ServicesDep) -> dict:
    """Step 8: the facts and requests in this participant's random order, and what is already answered."""
    study, data = _study(s), _shared_facts(s)
    return {
        "facts": shared_facts_order(data["facts"], study["created"]),
        "final_question": data["final_question"],
        "final_options": data["final_options"],
        "done": [f["fact_id"] for f in study.get("shared_facts", [])],
        "final_done": "shared_final" in study,
    }


@router.post("/study/shared-facts")
def add_shared_fact(body: SharedFactIn, s: ServicesDep) -> dict:
    """One section's answers, saved with the fact and request texts as shown."""
    study, data = _study(s), _shared_facts(s)
    fact = next((f for f in data["facts"] if f["fact_id"] == body.fact_id), None)
    if fact is None:
        raise HTTPException(404, "No such fact")
    texts = {r["request_type"]: r["text"] for r in fact["requests"]}
    if {a.request_type for a in body.answers} != set(texts):
        raise HTTPException(422, "Answer each of the four requests once")
    section = body.model_dump()
    section["fact_text"] = fact["text"]
    for a in section["answers"]:
        a["request_text"] = texts[a["request_type"]]
    study["shared_facts"] = [f for f in study.get("shared_facts", []) if f["fact_id"] != body.fact_id] + [section]
    s.store.save_study(study)
    s.log("shared_fact_answered", **section)
    return {"ok": True}


@router.post("/study/shared-facts/final")
def add_shared_final(body: SharedFinalIn, s: ServicesDep) -> dict:
    study = _study(s)
    study["shared_final"] = {**body.model_dump(), "question": _shared_facts(s)["final_question"]}
    s.store.save_study(study)
    s.log("shared_final_answered", **study["shared_final"])
    return {"ok": True}


@router.get("/study/consent")
def consent(s: ServicesDep) -> dict:
    path = s.config.study_dir / "consent.md"
    return {"text": path.read_text() if path.exists() else ""}


@router.get("/study/assignment")
def assignment(s: ServicesDep) -> dict:
    """Completed participants per counterbalancing cell, and the cell with the fewest for the next participant."""
    counts = dict.fromkeys(CELLS, 0)
    for code in s.store.participant_codes():
        study = s.store.read_json(s.store.data_dir / "participants" / code / "study.json")
        if study.get("completed") and "first_interface" in study:
            counts[cell(study)] += 1
    first, swap = min(CELLS, key=lambda c: counts[c]).split("|")
    return {"counts": counts, "next": {"first_interface": first, "swap": swap == "swap"}}


# ---------- Export ----------
def _export(s: Services, codes: list[str], name: str) -> Response:
    ident = _identification(s)
    all_tables, logs = [], []
    for code in codes:
        folder = s.store.data_dir / "participants" / code
        study = s.store.read_json(folder / "study.json", {})
        log = s.store.read_log(folder)
        all_tables.append(export.tables(code, study, log, ident))
        logs.append((code, log))
    sample = export.effect_sample(logs, s.store.settings()["effect_sample_n"])
    return Response(
        export.zip_tables(all_tables, sample),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{name}.zip"'},
    )


@router.get("/export")
def export_participant(s: ServicesDep) -> Response:
    """The current participant's study data as one zip of CSV tables."""
    code = s.store.settings()["participant"]
    if not code:
        raise HTTPException(409, "No study session")
    return _export(s, [code], f"study-data-{code}")


@router.get("/export/all")
def export_all(s: ServicesDep) -> Response:
    return _export(s, s.store.participant_codes(), "study-data-all")
