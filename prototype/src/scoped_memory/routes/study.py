"""Study sessions: one participant at a time, each with their own folder, plus export."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from importlib import resources
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response

from ..config import MODELS
from ..memory import as_memories
from ..schemas import PhaseIn, StudyStartIn
from ..services import Services, ServicesDep

router = APIRouter(prefix="/api", tags=["study"])


def _practice_memories() -> list[str]:
    """The example person's memories for the practice request, never the participant's own."""
    return json.loads(resources.files("scoped_memory").joinpath("practice_memories.json").read_text())["memories"]


def _study_view(s: Services) -> dict[str, Any]:
    return {"participant": s.store.settings()["participant"], **(s.store.study() or {})}


@router.get("/study")
def get_study(s: ServicesDep) -> dict:
    return _study_view(s)


@router.post("/study/start")
def start_study(body: StudyStartIn, s: ServicesDep) -> dict:
    """Start a participant's session, or resume it if their folder already exists."""
    if body.order[0] == body.order[1]:
        raise HTTPException(400, "Pick two different versions")
    s.store.update_settings(participant=body.participant, memory_set="own")
    s.turns.reset()
    if s.store.study() is not None:
        s.log("study_resumed")
        return _study_view(s)
    s.store.save_study(
        {
            "order": body.order,
            "swap": body.swap,
            "step": 0,
            "phase": "tutorial",
            "req_i": 0,
            "created": datetime.now(timezone.utc).isoformat(),
        }
    )
    s.log("study_started", order=body.order, swap=body.swap)
    return _study_view(s)


@router.post("/study/end")
def end_study(s: ServicesDep) -> dict:
    s.log("study_left")
    s.store.update_settings(participant="", memory_set="own")
    s.turns.reset()
    return {"ok": True}


@router.patch("/study")
def patch_study(changes: dict[str, Any], s: ServicesDep) -> dict:
    """Save the participant's progress and answers (step, phase, facts, requests, ratings and so on)."""
    study = s.store.study()
    if study is None:
        raise HTTPException(409, "No study session")
    s.store.save_study({**study, **changes})
    return _study_view(s)


@router.post("/study/phase")
def start_phase(body: PhaseIn, s: ServicesDep) -> dict:
    """Load the right memories and version: example memories for practice, the participant's facts for tasks."""
    study = s.store.study()
    if study is None:
        raise HTTPException(409, "No study session")
    mode = study["order"][body.version]
    if body.phase == "practice":
        s.store.update_settings(memory_set="practice", mode=mode)
        s.store.save_memories(as_memories(_practice_memories()))
    else:
        # Every version starts from the same memories, the participant's facts, with no rules (fairness).
        s.store.update_settings(memory_set="own", mode=mode)
        s.store.save_memories(as_memories(study.get("facts", [])))
    s.turns.reset()
    s.log("phase_started", phase=body.phase, version=body.version + 1)
    return {**s.store.settings(), "models": MODELS}


@router.get("/export")
def export(s: ServicesDep) -> Response:
    """Everything for the current participant, as one JSON file."""
    participant = s.store.settings()["participant"] or s.config.participant
    data = {
        "participant": participant,
        "exported": datetime.now(timezone.utc).isoformat(),
        "study": s.store.study(),
        "memories": s.store.own_memories(),
        "log": s.store.read_log(),
    }
    return Response(
        json.dumps(data, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="scoped-memory-{participant}.json"'},
    )
