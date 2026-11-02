"""Study sessions: one participant at a time, each with their own folder, plus export."""

from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from .. import export
from ..config import INTERFACES, MODELS
from ..memory import MIN_CANDIDATES, as_memories, match, relevant
from ..schemas import FactsIn, JudgmentIn, PairIn, PairsIn, PhaseIn, QuestionnaireIn, StudyStartIn
from ..services import Services, ServicesDep
from ..study import (
    CELLS,
    build_requests,
    interface_of,
    interface_requests,
    judgment_items,
    original_memories,
    select_pairs,
    snapshot,
)

router = APIRouter(prefix="/api", tags=["study"])

# Fields only the server writes; a progress update cannot overwrite them.
DERIVED = {"cell", "first_interface", "order", "swap", "created", "original_memories", "memory_snapshot", "pairs",
           "requests", "candidates", "judgments", "selection", "selection_runs", "questionnaires"}  # fmt: skip


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _practice_memories() -> list[str]:
    """The example person's memories for the practice request, never the participant's own."""
    return json.loads(resources.files("scoped_memory").joinpath("practice_memories.json").read_text())["memories"]


def _study(s: Services) -> dict[str, Any]:
    study = s.store.study()
    if study is None:
        raise HTTPException(409, "No study session")
    return study


def _study_view(s: Services) -> dict[str, Any]:
    study = s.store.study() or {}
    view = {"participant": s.store.settings()["participant"], **study}
    if (study.get("selection") or {}).get("ok"):
        view["interface_requests"] = [interface_requests(study, v) for v in (0, 1)]
    return view


def _candidates(s: Services, study: dict[str, Any], requests: list[dict[str, Any]]) -> dict[str, list[str]]:
    """Retrieval on each pre-filled request against the original memories, before any rule exists. Run once, at the
    end of step 3, and reused for the judgments, the interfaces' logs and analysis."""
    original, model = snapshot(study), s.model()
    futures = {
        r["request_id"]: s.pool.submit(relevant, s.llm, s.prompts, original, r["text"], model, MIN_CANDIDATES)
        for r in requests
    }
    return {rid: [m["id"] for m in f.result()] for rid, f in futures.items()}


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
    first, swap = CELLS[body.cell]
    s.store.save_study(
        {
            "cell": body.cell,
            "first_interface": first,
            "order": [first, next(i for i in INTERFACES if i != first)],
            "swap": swap,
            "ai_hci_background": body.ai_hci_background,
            "step": 0,
            "phase": "tutorial",
            "req_i": 0,
            "created": _now(),
        }
    )
    s.log("study_started", cell=body.cell, first_interface=first, swap=swap)
    return _study_view(s)


@router.post("/study/end")
def end_study(s: ServicesDep) -> dict:
    s.log("study_left")
    s.store.update_settings(participant="", memory_set="own")
    s.turns.reset()
    return {"ok": True}


@router.patch("/study")
def patch_study(changes: dict[str, Any], s: ServicesDep) -> dict:
    """Save the participant's progress (step, phase, req_i, consent, completed, ai_hci_background)."""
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
    """The 8 request pairs, and the candidate memories of all 16 requests."""
    pairs = [p.model_dump() for p in body.pairs]
    study = _study(s)
    requests = build_requests(pairs)
    study["memory_snapshot"] = copy.deepcopy(study["original_memories"])  # before any edit, removal or rule
    study.update(pairs=pairs, requests=requests, candidates=_candidates(s, study, requests), selection=None)
    s.store.save_study(study)
    s.log("requests_saved", pair_types=[p["type"] for p in pairs], candidates=study["candidates"])
    return _study_view(s)


@router.post("/study/pairs/add")
def add_pair(body: PairIn, s: ServicesDep) -> dict:
    """One more pair, asked for by the researcher when selection fails. Its two requests are judged next."""
    study = _study(s)
    pairs = [*study["pairs"], body.model_dump()]
    requests = build_requests(pairs)
    new = requests[-2:]
    study.update(pairs=pairs, requests=requests, phase="judging")  # the failed selection stays for the panel
    study["candidates"] = {**study["candidates"], **_candidates(s, study, new)}
    s.store.save_study(study)
    s.log("pair_added", pair_id=new[0]["pair_id"], pair_type=body.type,
          candidates={r["request_id"]: study["candidates"][r["request_id"]] for r in new})  # fmt: skip
    return _study_view(s)


@router.post("/study/select")
def select(s: ServicesDep) -> dict:
    """Choose the 6 pairs after the before-task judgments. On failure the participant waits for the researcher."""
    study = _study(s)
    if any(item["memories"] for item in judgment_items(study, "before")):
        raise HTTPException(409, "Some before-task judgments are missing")
    study["selection"] = select_pairs(study)
    selection = study["selection"]
    study.setdefault("selection_runs", []).append(
        {
            "at": _now(),
            "ok": selection["ok"],
            "missing": selection["missing"],
            "pairs": len(study["pairs"]),
            "imbalance": selection["imbalance"],
        }
    )
    if not selection["ok"]:
        study["phase"] = "waiting"
    s.store.save_study(study)
    s.log("pairs_selected", **study["selection"])
    return _study_view(s)


@router.post("/study/phase")
def start_phase(body: PhaseIn, s: ServicesDep) -> dict:
    """Load the right memory store and mode: the example person's memories for practice; for tasks, the interface's
    own store, which starts as a fresh copy of the original memories with no rules."""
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
            s.store.save_memories(copy.deepcopy(snapshot(study)))
            s.turns.reset()
    s.log("phase_started", phase=body.phase, version=body.version + 1, fresh=body.fresh)
    return {**s.store.settings(), "models": MODELS}


# ---------- Judgments and questionnaires ----------
@router.get("/study/judgments/{phase}")
def get_judgments(phase: str, s: ServicesDep) -> dict:
    """The items for the judgment screen: every request before the task, the selected ones after."""
    if phase not in ("before", "after"):
        raise HTTPException(404, "No such phase")
    study = _study(s)
    if phase == "after" and not (study.get("selection") or {}).get("ok"):
        raise HTTPException(409, "No pairs selected yet")
    done = sum(j["phase"] == phase for j in study.get("judgments", []))
    return {"items": judgment_items(study, phase), "done": done}


@router.post("/study/judgments")
def add_judgment(body: JudgmentIn, s: ServicesDep) -> dict:
    study = _study(s)
    answer = body.model_dump()
    key = (body.phase, body.request_id, body.memory_id)
    study["judgments"] = [
        j for j in study.get("judgments", []) if (j["phase"], j["request_id"], j["memory_id"]) != key
    ] + [answer]
    s.store.save_study(study)
    s.log("judgment_given", **answer)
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
        if study.get("completed") and study.get("cell") in counts:
            counts[study["cell"]] += 1
    return {
        "counts": counts,
        "cells": {n: {"first_interface": f, "swap": w} for n, (f, w) in CELLS.items()},
        "next": min(CELLS, key=lambda n: (counts[n], n)),
    }


# ---------- Export ----------
def _rule_matches(s: Services, folder: Path, study: dict[str, Any], log: list[dict]) -> dict[str, dict[str, bool]]:
    """Rule id -> {request id: would the rule block its memory}, over every request where the rule's memory is a
    candidate. Uses the rule matcher on the pre-filled texts; cached in the participant's folder, so exports agree."""
    path = folder / "rule_matches.json"
    cached = s.store.read_json(path, {})
    texts = {r["request_id"]: r["text"] for r in study.get("requests", [])}
    for rule in export.saved_rules(log):
        if rule["rule_id"] in cached:
            continue
        ids = [rid for rid, mids in study.get("candidates", {}).items() if rule["memory_id"] in mids]
        hits = match(s.llm, s.prompts, [rule["rule_text"]], [texts[i] for i in ids], s.model())
        cached[rule["rule_id"]] = {rid: (k, 0) in hits for k, rid in enumerate(ids)}
    if cached:
        s.store.write_json(path, cached)
    return cached


def _export(s: Services, codes: list[str], name: str) -> Response:
    all_tables, logs, skipped = [], [], []
    for code in codes:
        folder = s.store.data_dir / "participants" / code
        study = s.store.read_json(folder / "study.json", {})
        if "cell" not in study:  # a session saved by an earlier study design: its tables would not fit
            skipped.append(code)
            continue
        log = s.store.read_log(folder)
        all_tables.append(export.tables(code, study, log, _rule_matches(s, folder, study, log)))
        logs.append((code, log))
    sample = export.effect_sample(logs, s.store.settings()["effect_sample_n"])
    return Response(
        export.zip_tables(all_tables, sample, skipped),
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
