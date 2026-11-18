"""The prompts editor in the researcher panel."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from ..prompts import SPECS, PromptError
from ..schemas import PromptIn
from ..services import ServicesDep, require_researcher

router = APIRouter(prefix="/api/prompts", tags=["prompts"], dependencies=[Depends(require_researcher)])


def _check_name(name: str) -> None:
    if name not in SPECS:
        raise HTTPException(404, "No such prompt")


@router.get("")
def list_prompts(s: ServicesDep) -> list[dict]:
    return s.prompts.describe()


@router.put("/{name}")
def edit_prompt(name: str, body: PromptIn, s: ServicesDep) -> dict:
    _check_name(name)
    try:
        old, missing = s.prompts.update(name, body.text)
    except PromptError as e:
        raise HTTPException(400, str(e)) from e
    s.log("prompt_changed", name=name, old_text=old, new_text=s.prompts.get(name), prompts_version=s.prompts.version())
    return {"ok": True, "missing": missing}


@router.delete("/{name}")
def reset_prompt(name: str, s: ServicesDep) -> dict:
    _check_name(name)
    old = s.prompts.reset(name)
    if old is not None:
        s.log(
            "prompt_changed", name=name, old_text=old, new_text=SPECS[name].default, prompts_version=s.prompts.version()
        )
    return {"ok": True}
