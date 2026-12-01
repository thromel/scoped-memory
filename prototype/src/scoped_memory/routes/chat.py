"""Answering requests (study tasks included), and what each memory changed."""

from __future__ import annotations

import threading
import time
from collections.abc import Iterator
from datetime import datetime, timezone
from functools import partial

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from .. import yoke
from ..config import ANSWER_TEMPERATURE
from ..memory import MAX_EXTRA, left_out_by_rules, relevant, system_prompt, used, with_length_nudge
from ..schemas import ChatIn, RegenerateIn
from ..services import ServicesDep
from ..store import Memory
from ..study import all_tasks
from ..turns import Turn, compare_one, shown_effects, unchanged_effects

router = APIRouter(prefix="/api", tags=["chat"])

# The prompts an answer and its effect lines depend on, logged by version with each request.
ANSWER_PROMPTS = (
    "system", "memory_header", "memory_guide", "length_nudge", "relevant", "match", "used", "compare", "verify",
    "follows",
)  # fmt: skip


def _retrieve(s, memories: list[Memory], text: str, model: str) -> list[Memory]:
    """Retrieval that gives the same prompt the same memories: helper calls run at temperature 0, and the result is
    cached for the same text and memories (the cache belongs to the interface: it is cleared with the turns)."""
    key = (text, tuple((m["id"], m["text"]) for m in memories))
    if key not in s.turns.retrievals:
        s.turns.retrievals[key] = [m["id"] for m in relevant(s.llm, s.prompts, memories, text, model)]
    return [m for m in memories if m["id"] in s.turns.retrievals[key]]


@router.post("/chat")
def chat(body: ChatIn, s: ServicesDep) -> StreamingResponse:
    received = datetime.now(timezone.utc).isoformat()  # before rule matching, which is part of Scoped Memory's wait
    text = body.text
    settings = s.store.settings()
    model = settings["model"]
    current = s.store.memories()
    earlier = s.turns.of_task(body.task_id) if body.task_id else []
    study = s.store.study() or {}
    task = all_tasks(study).get(body.task_id or "") if study.get("assignment") else None
    prefilled = task["prompt"] if task else None
    if prefilled is not None and not any(t.answer is not None for t in earlier) and text != prefilled:
        # Task prompts are sent exactly as written; extra context can only follow the first answer.
        raise HTTPException(422, "A study task is sent exactly as written")
    # After a page reload the chat is empty and the prompt is shown again; sending it again is not a correction.
    repeat = prefilled is not None and text == prefilled and any(t.answer is not None for t in earlier)
    # A correction is read with the prompt it corrects; a resent prompt adds nothing, so retrieval stays the same.
    context = "\n".join(dict.fromkeys([*(t.text for t in earlier), text]))

    # Rules exist only in "changed" mode; the other modes ignore saved rules, so baselines stay clean in any order.
    use_rules = settings["mode"] == "changed" and any(m.get("rules") for m in current)
    checking = time.monotonic()
    left_out = left_out_by_rules(s.llm, s.prompts, current, context, model) if use_rules else {}
    rule_check_ms = round((time.monotonic() - checking) * 1000)
    # Equal waits in both interfaces (yoke.py): Scoped Memory records how long its rule check took at this task
    # position, and Memory List waits as long as one of those before answering.
    position, yoked_delay_ms = yoke.task_position(study, body.task_id), 0
    if position is not None and settings["mode"] == "changed":
        yoke.record(s.store, position, rule_check_ms)
    elif position is not None and settings["mode"] == "used":
        yoked_delay_ms = yoke.draw(s.store, position)
        time.sleep(yoked_delay_ms / 1000)
    # A reply refines the same request, so a rule that matched earlier in this task still holds (the matcher can drop
    # a match when the text grows longer), as long as the rule still exists.
    rule_ids = {r["id"] for m in current for r in m.get("rules", [])}
    carried = {mid: rid for t in earlier for mid, rid in t.rule_hits.items() if rid in rule_ids and mid not in left_out}
    left_out |= carried if use_rules else {}
    if use_rules:  # the matcher reads only the rules and the request text, at temperature 0
        s.log("rule_match", request_no=s.turns.current + 1, task_id=body.task_id, input_request=context,
              input_rules=[{"memory_id": m["id"], "rule_id": r["id"], "text": r["text"]}
                           for m in current for r in m.get("rules", [])],
              output_excluded=left_out, carried_from_earlier=carried)  # fmt: skip
    # Every memory not kept out by a rule goes into the prompt, as saved memories do in memory products. Effects are
    # checked for the memories the relevance step picks, plus the task's target memory, and once the answer is written,
    # for any other memory the answer used (check_used).
    memories = [m for m in current if m["id"] not in left_out]
    likely = {m["id"] for m in _retrieve(s, memories, context, model)}
    if task:
        likely.add(task["target_memory_id"])
    checked = [m for m in memories if m["id"] in likely]
    # The relevance step over the original memories (with the person's edits, ignoring rules and removals): which
    # removed memories it would have picked ("I no longer have").
    present = {m["id"]: m for m in current}
    originals = [present.get(m["id"], m) for m in study.get("original_memories", [])] if task else []
    from_original = _retrieve(s, originals, context, model) if originals else []
    # A memory removed during this task is named even when the relevance step would not pick it: the person removed it
    # because of this answer, and the note is how they see that it took effect (pass 5, Nov 23: the note named earlier
    # removals and not the one just made).
    gone_here = {m["id"] for t in earlier for m in t.memories} - present.keys()
    no_longer = [m for m in originals if m["id"] in gone_here]
    no_longer += [m for m in from_original if m["id"] not in present and m["id"] not in gone_here]
    user = with_length_nudge(s.prompts, text)
    history = s.turns.history(body.task_id)  # each study task starts a new conversation
    if body.redo and s.turns.redo_replaces(body.task_id):  # the last message again, as if not yet answered
        history = history[:-2]
    system = system_prompt(s.prompts, memories)

    # Answers without each memory start as soon as the visible answer's first word arrives (they run behind calls a
    # participant is waiting on, see llm.py), so effects show a few seconds after the answer. This runs in every mode,
    # even "hidden", so answers arrive at the same speed in all versions (fairness).
    without: dict = {}
    turn = s.turns.start(
        text=text,
        context=context,
        memories=memories,
        checked=checked,
        left_out=sorted(left_out),
        rule_hits=dict(left_out),
        model=model,
        history=history,
        without=without,
        task_id=body.task_id,
        prompt_versions=s.prompts.versions(*ANSWER_PROMPTS),
        no_longer=no_longer,
        tags={k: settings[k] for k in ("participant", "mode", "memory_set")},
        redo=body.redo,
    )
    s.log(
        "request_sent",
        request_no=turn.number,
        prompts_version=s.prompts.version(),
        prompt_versions=turn.prompt_versions,
        request_text=text,
        turn_index=turn.turn_index,
        repeat_of_request=repeat,
        redo=body.redo,
        message_id=f"{body.task_id}-{turn.turn_index}" if body.task_id else None,
        excluded_by_rule=left_out,
        excluded_by_deletion=[m["id"] for m in study.get("original_memories", []) if m["id"] not in present],
        likely_from_original=[m["id"] for m in from_original],
        given_to_model=[{"id": m["id"], "text": m["text"]} for m in memories],
        checked_for_effect=[m["id"] for m in checked],
        system_prompt=system,
        history_messages=len(history),
        received_at=received,
        rule_check_ms=rule_check_ms if settings["mode"] == "changed" else None,
        yoked_delay_ms=yoked_delay_ms if settings["mode"] == "used" else None,
        temperature=ANSWER_TEMPERATURE,
    )

    def generate() -> Iterator[str]:
        start, first, parts = time.monotonic(), None, []
        try:
            for delta in s.llm.stream(system, user, model, temperature=ANSWER_TEMPERATURE, history=history):
                if first is None:  # the visible answer has started: now write the answers without each memory
                    _write(s, turn, checked)
                first = first or time.monotonic()
                parts.append(delta)
                yield delta
        except Exception as e:  # the client sees a cut stream and shows its retry state
            s.log(
                "error_shown",
                request_no=turn.number,
                type="model_call_failed",
                detail=str(e)[:300],
                partial_text="".join(parts),
            )
            raise
        if not "".join(parts).strip():  # nothing came back: a failed call, not an answer (the browser retries)
            s.log("error_shown", request_no=turn.number, type="model_call_failed", detail="empty answer")
            raise RuntimeError("The model returned an empty answer")
        turn.answer = "".join(parts)
        # Compare each memory as soon as its "without" answer is ready, before the client asks.
        turn.judged = _check(s, turn, checked)
        turn.extra = s.pool.submit(check_used, s, turn)
        if turn.task_id:  # the measured effect is logged in both interfaces, whatever the screen shows
            s.pool.submit(record_effects, s, turn)
        s.log(
            "answer_shown",
            request_no=turn.number,
            answer_text=turn.answer,
            model="mock" if s.config.mock else model,
            time_to_first_word=round((first or time.monotonic()) - start, 2),
            total_time=round(time.monotonic() - start, 2),
        )

    return StreamingResponse(
        generate(), media_type="text/plain; charset=utf-8", headers={"X-Request-No": str(turn.number)}
    )


@router.post("/chat/new")
def new_chat(s: ServicesDep) -> dict:
    """Start a new conversation: later answers no longer see the earlier messages."""
    s.turns.new_conversation()
    s.log("new_chat")
    return {"ok": True}


def _write(s, turn: Turn, memories: list[Memory]) -> None:
    """Start writing the answer without each memory."""

    def writer(given: list[Memory]) -> partial:
        user = with_length_nudge(s.prompts, turn.text)
        return partial(
            s.llm.complete,
            system_prompt(s.prompts, given),
            user,
            turn.model,
            temperature=ANSWER_TEMPERATURE,
            history=turn.history,
        )

    for m in memories:
        if m["id"] not in turn.without:
            write = writer([x for x in turn.memories if x is not m])
            turn.without[m["id"]] = s.pool.submit(write)
            turn.again[m["id"]] = write  # written only if the comparison finds a change (see compare_one)


def _check(s, turn: Turn, memories: list[Memory]) -> list:
    """Compare the finished answer with the answer without each memory (written now if not started yet)."""
    _write(s, turn, memories)
    return [s.pool.submit(_compare, s, turn, m) for m in memories]


def _compare(s, turn: Turn, memory: Memory) -> dict:
    """compare_one, but a failed model call marks this memory as failed instead of breaking every other check."""
    try:
        return compare_one(s.llm, s.prompts, turn, memory)
    except Exception as e:
        s.log("error_shown", request_no=turn.number, type="effect_check_failed", memory_id=memory["id"],
              detail=str(e)[:300])  # fmt: skip
        return {"memory_id": memory["id"], "memory_text": memory["text"], "severity": "no_meaningful_change",
                "line": "", "line_ok": False, "quote": "", "parsed": False, "raw": None, "verify": None,
                "without": None, "failed": True}  # fmt: skip


def check_used(s, turn: Turn) -> list:
    """Which memories the finished answer used; start checking the ones the relevance step did not pick."""
    try:
        turn.used = used(s.llm, s.prompts, turn.memories, turn.context, turn.answer, turn.model)
    except Exception as e:
        s.log("error_shown", request_no=turn.number, type="used_check_failed", detail=str(e)[:300])
        turn.used = None
        return []
    picked = {m["id"] for m in turn.checked}
    by_id = {m["id"]: m for m in turn.memories}
    # ponytail: at most MAX_EXTRA, so effect details stay about as fast; a third missed memory goes unchecked.
    extra = [by_id[i] for i in turn.used or () if i not in picked][:MAX_EXTRA]
    turn.checked = [*turn.checked, *extra]
    return _check(s, turn, extra)


_effects_lock = threading.Lock()


def _unchecked(turn: Turn) -> list[dict]:
    """Memories the answer used that were not checked (beyond MAX_EXTRA): named under the answer like the others, with
    no comparison. Their "Not for this answer" writes the answer without them when chosen."""
    checked = {m["id"] for m in turn.checked}
    return [{"memory_id": m["id"], "memory_text": m["text"], "severity": "no_meaningful_change", "line": "",
             "quote": "", "unchecked": True}
            for m in turn.memories if m["id"] in (turn.used or ()) and m["id"] not in checked]  # fmt: skip


def record_effects(s, turn: Turn) -> None:
    """Wait for the comparisons of a finished answer and log them once (Study 2 spec 8, and section 16.1: the
    comparison runs and is logged in Memory List too, which only shows names)."""
    extra = turn.extra.result() if turn.extra else []
    judged = [f.result() for f in [*turn.judged, *extra]]
    with _effects_lock:
        if turn.effects is not None:
            return
        turn.effects = shown_effects(judged)
        # "Used, no clear change" lists only memories the answer used (all of them if that check failed).
        turn.unchanged = [e for e in unchanged_effects(judged) if turn.used is None or e["memory_id"] in turn.used]
    for e in judged:
        s.log(
            "effect_computed",
            request_no=turn.number,
            memory_id=e["memory_id"],
            memory_text=e["memory_text"],
            answer_without=e["without"],
            comparison=e["raw"],
            verify=e["verify"],
            effect_text_or_none=e["line"] if e["line_ok"] else "no_meaningful_change",
            severity=e["severity"],
            failed=e.get("failed", False),  # the check broke: export treats its effect as missing
            temperature=ANSWER_TEMPERATURE,
            prompt_versions=turn.prompt_versions,
        )
    s.log(
        "effects_shown",
        request_no=turn.number,
        memory_ids=[e["memory_id"] for e in turn.effects],
        effect_lines=[e["line"] for e in turn.effects],
        severity=[e["severity"] for e in turn.effects],
        line_check=[e["line_ok"] for e in turn.effects],
        judge_parsed=[e["parsed"] for e in judged],
        unchanged_memory_ids=[e["memory_id"] for e in turn.unchanged],
        used_unchecked_ids=[e["memory_id"] for e in _unchecked(turn)],
        used_in_answer=sorted(turn.used) if turn.used is not None else None,
        checked_after_answer=[f.result()["memory_id"] for f in extra],
        shown_early_then_withdrawn=[e["memory_id"] for e in judged
                                    if e["memory_id"] in turn.early and e["severity"] == "no_meaningful_change"],
    )  # fmt: skip


@router.get("/effects/{number}")
def effects(number: int, s: ServicesDep, partial: bool = False) -> dict:
    """What each memory changed. With partial, what is known so far, without waiting: "checking" lists the memories
    still being checked, and a change whose last check is running is already among the effects ("early")."""
    turn = s.turns.get(number)
    if turn is None or turn.answer is None:
        raise HTTPException(404, "No finished answer for this request")
    notes = {"left_out": turn.left_out, "no_longer": [{"id": m["id"], "text": m["text"]} for m in turn.no_longer]}
    extra_done = turn.extra is not None and turn.extra.done()
    futures = [*turn.judged, *(turn.extra.result() if extra_done else [])]
    if partial and not (extra_done and all(f.done() for f in futures)):
        finished = [f.result() for f in futures if f.done()]
        seen = {e["memory_id"] for e in finished}
        early = [{**e, "early": True} for mid, e in list(turn.early.items()) if mid not in seen]
        used_now = turn.used if extra_done else None  # which unchanged memories to list is known after check_used
        return {
            "done": False,
            "effects": shown_effects([*finished, *early]),
            "unchanged": [e for e in unchanged_effects(finished) if used_now and e["memory_id"] in used_now]
            + (_unchecked(turn) if extra_done else []),
            "checking": [{"id": m["id"], "text": m["text"]} for m in turn.checked
                         if m["id"] not in seen and m["id"] not in turn.early],
            **notes,
        }  # fmt: skip
    record_effects(s, turn)
    return {
        "done": True,
        "effects": turn.effects,
        "unchanged": [*turn.unchanged, *_unchecked(turn)],
        "checking": [],
        **notes,
    }


@router.post("/regenerate/{number}")
def regenerate(number: int, body: RegenerateIn, s: ServicesDep) -> dict:
    """The answer without the memories switched off for it: written now for two or more, already written for one.
    A reply continues from this answer, since it is the one on screen."""
    turn = s.turns.get(number)
    if turn is None:
        raise HTTPException(404, "No such request")
    # One memory: its answer without it is already written, unless it was never checked (named only, see _unchecked).
    # Requests can finish out of order (a slow rewrite after a quick one); the latest request decides what is shown.
    asked = turn.shown_for = tuple(body.exclude)
    one = turn.without.get(body.exclude[0]) if len(body.exclude) == 1 else None
    # A failed or empty one is written again below: "" would show the answer with the memory under the banner.
    if not body.exclude or (one and not one.exception() and one.result().strip()):
        answer = one.result() if one else None
        if turn.shown_for == asked:
            turn.shown = answer
        return {"answer": answer or turn.answer}
    kept = [m for m in turn.memories if m["id"] not in body.exclude]
    answer = s.llm.complete(
        system_prompt(s.prompts, kept),
        with_length_nudge(s.prompts, turn.text),
        turn.model,
        temperature=ANSWER_TEMPERATURE,
        history=turn.history,
    )
    s.log("answer_regenerated", request_no=number, given_to_model=[{"id": m["id"], "text": m["text"]} for m in kept])
    if not answer.strip():  # the browser says the rewrite failed and keeps the memories in use (effects.js setUse)
        raise HTTPException(502, "The rewritten answer was empty")
    if turn.shown_for == asked:
        turn.shown = answer
    return {"answer": answer}
