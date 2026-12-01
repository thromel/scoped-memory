"""Study sessions: any number of participants at once, each with their own folder and join link, plus export and the
template pre-test. Starting participants, export and the pre-test are researcher pages."""

from __future__ import annotations

import copy
import functools
import json
import random
import threading
from datetime import datetime, timezone
from importlib import resources
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response

from .. import export, pretest
from ..config import INTERFACES, MODELS
from ..memory import as_memories
from ..schemas import AnswersIn, PhaseIn, PostInterfaceIn, PreferenceIn, StudyStartIn
from ..services import PARTICIPANT_COOKIE, RootDep, Services, ServicesDep, require_researcher
from ..study import CELLS, SETS_PER_INTERFACE, UI_VERSION, assign_sets, interface_of, interface_tasks, original_memories

router = APIRouter(prefix="/api", tags=["study"])

# Fields only the server writes; a progress update cannot overwrite them.
DERIVED = {"cell", "first_interface", "order", "swap", "created", "answers", "answered_as", "original_memories",
           "assignment", "label_check", "post_interface", "preference", "token",
           "block", "ui_version", "sets_per_interface"}  # fmt: skip


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _practice_memories() -> list[str]:
    """The example person's memories for the practice request, never the participant's own."""
    return json.loads(resources.files("scoped_memory").joinpath("practice_memories.json").read_text())["memories"]


def study_file(s: Services, name: str) -> dict[str, Any]:
    """A researcher-edited file in study/: questionnaire.json or task_sets.json."""
    path = s.config.study_dir / name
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
    if (study.get("assignment") or {}).get("ok"):
        view["interface_tasks"] = [interface_tasks(study, v) for v in (0, 1)]
    return view


@router.get("/study")
def get_study(s: ServicesDep) -> dict:
    return _study_view(s)


def _join(request: Request, root: Services, code: str) -> dict[str, str]:
    return {"join_url": str(request.base_url) + "join/" + request.app.state.sessions.token(code)}


def _analysed(study: dict) -> bool:
    """A study session, not a pilot: this version and set count, and a randomly drawn cell (a block)."""
    current = study.get("ui_version") == UI_VERSION and study.get("sets_per_interface") == SETS_PER_INTERFACE
    return current and study.get("block") is not None


def _allocate(root: Services, code: str) -> tuple[int, int]:
    """The next cell and its block: each block of four participants gets the four cells in a random order, drawn when
    the block's first participant starts. The researcher sees only the cell handed out (review with Astra, Nov 29)."""
    path = root.store.data_dir / "allocation.json"
    with root.store.lock:
        alloc = root.store.read_json(path, {"blocks": [], "given": []})
        if len(alloc["given"]) == 4 * len(alloc["blocks"]):
            alloc["blocks"].append(random.SystemRandom().sample(sorted(CELLS), len(CELLS)))
        i = len(alloc["given"])
        alloc["given"].append(code)
        root.store.write_json(path, alloc)
    return i // 4 + 1, alloc["blocks"][i // 4][i % 4]


def study_lock(route):
    """Read, change, write of study.json in one step: saves from two tabs or devices at once lost one (fuzz, Dec 1)."""

    @functools.wraps(route)  # FastAPI reads the route's own signature through this
    def run(*args, **kwargs):
        with kwargs["s"].store.lock:
            return route(*args, **kwargs)

    return run


@router.post("/study/start")
def start_study(body: StudyStartIn, request: Request, root: RootDep) -> dict:
    """Start a participant's session, or resume it if their folder already exists. Returns their join link: opening
    it in a browser shows this participant's session there."""
    s = request.app.state.sessions.get(body.participant)
    with root.store.lock:  # two starts of one code at once: the second resumes, so only one allocation slot is used
        return _start(s, body, request, root)


def _start(s: Services, body: StudyStartIn, request: Request, root: Services) -> dict:
    if s.store.study() is not None:  # no reset: the participant may be mid-task on their own device
        s.log("study_resumed")
        return {**_study_view(s), **_join(request, root, body.participant)}
    s.turns.reset()
    s.store.update_settings(memory_set="own")
    block, cell = (None, body.cell) if body.cell else _allocate(root, body.participant)
    first, swap = CELLS[cell]
    s.store.save_study(
        {
            "cell": cell,
            "block": block,  # None when the researcher chose the cell (pilots); the analysis pairs within a block
            "first_interface": first,
            "order": [first, next(i for i in INTERFACES if i != first)],
            "swap": swap,
            "step": 0,
            "phase": "tutorial",
            "task_i": 0,
            "created": _now(),
            "ui_version": UI_VERSION,
            "sets_per_interface": SETS_PER_INTERFACE,
        }
    )
    s.log("study_started", cell=cell, block=block, first_interface=first, swap=swap)
    return {**_study_view(s), **_join(request, root, body.participant)}


@router.get("/study/participants")
def participants(request: Request, root: RootDep) -> list[dict]:
    """Every participant's progress and join link, for running several sessions at once."""
    rows = []
    for code in root.store.participant_codes():
        study = request.app.state.sessions.get(code).store.study() or {}
        rows.append({"participant": code, "cell": study.get("cell"), "step": study.get("step", 0),
                     "phase": study.get("phase"), "task_i": study.get("task_i", 0),
                     "completed": bool(study.get("completed")), **_join(request, root, code)})  # fmt: skip
    return rows


@router.post("/study/end")
def end_study(s: ServicesDep, response: Response) -> dict:
    """This browser leaves the participant's session; their data stay."""
    if s.store.code:  # no reset: the participant's own device may still be mid-task (review, Nov 29)
        s.log("study_left")
    response.delete_cookie(PARTICIPANT_COOKIE)
    return {"ok": True}


@router.patch("/study")
@study_lock
def patch_study(changes: dict[str, Any], s: ServicesDep) -> dict:
    """Save the participant's progress (step, phase, task_i, consent, completed)."""
    for key in ("step", "task_i"):  # used as list positions: anything else broke previews (fuzz, Dec 1)
        if key in changes and (type(changes[key]) is not int or changes[key] < 0):
            raise HTTPException(422, f"{key} must be a whole number of 0 or more")
    if "phase" in changes and changes["phase"] not in ("tutorial", "practice", "tasks", "waiting"):
        raise HTTPException(422, "Unknown phase")
    study = _study(s)
    s.store.save_study({**study, **{k: v for k, v in changes.items() if k not in DERIVED}})
    return _study_view(s)


@router.get("/study/questionnaire")
def get_questionnaire(s: ServicesDep) -> dict:
    """The questions and options, without the memory each option creates."""
    q = study_file(s, "questionnaire.json")
    questions = [{**x, "options": [{k: o[k] for k in ("option_id", "text")} for o in x["options"]]}
                 for x in q["questions"]]  # fmt: skip
    return {"intro": q.get("intro", ""), "questions": questions, "answered_as": q.get("answered_as")}


@router.put("/study/answers")
@study_lock
def save_answers(body: AnswersIn, s: ServicesDep) -> dict:
    """The questionnaire answers become the original memories; then 8 task sets are assigned. If fewer than 8 match,
    the participant waits for the researcher."""
    questionnaire = study_file(s, "questionnaire.json")
    valid = {q["question_id"]: {o["option_id"] for o in q["options"]} for q in questionnaire["questions"]}
    if set(body.answers) != set(valid) or any(body.answers[q] not in valid[q] for q in valid):
        raise HTTPException(422, "Answer every question with one of its options")
    study = _study(s)
    if questionnaire.get("answered_as") and body.answered_as is None:
        raise HTTPException(422, "Say whether you answered as yourself or as an invented person")
    study.update(
        answers=body.answers,
        answered_as=body.answered_as,
        original_memories=original_memories(body.answers, questionnaire),
    )
    study["assignment"] = assign_sets(study, study_file(s, "task_sets.json"))
    if not study["assignment"]["ok"]:
        study["phase"] = "waiting"
    s.store.save_study(study)
    s.log("answers_saved", answers=body.answers, answered_as=body.answered_as, assignment=study["assignment"]["halves"],
          matched=study["assignment"]["matched"])  # fmt: skip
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
        s.store.save_memories(as_memories(_practice_memories()), fresh=True)
        s.turns.reset()
    else:
        s.store.update_settings(memory_set=iface, mode=mode)
        # Not yet copied. An empty list after removing every memory is the participant's own (review, Nov 28).
        if body.fresh or not (s.store.memories() or s.store.removed()):
            s.store.save_memories(copy.deepcopy(study.get("original_memories", [])), fresh=True)
            s.turns.reset()
    s.log("phase_started", phase=body.phase, version=body.version + 1, fresh=body.fresh)
    return {**s.store.settings(), "models": MODELS}


# ---------- Checks and end-of-interface answers ----------
@router.post("/study/post-interface")
@study_lock
def add_post_interface(body: PostInterfaceIn, s: ServicesDep) -> dict:
    """Memory decisions, comfort, willingness and NASA-TLX for one interface."""
    study = _study(s)
    iface = interface_of(study, body.version)
    answer = body.model_dump(exclude={"version", "labels"})
    study.setdefault("post_interface", {})[iface] = answer
    # The label check runs once, after the second interface, for both interfaces' tasks (shown after the first, it
    # revealed the design before period 2): each answer is filed under its own task's interface.
    task_iface = {t["task_id"]: interface_of(study, v) for v in (0, 1) for t in interface_tasks(study, v)}
    for task_id, label in body.labels.items():
        study.setdefault("label_check", {}).setdefault(task_iface.get(task_id, iface), {})[task_id] = label
    s.store.save_study(study)
    s.log("post_interface_answered", post_interface=iface, labels=body.labels, **answer)
    return {"ok": True}


@router.post("/study/preference")
@study_lock
def add_preference(body: PreferenceIn, s: ServicesDep) -> dict:
    study = _study(s)
    study["preference"] = body.model_dump()
    s.store.save_study(study)
    s.log("preference_answered", **study["preference"])
    return {"ok": True}


@router.get("/study/consent")
def consent(s: ServicesDep) -> dict:
    path = s.config.study_dir / "consent.md"
    return {"text": path.read_text() if path.exists() else ""}


@router.get("/study/assignment")
def assignment(s: RootDep) -> dict:
    """Completed participants per counterbalancing cell, for sessions the analysis keeps (not pilots). Cells are drawn
    at random in blocks of four when a participant starts (_allocate)."""
    counts = dict.fromkeys(CELLS, 0)
    for code in s.store.participant_codes():
        study = s.store.read_json(s.store.data_dir / "participants" / code / "study.json") or {}
        if _analysed(study) and study.get("cell") in counts and study.get("completed") and "answers" in study:
            counts[study["cell"]] += 1
    return {"counts": counts, "cells": {n: {"first_interface": f, "swap": w} for n, (f, w) in CELLS.items()}}


# ---------- Template pre-test ----------
_pretest: dict[str, Any] = {"running": False, "done": 0, "total": 0, "error": "", "noise_rate": ""}


@router.post("/pretest")
def start_pretest(s: RootDep) -> dict:
    """Run every task template against its target memory and filler memories, in the background."""
    if _pretest["running"]:
        return _pretest
    task_sets = study_file(s, "task_sets.json")

    def progress(done: int, total: int) -> None:
        _pretest.update(done=done, total=total)

    def run() -> None:
        try:
            rows = pretest.run(s, task_sets, study_file(s, "questionnaire.json"), progress=progress)
            pretest.write_all(s.store.data_dir, rows, pretest.run.pairs)
            _pretest["noise_rate"] = pretest.noise_rate(rows)
        except Exception as e:  # shown in the panel
            _pretest["error"] = str(e)[:300]
        finally:
            _pretest["running"] = False

    _pretest.update(running=True, done=0, total=0, error="")
    threading.Thread(target=run, daemon=True).start()
    return _pretest


@router.get("/pretest")
def pretest_status(s: RootDep) -> dict:
    return {**_pretest, "results": (s.store.data_dir / "pretest_results.csv").exists()}


PRETEST_FILES = {"results.csv": "pretest_results.csv", "applied_label_sheet.csv": "applied_label_sheet.csv",
                 "applied_label_key.csv": "applied_label_key.csv"}  # fmt: skip


@router.get("/pretest/{name}")
def pretest_file(name: str, s: RootDep) -> Response:
    """The pre-test results, and the label sheet and key for checking the outcome judge (section 16.2)."""
    if name not in PRETEST_FILES:
        raise HTTPException(404, "No such file")
    path = s.store.data_dir / PRETEST_FILES[name]
    if not path.exists():
        raise HTTPException(404, "No pre-test results yet")
    return Response(path.read_text(), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{PRETEST_FILES[name]}"'})  # fmt: skip


# ---------- Export ----------
def _export(s: Services, codes: list[str], name: str, n: int | None = None) -> Response:
    all_tables, logs, skipped = [], [], []
    for code in codes:
        folder = s.store.data_dir / "participants" / code
        study = s.store.read_json(folder / "study.json", {})
        if "answers" not in study:  # not started, or saved by an earlier study design
            skipped.append(code)
            continue
        log = s.store.read_log(folder)
        all_tables.append(export.tables(code, study, log))
        if _analysed(study):
            logs.append((code, log))  # pilot sessions stay out of the raters' sample, as out of the analysis
    sample = export.effect_sample(logs, n or s.store.settings()["effect_sample_n"])
    return Response(
        export.zip_tables(all_tables, sample, skipped),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{name}.zip"'},
    )


@router.get("/export", dependencies=[Depends(require_researcher)])
def export_participant(s: ServicesDep, n: int | None = None) -> Response:
    """The current participant's study data as one zip of CSV tables."""
    code = s.store.settings()["participant"]
    if not code:
        raise HTTPException(409, "No study session")
    return _export(s, [code], f"study-data-{code}", n)


@router.get("/export/all")
def export_all(s: RootDep, n: int | None = None) -> Response:
    # n: the sample size typed in the panel, which saves it to the participant's settings when opened in their tab
    return _export(s, s.store.participant_codes(), "study-data-all", n)
