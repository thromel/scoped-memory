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


# What the browser logs (static/js). Any other name is kept under "client_event", so a page cannot log a server event
# such as effect_computed, which export trusts (review, Nov 28).
CLIENT_EVENTS = {"comprehension_check", "consent_given", "error_shown", "fit_rated", "fix_chosen", "fix_opened",
                 "step_changed", "study_completed", "switch_changed", "task_done"}  # fmt: skip


@router.post("/log")
def client_log(event: dict[str, Any], s: ServicesDep) -> dict:
    """Events from the browser: switch_changed, fix_opened, fit_rated and so on."""
    name = str(event.pop("event", "client_event"))
    if name not in CLIENT_EVENTS:
        event["name"], name = name, "client_event"
    for key in ("ts", "participant", "mode", "memory_set", "interface"):  # the server sets these
        event.pop(key, None)
    # Identifiers export joins on must be plain: one event with a list here broke every export (fuzz, Dec 1).
    if "request_no" in event and (type(event["request_no"]) is not int):
        event.pop("request_no")
    for key in ("task_id", "memory_id"):
        if key in event and not isinstance(event[key], str):
            event.pop(key)
    s.log(name, **event)
    return {"ok": True}
