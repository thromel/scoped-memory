"""Answering requests, and what each memory changed."""

from __future__ import annotations

import time
from collections.abc import Iterator

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from ..config import ANSWER_TEMPERATURE
from ..memory import left_out_by_rules, relevant, same_memories, system_prompt, with_length_nudge
from ..schemas import ChatIn, RegenerateIn
from ..services import ServicesDep
from ..store import Memory
from ..study import snapshot
from ..turns import compare_one, shown_effects

router = APIRouter(prefix="/api", tags=["chat"])

# The prompts an answer and its effect lines depend on, logged by version with each request.
ANSWER_PROMPTS = ("system", "memory_header", "memory_guide", "length_nudge", "relevant", "match", "compare")


def _candidates(study: dict, request_id: str | None) -> list[Memory] | None:
    """The study request's candidate memories, computed from its text at the end of step 3 (retrieval over the memory
    snapshot, before any rule, edit or removal). None outside study requests."""
    ids = (study.get("candidates") or {}).get(request_id or "")
    if ids is None:
        return None
    return [m for m in snapshot(study) if m["id"] in ids]


@router.post("/chat")
def chat(body: ChatIn, s: ServicesDep) -> StreamingResponse:
    text = body.text
    settings = s.store.settings()
    model = settings["model"]
    current = s.store.memories()
    earlier = s.turns.of_request(body.request_id) if body.request_id else []
    study = s.store.study() or {}
    prefilled = next((r["text"] for r in study.get("requests", []) if r["request_id"] == body.request_id), None)
    if prefilled is not None and not any(t.answer is not None for t in earlier) and text != prefilled:
        # Scored requests are sent exactly as written; extra context can only follow the first answer.
        raise HTTPException(422, "A study request is sent exactly as written")
    # After a page reload the chat is empty and the request is shown again; sending it again is not a correction.
    repeat = prefilled is not None and text == prefilled and any(t.answer is not None for t in earlier)
    context = "\n".join([*(t.text for t in earlier), text])  # a correction is read with the request it corrects

    # Rules exist only in "changed" mode; the other modes ignore saved rules, so baselines stay clean in any order.
    use_rules = settings["mode"] == "changed" and any(m.get("rules") for m in current)
    left_out = left_out_by_rules(s.llm, s.prompts, current, context, model) if use_rules else {}
    candidates = _candidates(study, body.request_id)
    original = snapshot(study)
    if candidates is not None and same_memories(current, original):
        # Nothing edited, removed or added: the prompt gets the candidates minus what rules leave out, so the two
        # interfaces differ only in what the participant did, not in a second, random retrieval.
        memories = [m for m in current if m["id"] in {c["id"] for c in candidates} and m["id"] not in left_out]
    else:
        memories = relevant(s.llm, s.prompts, [m for m in current if m["id"] not in left_out], context, model)
    user = with_length_nudge(s.prompts, text)
    history = s.turns.history(body.request_id)  # each study request starts a new conversation
    system = system_prompt(s.prompts, memories)

    # Answers without each memory start now, in parallel with the main answer, so effects are ready soon after it.
    # This runs in every mode, even "hidden", so answers arrive at the same speed in all versions (fairness).
    without = {
        m["id"]: s.pool.submit(
            s.llm.complete,
            system_prompt(s.prompts, [x for x in memories if x is not m]),
            user,
            model,
            temperature=ANSWER_TEMPERATURE,
            history=history,
        )
        for m in memories
    }
    turn = s.turns.start(
        text=text,
        context=context,
        memories=memories,
        left_out=sorted(left_out),
        model=model,
        history=history,
        without=without,
        request_id=body.request_id,
        turn_index=len(earlier) + 1,
        prompt_versions=s.prompts.versions(*ANSWER_PROMPTS),
    )
    by_id = {m["id"]: m for m in current}
    candidate_ids = None if candidates is None else [c["id"] for c in candidates]
    s.log(
        "request_sent",
        request_no=turn.number,
        prompts_version=s.prompts.version(),
        prompt_versions=turn.prompt_versions,
        request_text=text,
        turn_index=turn.turn_index,
        repeat_of_request=repeat,
        message_id=f"{body.request_id}-{turn.turn_index}" if body.request_id else None,
        candidate_ids=candidate_ids,
        excluded_by_rule={i: r for i, r in left_out.items() if candidate_ids is None or i in candidate_ids},
        excluded_by_removal_or_edit=[
            c["id"] for c in candidates or [] if c["id"] not in by_id or by_id[c["id"]]["text"] != c["text"]
        ],
        given_to_model=[{"id": m["id"], "text": m["text"]} for m in memories],
        system_prompt=system,
        history_messages=len(history),
        temperature=ANSWER_TEMPERATURE,
        not_retrieved=[m["id"] for m in current if m not in memories and m["id"] not in left_out],
    )

    def generate() -> Iterator[str]:
        start, first, parts = time.monotonic(), None, []
        try:
            for delta in s.llm.stream(system, user, model, temperature=ANSWER_TEMPERATURE, history=history):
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
        turn.answer = "".join(parts)
        # Compare each memory as soon as its "without" answer is ready, before the client asks.
        turn.judged = [s.pool.submit(compare_one, s.llm, s.prompts, turn, m) for m in memories]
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


@router.get("/effects/{number}")
def effects(number: int, s: ServicesDep) -> dict:
    turn = s.turns.get(number)
    if turn is None or turn.answer is None:
        raise HTTPException(404, "No finished answer for this request")
    if turn.effects is None:
        start = time.monotonic()
        judged = [f.result() for f in turn.judged]
        turn.effects = shown_effects(judged)
        for e in judged:  # the fixed protocol, logged in full for validation (Study 2 spec, section 8)
            s.log(
                "effect_computed",
                request_no=number,
                memory_id=e["memory_id"],
                memory_text=e["memory_text"],
                answer_without=e["without"],
                comparison=e["raw"],
                effect_text_or_none=e["line"] if e["line_ok"] else "no_meaningful_change",
                severity=e["severity"],
                temperature=ANSWER_TEMPERATURE,
                prompt_versions=turn.prompt_versions,
            )
        s.log(
            "effects_shown",
            request_no=number,
            memory_ids=[e["memory_id"] for e in turn.effects],
            effect_lines=[e["line"] for e in turn.effects],
            severity=[e["severity"] for e in turn.effects],
            line_check=[e["line_ok"] for e in turn.effects],
            judge_parsed=[e["parsed"] for e in judged],
            wait_after_answer=round(time.monotonic() - start, 2),
        )
    return {"effects": turn.effects, "left_out": turn.left_out}


@router.post("/regenerate/{number}")
def regenerate(number: int, body: RegenerateIn, s: ServicesDep) -> dict:
    """Answer again without two or more memories (one memory off uses the precomputed answer)."""
    turn = s.turns.get(number)
    if turn is None:
        raise HTTPException(404, "No such request")
    kept = [m for m in turn.memories if m["id"] not in body.exclude]
    answer = s.llm.complete(
        system_prompt(s.prompts, kept),
        with_length_nudge(s.prompts, turn.text),
        turn.model,
        temperature=ANSWER_TEMPERATURE,
        history=turn.history,
    )
    s.log("answer_regenerated", request_no=number, given_to_model=[{"id": m["id"], "text": m["text"]} for m in kept])
    return {"answer": answer}
