"""Request bodies. Text fields are stripped and must not be empty."""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints, field_validator

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Mode = Literal["hidden", "used", "changed"]
Interface = Literal["memory_list", "scoped_memory"]


class TextIn(BaseModel):
    text: Text


class ChatIn(BaseModel):
    text: Text
    task_id: str | None = None  # the study task this message belongs to


class RegenerateIn(BaseModel):
    exclude: list[str]


class SettingsIn(BaseModel):
    mode: Mode | None = None
    model: str | None = None
    model_picker: bool | None = None
    effect_sample_n: Annotated[int, Field(ge=1, le=10000)] | None = None
    scope_method: Literal["cards", "editor"] | None = None


Label = Literal["use", "dont_use"]


class RuleIn(BaseModel):
    text: Text
    source: Literal["editor", "cards"] = "editor"
    cards: list[dict[str, str]] = []  # labelled cards: {"text", "label"}, with the original request first


class ForkPickIn(BaseModel):
    memory_id: str
    pick: Literal["with", "without", "not_sure"]
    button_order: list[str] = []
    ms_to_pick: int | None = None


class CardsStartIn(BaseModel):
    memory_id: str
    request_no: int
    opened_from: str = "fix"


class CardLabelsIn(BaseModel):
    labels: dict[str, Label]  # card id -> label
    ms: dict[str, int] = {}  # card id -> ms from showing the cards to the label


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
    cell: Literal[1, 2, 3, 4]  # counterbalancing cell: first interface x which half of the sets goes first

    @field_validator("participant")
    @classmethod
    def safe_code(cls, value: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", value):  # also keeps the code inside the data folder
            raise ValueError("Use letters, digits, - or _ for the participant code (up to 32)")
        return value


class PhaseIn(BaseModel):
    phase: Literal["practice", "tasks"]
    version: Literal[0, 1]  # position in the session: 0 = Assistant A, 1 = Assistant B
    fresh: bool = True  # False when resuming: keep the interface's memories and rules


class AnswersIn(BaseModel):
    answers: dict[str, Text]  # question id -> option id


YesNo = Literal["yes", "no"]
Agree = Annotated[int, Field(ge=1, le=7)]
Slider = Annotated[int, Field(ge=0, le=100)]


class AgreementIn(BaseModel):
    """The agreement check after a set's should-apply task."""

    set_id: Text
    conflict: YesNo  # in the first two tasks, should the assistant have used the memory?
    should_apply: YesNo  # in the last task?


class PostInterfaceIn(BaseModel):
    version: Literal[0, 1]
    decisions: dict[str, Literal["keep", "keep_with_rules", "delete"]]  # memory id -> decision
    comfort: Annotated[list[Agree], Field(min_length=3, max_length=3)]
    willingness: Agree
    tlx: Annotated[list[Slider], Field(min_length=6, max_length=6)]  # mental, physical, temporal, performance, ...


class PreferenceIn(BaseModel):
    preferred: Literal["A", "B", "none"]
    reason: Literal["fewer_wrong_answers", "easier_to_fix", "kept_useful_memories", "simpler_to_use",
                    "more_in_control", "other"]  # fmt: skip


class RestoreIn(BaseModel):
    """A removed memory, sent back by Undo."""

    id: Text
    text: Text
    saved: str
    rules: list[dict[str, Any]] = []
