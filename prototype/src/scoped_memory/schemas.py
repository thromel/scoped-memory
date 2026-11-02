"""Request bodies. Text fields are stripped and must not be empty."""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints, field_validator

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Mode = Literal["hidden", "used", "changed"]
Interface = Literal["memory_list", "scoped_memory"]
PairType = Literal["other_people", "work_or_paid", "personal_occasion"]


class TextIn(BaseModel):
    text: Text


class ChatIn(BaseModel):
    text: Text
    request_id: str | None = None  # the study request this message belongs to


class RegenerateIn(BaseModel):
    exclude: list[str]


class SettingsIn(BaseModel):
    mode: Mode | None = None
    model: str | None = None
    model_picker: bool | None = None
    effect_sample_n: Annotated[int, Field(ge=1, le=10000)] | None = None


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
    first_interface: Interface
    swap: bool = False  # swap request sets between the interfaces
    swap_ident: bool = False  # swap identification sets between before and after

    @field_validator("participant")
    @classmethod
    def safe_code(cls, value: str) -> str:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", value):  # also keeps the code inside the data folder
            raise ValueError("Use letters, digits, - or _ for the participant code (up to 32)")
        return value


class PhaseIn(BaseModel):
    phase: Literal["practice", "tasks"]
    version: Literal[0, 1]  # position in the session: 0 = Assistant A, 1 = Assistant B
    fresh: bool = True  # False when resuming: keep the interface's memories, rules and conversation


class RequestIn(BaseModel):
    ask: Text
    note: Text


class PairIn(BaseModel):
    type: PairType
    first: RequestIn
    second: RequestIn


class PairsIn(BaseModel):
    pairs: Annotated[list[PairIn], Field(min_length=6, max_length=6)]

    @field_validator("pairs")
    @classmethod
    def two_of_each(cls, pairs: list[PairIn]) -> list[PairIn]:
        counts = {t: sum(p.type == t for p in pairs) for t in PairType.__args__}
        if any(n != 2 for n in counts.values()):
            raise ValueError("Write exactly 2 pairs of each type")
        return pairs


class FactsIn(BaseModel):
    facts: Annotated[list[Text], Field(min_length=10, max_length=15)]


class RestoreIn(BaseModel):
    """A removed memory, sent back by Undo."""

    id: Text
    text: Text
    saved: str
    rules: list[dict[str, Any]] = []


class JudgmentIn(BaseModel):
    request_id: Text
    memory_id: Text
    judgment: Literal["yes", "no"]
    response_time_ms: Annotated[int, Field(ge=0)]
    order_index: Annotated[int, Field(ge=0)]


class IdentificationIn(BaseModel):
    item_id: Text
    phase: Literal["pre", "post"]
    selected_ids: list[str]
    response_time_ms: Annotated[int, Field(ge=0)]


Slider = Annotated[int, Field(ge=0, le=100)]
Agree = Annotated[int, Field(ge=1, le=7)]


class QuestionnaireIn(BaseModel):
    version: Literal[0, 1]
    tlx: Annotated[list[Slider], Field(min_length=6, max_length=6)]  # mental, physical, temporal, performance, ...
    control: Agree
    trust: Agree


class SharedAnswerIn(BaseModel):
    request_type: Literal["self", "others", "paid_or_work", "broad"]
    answer: Literal["yes", "no", "it_depends"]
    order_index: Annotated[int, Field(ge=0)]


class SharedFactIn(BaseModel):
    """One step-8 section: a fact and its four requests."""

    fact_id: Text
    order_index: Annotated[int, Field(ge=0)]
    answers: Annotated[list[SharedAnswerIn], Field(min_length=4, max_length=4)]
    cannot_imagine: bool = False
    reason_text: str = ""
    rule_text: str = ""


class SharedFinalIn(BaseModel):
    choice: Literal["Use it anyway", "Leave it out", "Ask me first", "Show me that it used it", "Other"]
    other_text: str = ""
