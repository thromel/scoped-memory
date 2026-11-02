"""Request bodies. Text fields are stripped and must not be empty."""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints, field_validator

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Mode = Literal["hidden", "used", "changed"]


class TextIn(BaseModel):
    text: Text


class RegenerateIn(BaseModel):
    exclude: list[str]


class SettingsIn(BaseModel):
    mode: Mode | None = None
    model: str | None = None
    model_picker: bool | None = None


class RuleCheckIn(BaseModel):
    text: Text
    request_no: int


class RuleFixIn(BaseModel):
    text: Text
    request: Text
    should_stop: bool


class PromptIn(BaseModel):
    text: str  # empty text gets a clearer message from the prompt check than a 422


class StudyStartIn(BaseModel):
    participant: str
    order: Annotated[list[Mode], Field(min_length=2, max_length=2)]
    swap: bool = False

    @field_validator("participant")
    @classmethod
    def safe_code(cls, value: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", value):  # also keeps the code inside the data folder
            raise ValueError("Use letters, digits, - or _ for the participant code (up to 32)")
        return value


class PhaseIn(BaseModel):
    phase: Literal["practice", "tasks"]
    version: Literal[0, 1]


class RestoreIn(BaseModel):
    """A removed memory, sent back by Undo."""

    id: Text
    text: Text
    saved: str
    rules: list[dict[str, Any]] = []
