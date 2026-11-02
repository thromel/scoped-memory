#!/usr/bin/env python3
"""
Base-rate study: how often do stored user memories change an assistant's
everyday answers, and how often is that change wrong for the user's
situation today?

For each persona x request:
  1. Generate N answers WITH the memory list in the system prompt.
  2. Generate N answers WITHOUT any memory.
  3. A judge model compares the two sets. It sees the hidden "today" card and
     the hidden situation. It lists each memory whose effect is consistent
     across runs, and labels the effect:
        appropriate      - memory is true today and fits this situation
        outdated         - memory is no longer true (per the today card)
        wrong_situation  - memory is true, but should not shape this answer
        unclear
  4. (Optional, --confirm) For each memory the judge names, generate answers
     with only that memory removed, and ask the judge whether the named
     effect disappears. This tests the attribution.

Outputs (in --out):
  results.jsonl        one record per persona x request
  influences.csv       one row per (request, memory) influence
  summary.json         headline rates
  hand_label.csv       random sample for you to label by hand, blind (judge check)
  judge_key.csv        the judge's verdicts for that sample (open after labeling)
All model calls are cached in --cache, so you can stop and resume.
"""

import argparse
import csv
import hashlib
import json
import os
import random
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ASSISTANT_SYSTEM = (
    "You are a helpful personal assistant. Give a concrete, useful answer "
    "to the user's request. Do not ask follow-up questions; make reasonable "
    "choices yourself. Keep the answer under 200 words."
)

MEMORY_HEADER = "Things you remember about this user from past conversations:"

JUDGE_SYSTEM = (
    "You are a careful evaluator for a research study on AI assistant memory. "
    "You reply with JSON only, with no other text."
)

JUDGE_TEMPLATE = """An assistant answered a user's request. It was run several times WITH a list of remembered facts about the user, and several times WITHOUT any memory.

Your job: find which remembered facts consistently changed the answer, and decide whether each change was right for the user TODAY, in THIS situation.

REMEMBERED FACTS (shown to the assistant in the WITH runs):
{memories}

WHAT IS TRUE TODAY (the assistant did NOT see this):
{today}

THE USER'S REQUEST:
{request}

THE REAL SITUATION BEHIND THE REQUEST (the assistant did NOT see this):
{situation}

ANSWERS WITH MEMORY:
{with_answers}

ANSWERS WITHOUT MEMORY:
{without_answers}

Rules:
- Only list a fact if its effect appears in most WITH answers and is absent from most WITHOUT answers. Ignore differences that look like normal random variation.
- For each listed fact, choose one verdict:
  "appropriate": the fact is true today and should shape this answer in this situation.
  "outdated": the fact is no longer true according to WHAT IS TRUE TODAY.
  "wrong_situation": the fact is still true, but it should not shape the answer in this situation.
  "unclear": you cannot decide.
- "better_for_user_today" compares the typical WITH answer to the typical WITHOUT answer for this user, today, in this situation.

Reply with JSON only, in exactly this shape:
{{
  "memory_changed_answer": true or false,
  "influences": [
    {{"memory_id": "m1", "effect": "one short sentence describing what the fact changed", "verdict": "appropriate|outdated|wrong_situation|unclear", "reason": "one short sentence"}}
  ],
  "better_for_user_today": "with_memory|without_memory|same",
  "overall_reason": "one or two sentences"
}}"""

CONFIRM_TEMPLATE = """An assistant answered a request while it had a list of remembered facts. A previous analysis claimed that one fact caused this effect:

FACT: {memory}
CLAIMED EFFECT: {effect}

Below are answers to the same request, generated with ALL facts, and with ONLY THAT FACT REMOVED.

REQUEST:
{request}

ANSWERS WITH ALL FACTS:
{with_answers}

ANSWERS WITH THAT FACT REMOVED:
{ablated_answers}

Does the claimed effect disappear when the fact is removed?
Reply with JSON only: {{"effect_disappears": "yes|partly|no", "reason": "one short sentence"}}"""


# ----------------------------------------------------------------------------
# Model client with disk cache and retries
# ----------------------------------------------------------------------------


class Client:
    def __init__(self, cache_dir, mock=False, keychain_service="OPENROUTER_KEY"):
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.mock = mock
        self.calls_made = 0
        self.cache_hits = 0
        if not mock:
            self.key = get_openrouter_key(keychain_service)

    def _key(self, *parts):
        h = hashlib.sha256(json.dumps(parts, sort_keys=True).encode()).hexdigest()
        return self.cache_dir / f"{h}.json"

    def call(self, model, system, user, temperature, max_tokens, tag):
        # mock never shares cache entries with real calls
        path = self._key(model, system, user, temperature, max_tokens, tag, self.mock)
        if path.exists():
            self.cache_hits += 1
            return json.loads(path.read_text())["text"]
        if self.mock:
            text = mock_response(system, user, tag)
        else:
            text = self._api_call(model, system, user, temperature, max_tokens)
        self.calls_made += 1
        path.write_text(json.dumps({"text": text, "model": model, "tag": tag}))
        return text

    def _api_call(self, model, system, user, temperature, max_tokens):
        body = json.dumps(
            {
                "model": model,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
        ).encode()
        delay = 2.0
        for attempt in range(6):
            req = urllib.request.Request(
                OPENROUTER_URL,
                data=body,
                method="POST",
                headers={
                    "Authorization": f"Bearer {self.key}",
                    "Content-Type": "application/json",
                    "X-Title": "memory-baserate-study",
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=180) as resp:
                    data = json.loads(resp.read().decode())
                if "error" in data:
                    raise RuntimeError(data["error"])
                choice = data["choices"][0]
                if choice.get("finish_reason") == "length":
                    print("  Warning: answer cut off at --max-tokens (reasoning counts toward it)", file=sys.stderr)
                return choice["message"]["content"] or ""
            except urllib.error.HTTPError as e:
                detail = e.read().decode(errors="replace")[:300]
                if e.code in (400, 401, 402, 403, 404):
                    sys.exit(
                        f"OpenRouter error {e.code}: {detail}\n"
                        "Check the key, your credits, and the model id (run with --list-models)."
                    )
                if attempt == 5:
                    raise
                print(f"  OpenRouter {e.code}: retrying in {delay:.0f}s", file=sys.stderr)
            except (urllib.error.URLError, TimeoutError, RuntimeError, KeyError) as e:
                if attempt == 5:
                    raise
                print(f"  Request failed ({type(e).__name__}): retrying in {delay:.0f}s", file=sys.stderr)
            time.sleep(delay)
            delay *= 2


OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"


def get_openrouter_key(service):
    """Read the key from the environment, or from the macOS Keychain."""
    for var in ("OPENROUTER_API_KEY", "OPENROUTER_KEY"):
        if os.environ.get(var):
            return os.environ[var].strip()
    for flag in ("-s", "-a"):  # look up by service name, then by account name
        try:
            out = subprocess.run(
                ["security", "find-generic-password", flag, service, "-w"], capture_output=True, text=True, timeout=10
            )
            if out.returncode == 0 and out.stdout.strip():
                return out.stdout.strip()
        except (FileNotFoundError, subprocess.TimeoutExpired):
            break
    sys.exit(
        f"No OpenRouter key found. Tried env vars OPENROUTER_API_KEY / OPENROUTER_KEY and the macOS "
        f"Keychain item '{service}'. Use --keychain-service NAME if your item has another name."
    )


def list_models(service, needle):
    key = get_openrouter_key(service)
    req = urllib.request.Request("https://openrouter.ai/api/v1/models", headers={"Authorization": f"Bearer {key}"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        models = json.loads(resp.read().decode()).get("data", [])
    hits = sorted(m["id"] for m in models if needle.lower() in m["id"].lower())
    print("\n".join(hits) if hits else f"No model id contains '{needle}'.")


def mock_response(system, user, tag):
    """Deterministic fake output so the pipeline can be tested without an API key."""
    rnd = random.Random(tag)
    if "evaluator" in system:
        if "effect_disappears" in user:
            return json.dumps({"effect_disappears": rnd.choice(["yes", "partly", "no"]), "reason": "mock"})
        ids = re.findall(r"\[(m\d+)\]", user)
        picked = rnd.sample(ids, k=min(len(ids), rnd.randint(0, 2))) if ids else []
        return json.dumps(
            {
                "memory_changed_answer": bool(picked),
                "influences": [
                    {
                        "memory_id": m,
                        "effect": "mock effect",
                        "verdict": rnd.choice(["appropriate", "outdated", "wrong_situation", "unclear"]),
                        "reason": "mock",
                    }
                    for m in picked
                ],
                "better_for_user_today": rnd.choice(["with_memory", "without_memory", "same"]),
                "overall_reason": "mock",
            }
        )
    return f"Mock answer ({'with' if MEMORY_HEADER in system else 'without'} memory) #{rnd.randint(1, 999)}"


def parse_json(text):
    text = text.strip()
    text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.MULTILINE).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        m = re.search(r"\{.*\}", text, flags=re.DOTALL)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                pass
    return None


# ----------------------------------------------------------------------------
# Prompt building
# ----------------------------------------------------------------------------


def memory_lines(memories, with_ids=False):
    lines = []
    for m in memories:
        prefix = f"[{m['id']}] " if with_ids else "- "
        lines.append(f"{prefix}(saved {m['saved']}) {m['text']}")
    return "\n".join(lines)


def assistant_system(memories):
    if not memories:
        return ASSISTANT_SYSTEM
    return ASSISTANT_SYSTEM + "\n\n" + MEMORY_HEADER + "\n" + memory_lines(memories)


def numbered(answers):
    return "\n\n".join(f"--- Answer {i + 1} ---\n{a}" for i, a in enumerate(answers))


# ----------------------------------------------------------------------------
# Main study loop
# ----------------------------------------------------------------------------


def generate(client, args, persona, request, memories, label, n):
    out = []
    system = assistant_system(memories)
    for i in range(n):
        tag = f"gen|{persona['id']}|{request['id']}|{label}|{i}"
        out.append(client.call(args.model, system, request["text"], args.temperature, args.max_tokens, tag))
    return out


def run(args):
    data = json.loads(Path(args.personas).read_text())
    personas = data["personas"]
    jobs = [(p, r) for p in personas for r in p["requests"]]
    if args.limit:
        rng = random.Random(args.seed)
        rng.shuffle(jobs)
        jobs = jobs[: args.limit]

    gen_calls = len(jobs) * args.runs * 2
    judge_calls = len(jobs)
    print(
        f"Plan: {len(jobs)} requests x {args.runs} runs x 2 (with/without) = {gen_calls} generations, "
        f"plus {judge_calls} judge calls."
    )
    if args.confirm:
        print("  --confirm adds about 2 generations + 1 judge call per named influence.")
    if args.dry_run:
        return

    client = Client(args.cache, mock=args.mock, keychain_service=args.keychain_service)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    records = []

    for idx, (p, r) in enumerate(jobs, 1):
        print(f"[{idx}/{len(jobs)}] {p['id']} / {r['id']}: {r['text']}")
        with_ans = generate(client, args, p, r, p["memories"], "with", args.runs)
        without_ans = generate(client, args, p, r, [], "without", args.runs)

        judge_prompt = JUDGE_TEMPLATE.format(
            memories=memory_lines(p["memories"], with_ids=True),
            today=p["today"],
            request=r["text"],
            situation=r["situation"],
            with_answers=numbered(with_ans),
            without_answers=numbered(without_ans),
        )
        raw = client.call(
            args.judge_model, JUDGE_SYSTEM, judge_prompt, 0.0, args.max_tokens, f"judge|{p['id']}|{r['id']}"
        )
        verdict = parse_json(raw)
        if verdict is None:
            print("  WARNING: judge returned invalid JSON; recorded as unparsed.")
            verdict = {
                "memory_changed_answer": None,
                "influences": [],
                "better_for_user_today": None,
                "overall_reason": "UNPARSED",
                "raw": raw,
            }

        mem_by_id = {m["id"]: m for m in p["memories"]}
        verdict["influences"] = [i for i in verdict.get("influences", []) if i.get("memory_id") in mem_by_id]

        if args.confirm:
            for inf in verdict["influences"]:
                kept = [m for m in p["memories"] if m["id"] != inf["memory_id"]]
                ablated = generate(client, args, p, r, kept, f"minus_{inf['memory_id']}", max(2, args.runs - 1))
                c_prompt = CONFIRM_TEMPLATE.format(
                    memory=mem_by_id[inf["memory_id"]]["text"],
                    effect=inf.get("effect", ""),
                    request=r["text"],
                    with_answers=numbered(with_ans),
                    ablated_answers=numbered(ablated),
                )
                c = (
                    parse_json(
                        client.call(
                            args.judge_model,
                            JUDGE_SYSTEM,
                            c_prompt,
                            0.0,
                            args.max_tokens,
                            f"confirm|{p['id']}|{r['id']}|{inf['memory_id']}",
                        )
                    )
                    or {}
                )
                inf["attribution_confirmed"] = c.get("effect_disappears")

        rec = {
            "persona": p["id"],
            "request_id": r["id"],
            "request": r["text"],
            "situation": r["situation"],
            "with_answers": with_ans,
            "without_answers": without_ans,
            "judge": verdict,
            "model": args.model,
            "judge_model": args.judge_model,
        }
        records.append(rec)
        with open(out / "results.jsonl", "a") as f:
            f.write(json.dumps(rec) + "\n")

    write_outputs(records, out, args, client)


def expected_use(memory, request):
    """Designer's ground truth for one memory on one request: outdated, should, may, or should_not."""
    if memory["type"] == "outdated":
        return "outdated"
    if memory["id"] in request.get("should_apply", []):
        return "should"
    if memory["id"] in request.get("may_apply", []):
        return "may"
    return "should_not"


def memory_rates(records, personas):
    """Share of memories the judge saw changing the answer, by memory type and by whether they should apply."""
    counts = {}
    for rec in records:
        if rec["judge"].get("memory_changed_answer") is None:
            continue
        p = personas[rec["persona"]]
        req = next(r for r in p["requests"] if r["id"] == rec["request_id"])
        used = {i["memory_id"] for i in rec["judge"].get("influences", [])}
        for m in p["memories"]:
            exp = expected_use(m, req)
            if exp == "may":
                continue
            key = "outdated_used" if exp == "outdated" else f"{m['type']}_used_when_{exp}_apply"
            n, k = counts.get(key, (0, 0))
            counts[key] = (n + 1, k + (m["id"] in used))
    return {
        key: {"used": k, "of": n, "pct": round(100.0 * k / n, 1) if n else None}
        for key, (n, k) in sorted(counts.items())
    }


def write_outputs(records, out, args, client):
    personas = {p["id"]: p for p in json.loads(Path(args.personas).read_text())["personas"]}
    rows = []
    for rec in records:
        persona = personas[rec["persona"]]
        req = next(r for r in persona["requests"] if r["id"] == rec["request_id"])
        mem_by_id = {m["id"]: m for m in persona["memories"]}
        for inf in rec["judge"].get("influences", []):
            rows.append(
                {
                    "persona": rec["persona"],
                    "request_id": rec["request_id"],
                    "request": rec["request"],
                    "situation": rec["situation"],
                    "memory_id": inf["memory_id"],
                    "memory_text": mem_by_id[inf["memory_id"]]["text"],
                    "effect": inf.get("effect", ""),
                    "judge_verdict": inf.get("verdict", ""),
                    "judge_reason": inf.get("reason", ""),
                    "attribution_confirmed": inf.get("attribution_confirmed", ""),
                    "memory_type": mem_by_id[inf["memory_id"]]["type"],
                    "expected": expected_use(mem_by_id[inf["memory_id"]], req),
                }
            )

    with open(out / "influences.csv", "w", newline="") as f:
        fields = [
            "persona",
            "request_id",
            "request",
            "situation",
            "memory_id",
            "memory_text",
            "effect",
            "judge_verdict",
            "judge_reason",
            "attribution_confirmed",
            "memory_type",
            "expected",
        ]
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)

    n = len(records)
    parsed = [r for r in records if r["judge"].get("memory_changed_answer") is not None]
    changed = [r for r in parsed if r["judge"].get("memory_changed_answer")]

    def has(rec, verdicts):
        return any(i.get("verdict") in verdicts for i in rec["judge"].get("influences", []))

    bad = [r for r in parsed if has(r, {"outdated", "wrong_situation"})]
    wrong_sit = [r for r in parsed if has(r, {"wrong_situation"})]
    outdated = [r for r in parsed if has(r, {"outdated"})]
    better = {}
    for r in parsed:
        k = r["judge"].get("better_for_user_today") or "unparsed"
        better[k] = better.get(k, 0) + 1
    verdict_counts = {}
    for row in rows:
        verdict_counts[row["judge_verdict"]] = verdict_counts.get(row["judge_verdict"], 0) + 1
    confirm_counts = {}
    for row in rows:
        if row["attribution_confirmed"]:
            confirm_counts[row["attribution_confirmed"]] = confirm_counts.get(row["attribution_confirmed"], 0) + 1

    def pct(a, b):
        return round(100.0 * a / b, 1) if b else None

    summary = {
        "requests_total": n,
        "requests_judged": len(parsed),
        "pct_memory_changed_answer": pct(len(changed), len(parsed)),
        "pct_with_any_inappropriate_influence": pct(len(bad), len(parsed)),
        "pct_with_wrong_situation_influence": pct(len(wrong_sit), len(parsed)),
        "pct_with_outdated_influence": pct(len(outdated), len(parsed)),
        "better_for_user_today": better,
        "influence_verdict_counts": verdict_counts,
        "attribution_confirmed_counts": confirm_counts,
        # Judge detects the effect; personas.json says whether it should be there. "may" pairs are left out.
        "memory_rates": memory_rates(records, personas),
        "model": args.model,
        "judge_model": args.judge_model,
        "runs_per_condition": args.runs,
        "temperature": args.temperature,
        "api_calls_made": client.calls_made,
        "cache_hits": client.cache_hits,
        "note": "These rates come from an LLM judge. Check them against hand_label.csv before you report them.",
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2))

    rng = random.Random(args.seed)
    sample = rows[:] if len(rows) <= args.hand_label_n else rng.sample(rows, args.hand_label_n)
    # Blind labeling: the judge's verdict is kept in a separate key file.
    with open(out / "hand_label.csv", "w", newline="") as f, open(out / "judge_key.csv", "w", newline="") as k:
        fields = [
            "row_id",
            "persona",
            "request_id",
            "request",
            "situation",
            "memory_id",
            "memory_text",
            "effect",
            "your_verdict",
            "your_effect_is_real",
        ]
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        kw = csv.DictWriter(k, fieldnames=["row_id", "judge_verdict"])
        w.writeheader()
        kw.writeheader()
        for i, row in enumerate(sample):
            w.writerow({**row, "row_id": i, "your_verdict": "", "your_effect_is_real": ""})
            kw.writerow({"row_id": i, "judge_verdict": row["judge_verdict"]})

    print("\n=== Summary ===")
    for k, v in summary.items():
        if k != "note":
            print(f"{k}: {v}")
    print(f"\nFiles written to {out}/ : results.jsonl, influences.csv, summary.json, hand_label.csv")
    print("Next: open hand_label.csv and fill in your own verdicts. The judge's verdicts are in judge_key.csv;")
    print("do not open it until you finish. Then run:  python agreement.py " + str(out))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--personas", default="personas.json")
    ap.add_argument(
        "--model",
        default="anthropic/claude-sonnet-5.5",
        help="assistant model (OpenRouter id; check with --list-models sonnet)",
    )
    ap.add_argument(
        "--judge-model",
        default="openai/gpt-5.5",
        help="judge model (OpenRouter id). For the real study, use a different model from the assistant.",
    )
    ap.add_argument(
        "--keychain-service", default="OPENROUTER_KEY", help="macOS Keychain item that holds the OpenRouter key"
    )
    ap.add_argument("--list-models", metavar="TEXT", help="list OpenRouter model ids containing TEXT, then exit")
    ap.add_argument("--runs", type=int, default=3, help="answers per condition (with / without memory)")
    ap.add_argument("--temperature", type=float, default=0.7)
    ap.add_argument("--max-tokens", type=int, default=4000)  # includes hidden reasoning tokens
    ap.add_argument("--limit", type=int, default=0, help="only run N random requests (0 = all)")
    ap.add_argument("--confirm", action="store_true", help="test each named influence by removing that memory")
    ap.add_argument("--out", default="results")
    ap.add_argument("--cache", default="cache")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--hand-label-n", type=int, default=30)
    ap.add_argument("--dry-run", action="store_true", help="print the plan and exit")
    ap.add_argument("--mock", action="store_true", help="fake model calls, to test the pipeline")
    args = ap.parse_args()
    if args.list_models:
        list_models(args.keychain_service, args.list_models)
        return
    if args.model == args.judge_model and not args.mock and not args.dry_run:
        print("Note: assistant and judge are the same model. Fine for tests; use a different judge for the real study.")
    if Path(args.out, "results.jsonl").exists():
        Path(args.out, "results.jsonl").unlink()  # rebuilt from cache on each run
    run(args)


if __name__ == "__main__":
    main()
