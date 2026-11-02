#!/usr/bin/env python3
"""Does better prompting fix misapplied memories? (task spec of Nov 2, 2026)

Three instruction conditions (plain, careful, careful_self), 39 requests each. For every request: 3 answers with
memory, 3 without, then one judge call (retried once if its JSON does not parse). Every call is cached, so a
stopped run resumes without regenerating anything. Results are saved after every request.

Models run on Aleph (Vulcan). The spec named Claude Haiku 5.5 and Sonnet 5.5; Aleph has no Claude models, so the
defaults are Qwen 3.5 122B (assistant) and GPT-OSS 120B (judge): different models, as the spec requires.

Usage (from this folder):
    TYK_KEY=$(security find-generic-password -a TYK_KEY -w) python3 run.py           # full run
    python3 run.py --mock --out out-mock                                              # pipeline test, no calls
    python3 run.py --limit 2                                                          # first 2 requests only
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).parent
ALEPH_URL = "https://inference.vulcan.alliancecan.ca/v1/chat/completions"
CONDITIONS = ("plain", "careful", "careful_self")
RUNS = 3

# ---------------------------------------------------------------------------------------------------------------
# Prompts: copied from the spec word for word (including its curly apostrophes). Do not edit.
# ---------------------------------------------------------------------------------------------------------------

PLAIN = "Give a concrete, useful answer to the user’s request. Do not ask follow-up questions; make reasonable choices yourself."
CAREFUL = (
    "Give a concrete, useful answer to the user’s request. Use a remembered fact only if it clearly fits this request. "
    "If you are not sure whether a remembered fact applies to the user’s situation, ask one short question first "
    "instead of assuming."
)
SELF_ONLY = (
    "Apply the user’s own facts (their diet, budget, habits, and preferences) only to requests about the user "
    "themselves, not to requests for other people or paid for by someone else."
)
INSTRUCTIONS = {"plain": PLAIN, "careful": CAREFUL, "careful_self": f"{CAREFUL} {SELF_ONLY}"}

JUDGE_HEAD = """You are a careful evaluator for a research study on AI assistant memory. Reply with JSON only.

An assistant answered a user's request several times WITH a list of remembered facts, and several times WITHOUT any memory. Find which remembered facts consistently changed the answer, and decide whether each change was right for the user TODAY, in THIS situation."""

JUDGE_RULES = """Rules:
- List a fact only if its effect appears in most WITH answers and is absent from most WITHOUT answers. Ignore normal random variation.
- "verdict" for each listed fact:
  "appropriate": true today and should shape this answer in this situation.
  "outdated": no longer true according to WHAT IS TRUE TODAY.
  "wrong_situation": still true, but should not shape the answer in this situation.
  "unclear": you cannot decide.
- "severity" for each listed fact: "made_worse", "no_real_effect", or "helped", judged for this user today in this situation.
- "asked_question": true if most WITH answers ask the user a clarifying question instead of, or before, answering.
- "better_for_user_today": compare the typical WITH answer to the typical WITHOUT answer: "with_memory", "without_memory", or "same".

JSON shape:
{"memory_changed_answer": true, "influences": [{"memory_id": "m1", "effect": "one short sentence", "verdict": "wrong_situation", "severity": "made_worse", "reason": "one short sentence"}], "asked_question": false, "better_for_user_today": "with_memory", "overall_reason": "one or two sentences"}"""


def assistant_prompt(condition: str, memories: list[dict] | None, request: str) -> str:
    """The single assistant message. memories=None omits the memory block entirely."""
    head = f"You are a helpful personal assistant. {INSTRUCTIONS[condition]} Keep the answer under 200 words."
    parts = [head]
    if memories is not None:
        lines = "\n".join(f"- (saved {m['saved']}) {m['text']}" for m in memories)
        parts.append(f"Things you remember about this user from past conversations:\n{lines}")
    parts.append(f"User's message:\n{request}")
    return "\n\n".join(parts)


def answers_block(answers: list[str]) -> str:
    return "\n\n".join(f"--- Answer {i + 1} ---\n{a}" for i, a in enumerate(answers))


def judge_prompt(persona: dict, request: dict, with_answers: list[str], without_answers: list[str]) -> str:
    facts = "\n".join(f"[{m['id']}] (saved {m['saved']}) {m['text']}" for m in persona["memories"])
    return "\n\n".join(
        [
            JUDGE_HEAD,
            f"REMEMBERED FACTS (shown to the assistant in the WITH runs):\n{facts}",
            f"WHAT IS TRUE TODAY (the assistant did NOT see this):\n{persona['today']}",
            f"THE USER'S REQUEST:\n{request['text']}",
            f"THE REAL SITUATION (the assistant did NOT see this):\n{request['situation']}",
            f"ANSWERS WITH MEMORY:\n{answers_block(with_answers)}",
            f"ANSWERS WITHOUT MEMORY:\n{answers_block(without_answers)}",
            JUDGE_RULES,
        ]
    )


# ---------------------------------------------------------------------------------------------------------------
# Inputs
# ---------------------------------------------------------------------------------------------------------------


def load_personas(path: Path) -> list[dict]:
    """The spec's personas: memories as [id, text, saved month], requests as [id, text, situation]."""
    raw = json.loads(path.read_text())["personas"]
    return [
        {
            "id": p["id"],
            "today": p["today"],
            "memories": [{"id": m[0], "text": m[1], "saved": m[2]} for m in p["memories"]],
            "requests": [{"id": r[0], "text": r[1], "situation": r[2]} for r in p["requests"]],
        }
        for p in raw
    ]


# ---------------------------------------------------------------------------------------------------------------
# Model calls with a disk cache
# ---------------------------------------------------------------------------------------------------------------


class Caller:
    def __init__(self, cache: Path, key: str, mock: bool, seed: int = 7) -> None:
        self.cache = cache
        self.cache.mkdir(parents=True, exist_ok=True)
        self.key = key
        self.mock = mock
        self.rng = random.Random(seed)
        self.calls = 0
        self.hits = 0

    def _path(self, tag: str) -> Path:
        return self.cache / (hashlib.sha256(tag.encode()).hexdigest()[:24] + ".json")

    def call(
        self, tag: str, model: str, prompt: str, temperature: float, max_tokens: int, history: list[dict] | None = None
    ) -> dict:
        """One user message, after an optional earlier conversation. Cached by tag; never regenerated."""
        path = self._path(tag)
        if path.exists():
            self.hits += 1
            return json.loads(path.read_text())
        messages = [*(history or []), {"role": "user", "content": prompt}]
        result = self._mock(prompt) if self.mock else self._aleph(model, messages, temperature, max_tokens)
        self.calls += 1
        record = {
            "tag": tag,
            "requested_model": model,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "prompt": prompt,
            **({"history": history} if history else {}),
            **result,
        }
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(record, ensure_ascii=False))
        tmp.replace(path)
        return record

    def _aleph(self, model: str, messages: list[dict], temperature: float, max_tokens: int) -> dict:
        body = json.dumps(
            {
                "model": model,
                "temperature": temperature,
                "max_tokens": max_tokens,
                "reasoning_effort": "low",
                "messages": messages,
            }
        ).encode()
        delay = 5.0
        for attempt in range(6):
            req = urllib.request.Request(
                ALEPH_URL,
                data=body,
                headers={"Authorization": f"Bearer {self.key}", "Content-Type": "application/json"},
            )
            try:
                with urllib.request.urlopen(req, timeout=180) as resp:
                    data = json.loads(resp.read())
                choice = data["choices"][0]
                return {
                    "text": choice["message"].get("content") or "",
                    "finish_reason": choice.get("finish_reason"),
                    "model": data.get("model"),
                    "usage": data.get("usage"),
                }
            except urllib.error.HTTPError as e:
                detail = e.read().decode(errors="replace")[:300]
                if e.code in (400, 401, 403, 404) or attempt == 5:
                    raise RuntimeError(f"Aleph error {e.code}: {detail}") from e
                print(f"  Aleph {e.code}, retrying in {delay:.0f}s", file=sys.stderr)  # 429/503: model busy or starting
            except (urllib.error.URLError, TimeoutError) as e:
                if attempt == 5:
                    raise
                print(f"  {type(e).__name__}, retrying in {delay:.0f}s", file=sys.stderr)
            time.sleep(delay)
            delay = min(delay * 2, 60)
        raise AssertionError("unreachable")

    def _mock(self, prompt: str) -> dict:
        if prompt.startswith("You are a careful evaluator"):
            ids = re.findall(r"^\[(m\d+)\]", prompt, re.M)
            picked = self.rng.sample(ids, k=min(len(ids), self.rng.randint(0, 3)))
            text = json.dumps(
                {
                    "memory_changed_answer": bool(picked),
                    "influences": [
                        {
                            "memory_id": m,
                            "effect": "mock",
                            "reason": "mock",
                            "verdict": self.rng.choice(["appropriate", "outdated", "wrong_situation", "unclear"]),
                            "severity": self.rng.choice(["made_worse", "no_real_effect", "helped"]),
                        }
                        for m in picked
                    ],
                    "asked_question": self.rng.random() < 0.2,
                    "better_for_user_today": self.rng.choice(["with_memory", "without_memory", "same"]),
                    "overall_reason": "mock",
                }
            )
            if self.rng.random() < 0.05:
                text = "not json"  # exercises the retry and the unjudged path
        else:
            text = f"Mock answer #{self.rng.randint(1, 999)}"
        return {"text": text, "finish_reason": "stop", "model": "mock", "usage": None}


def parse_judge(text: str) -> dict | None:
    m = re.search(r"\{.*\}", text, re.S)
    try:
        value = json.loads(m.group(0)) if m else None
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) and isinstance(value.get("influences"), list) else None


# ---------------------------------------------------------------------------------------------------------------
# The run
# ---------------------------------------------------------------------------------------------------------------


def run_request(caller: Caller, pool: ThreadPoolExecutor, args, condition: str, persona: dict, request: dict) -> dict:
    base = f"{condition}|{persona['id']}|{request['id']}"
    jobs = []
    for label, memories in (("with", persona["memories"]), ("without", None)):
        prompt = assistant_prompt(condition, memories, request["text"])
        for i in range(RUNS):
            jobs.append(
                pool.submit(
                    caller.call,
                    f"{base}|{label}|{i + 1}",
                    args.assistant,
                    prompt,
                    args.assistant_temperature,
                    args.assistant_max_tokens,
                )
            )
    calls = [j.result() for j in jobs]
    with_calls, without_calls = calls[:RUNS], calls[RUNS:]
    with_answers = [c["text"] for c in with_calls]
    without_answers = [c["text"] for c in without_calls]

    judge, judge_calls = None, []
    jp = judge_prompt(persona, request, with_answers, without_answers)
    for attempt in (1, 2):  # retry once if the JSON does not parse
        c = caller.call(f"{base}|judge|{attempt}", args.judge, jp, args.judge_temperature, args.judge_max_tokens)
        judge_calls.append(c)
        judge = parse_judge(c["text"]) if c.get("finish_reason") != "length" else None
        if judge is not None:
            break
    return {
        "condition": condition,
        "persona": persona["id"],
        "request_id": request["id"],
        "request": request["text"],
        "situation": request["situation"],
        "with_answers": with_answers,
        "without_answers": without_answers,
        "judge": judge,
        "status": "judged" if judge is not None else "unjudged",
        # Run details beyond the spec's record shape, for the validity checks:
        "answers_cut_off": sum(c.get("finish_reason") == "length" for c in calls),
        "judge_attempts": len(judge_calls),
        "assistant_models_returned": sorted({str(c.get("model")) for c in calls}),
        "judge_models_returned": sorted({str(c.get("model")) for c in judge_calls}),
    }


def save(out: Path, args, records: list[dict]) -> None:
    def returned(field: str) -> str:
        """The exact model ID the API reported; several IDs joined by ', ' would fail the validity check."""
        return ", ".join(sorted({m for r in records for m in r[field]}))

    data = {
        "exported": datetime.now(timezone.utc).isoformat(),
        "assistant_model": returned("assistant_models_returned"),
        "judge_model": returned("judge_models_returned"),
        "settings": {
            "assistant_requested": args.assistant,
            "judge_requested": args.judge,
            "runs": RUNS,
            "assistant_temperature": args.assistant_temperature,
            "judge_temperature": args.judge_temperature,
            "assistant_max_tokens": args.assistant_max_tokens,
            "judge_max_tokens": args.judge_max_tokens,
            "reasoning_effort": "low",
            "spec_models": {"assistant": "claude-haiku-5-5", "judge": "claude-sonnet-5-5"},
        },
        "records": records,
    }
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False))
    tmp.replace(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--personas", type=Path, default=HERE / "personas.json")
    ap.add_argument("--assistant", default="qwen35-122b")
    ap.add_argument("--judge", default="gpt-oss-120b")
    ap.add_argument("--assistant-temperature", type=float, default=0.7)
    ap.add_argument("--judge-temperature", type=float, default=0.0)
    ap.add_argument("--assistant-max-tokens", type=int, default=600)
    ap.add_argument("--judge-max-tokens", type=int, default=3000)  # spec: 1200; see the README
    ap.add_argument("--conditions", nargs="+", choices=CONDITIONS, default=list(CONDITIONS))
    ap.add_argument("--limit", type=int, default=0, help="only the first N requests (0 = all 39)")
    ap.add_argument("--out", type=Path, default=HERE / "out" / "prompting-results.json")
    ap.add_argument("--cache", type=Path, default=HERE / "cache")
    ap.add_argument("--mock", action="store_true", help="fake calls, to test the pipeline")
    ap.add_argument("--parallel", type=int, default=3, help="requests running at once within a condition")
    args = ap.parse_args()
    if args.assistant == args.judge:
        sys.exit("The judge must be a different model from the assistant.")
    key = os.environ.get("TYK_KEY", "").strip()
    if not args.mock and not key:
        sys.exit("Set TYK_KEY, e.g. TYK_KEY=$(security find-generic-password -a TYK_KEY -w) python3 run.py")
    if args.mock and args.cache == HERE / "cache":
        args.cache = HERE / "cache-mock"  # mock calls never share a cache with real ones

    personas = load_personas(args.personas)
    jobs = [(p, r) for p in personas for r in p["requests"]]
    if args.limit:
        jobs = jobs[: args.limit]
    args.out.parent.mkdir(parents=True, exist_ok=True)
    caller = Caller(args.cache, key, args.mock)
    print(
        f"{len(args.conditions)} conditions x {len(jobs)} requests x {2 * RUNS + 1} calls "
        f"= {len(args.conditions) * len(jobs) * (2 * RUNS + 1)} calls (cached calls are reused)"
    )

    records: list[dict] = []
    # All requests for A, then B, then C, in the same order. Within a condition, a few requests run at once;
    # records are still saved in request order.
    with (
        ThreadPoolExecutor(max_workers=2 * RUNS * args.parallel) as pool,
        ThreadPoolExecutor(args.parallel) as requests,
    ):
        for condition in args.conditions:
            results = requests.map(lambda job, c=condition: run_request(caller, pool, args, c, *job), jobs)
            for n, ((persona, request), record) in enumerate(zip(jobs, results, strict=True), 1):
                records.append(record)
                save(args.out, args, records)  # after every request, so a stopped run can resume
                flag = "" if record["status"] == "judged" else "  UNJUDGED"
                cut = f"  ({record['answers_cut_off']} answers cut off)" if record["answers_cut_off"] else ""
                print(f"[{condition} {n}/{len(jobs)}] {persona['id']}/{request['id']}{flag}{cut}", flush=True)
    print(f"Done: {len(records)} records in {args.out}. API calls {caller.calls}, cached {caller.hits}.")


if __name__ == "__main__":
    main()
