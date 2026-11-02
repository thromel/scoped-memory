"""Answering requests, and what each memory changed."""

from __future__ import annotations

import time
from collections.abc import Iterator

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse

from ..memory import left_out_by_rules, relevant, system_prompt, with_length_nudge
from ..schemas import RegenerateIn, TextIn
from ..services import ServicesDep
from ..turns import compare_one, shown_effects

router = APIRouter(prefix="/api", tags=["chat"])


@router.post("/chat")
def chat(body: TextIn, s: ServicesDep) -> StreamingResponse:
    text = body.text
    settings = s.store.settings()
    model = settings["model"]
    all_memories = s.store.memories()
    # Rules exist only in "changed" mode; the other modes ignore saved rules, so baselines stay clean in any order.
    use_rules = settings["mode"] == "changed" and any(m.get("rules") for m in all_memories)
    left_out = left_out_by_rules(s.llm, s.prompts, all_memories, text, model) if use_rules else set()
    candidates = [m for m in all_memories if m["id"] not in left_out]
    memories = relevant(s.llm, s.prompts, candidates, text, model)
    user = with_length_nudge(s.prompts, text)

    # Answers without each memory start now, in parallel with the main answer, so effects are ready soon after it.
    # This runs in every mode, even "hidden", so answers arrive at the same speed in all versions (fairness).
    without = {
        m["id"]: s.pool.submit(
            s.llm.complete, system_prompt(s.prompts, [x for x in memories if x is not m]), user, model
        )
        for m in memories
    }
    turn = s.turns.start(text=text, memories=memories, left_out=sorted(left_out), model=model, without=without)
    s.log(
        "request_sent",
        request_no=turn.number,
        prompts_version=s.prompts.version(),
        request_text=text,
        kept_memories=[m["id"] for m in memories],
        left_out_by_rules=turn.left_out,
        not_retrieved=[m["id"] for m in candidates if m not in memories],
    )

    def generate() -> Iterator[str]:
        start, first, parts = time.monotonic(), None, []
        try:
            for delta in s.llm.stream(system_prompt(s.prompts, memories), user, model):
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


@router.get("/effects/{number}")
def effects(number: int, s: ServicesDep) -> dict:
    turn = s.turns.get(number)
    if turn is None or turn.answer is None:
        raise HTTPException(404, "No finished answer for this request")
    if turn.effects is None:
        start = time.monotonic()
        judged = [f.result() for f in turn.judged]
        turn.effects = shown_effects(judged)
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
    return {
        "answer": s.llm.complete(system_prompt(s.prompts, kept), with_length_nudge(s.prompts, turn.text), turn.model)
    }
