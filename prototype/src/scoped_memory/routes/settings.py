"""Version (mode), model and model picker, plus events sent by the browser."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from ..config import MODELS
from ..schemas import SettingsIn
from ..services import ServicesDep

router = APIRouter(prefix="/api", tags=["settings"])


@router.get("/settings")
def get_settings(s: ServicesDep) -> dict:
    return {**s.store.settings(), "models": MODELS}


@router.put("/settings")
def put_settings(body: SettingsIn, s: ServicesDep) -> dict:
    if body.model is not None and body.model not in MODELS:
        raise HTTPException(400, "Unknown model")
    old = s.store.settings()
    new = s.store.update_settings(**body.model_dump(exclude_none=True))
    changed = [k for k in new if new[k] != old[k]]
    if changed:
        s.log("setting_changed", **{f"old_{k}": old[k] for k in changed}, **{f"new_{k}": new[k] for k in changed})
    return {**new, "models": MODELS}


@router.post("/log")
def client_log(event: dict[str, Any], s: ServicesDep) -> dict:
    """Events from the browser: switch_changed, fix_opened, fit_rated, questionnaire_answered and so on."""
    name = str(event.pop("event", "client_event"))
    event.pop("ts", None)  # the server sets the time and identity fields
    event.pop("participant", None)
    s.log(name, **event)
    return {"ok": True}
