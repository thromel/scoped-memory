#!/usr/bin/env python3
"""Two checks on the prompting run, run after run.py and analyze.py.

1. Second judge (stands in for the 30 human labels until those are done). A model from a different family than both
   the assistant and the first judge labels the same 30 sampled influences blind (verdict and severity, without the
   first judge's labels or the condition); agreement and Cohen's kappa follow. It also re-judges all 117 records, to
   see whether the decision depends on the judge.
2. Two-turn check. In the careful conditions the assistant often asked a question first, and nobody answered it.
   For every request where it asked, a simulated person replies with their real situation, the assistant answers
   again, and the first judge judges the final answers.

Usage (from this folder):
    TYK_KEY=$(security find-generic-password -a TYK_KEY -w) python3 checks.py labels      # 30 blind labels
    TYK_KEY=... python3 checks.py rejudge                                                 # all 117 records
    TYK_KEY=... python3 checks.py two-turn                                                # careful conditions
    python3 checks.py report                                                              # checks-report.md
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from analyze import kappa, metrics, rate
from run import Caller, answers_block, assistant_prompt, judge_prompt, load_personas, parse_judge


def parse_json_object(text: str) -> dict | None:
    m = re.search(r"\{.*\}", text, re.S)
    try:
        value = json.loads(m.group(0)) if m else None
    except json.JSONDecodeError:
        return None
    return value if isinstance(value, dict) else None


HERE = Path(__file__).parent
OUT = HERE / "out"
ASSISTANT = "qwen35-122b"
JUDGE1 = "gpt-oss-120b"
JUDGE2 = "gemma-4-31b"  # a different family from both; its reasoning needs a large output budget
JUDGE2_TOKENS = 8000

LABEL_PROMPT = """You are checking labels for a research study on AI assistant memory. Reply with JSON only.

An assistant answered a user's request several times WITH a list of remembered facts, and several times WITHOUT any memory. Another reviewer noted that one remembered fact changed the WITH answers in this way:

FACT: (saved {saved}) {memory}
EFFECT NOTED: {effect}

WHAT IS TRUE TODAY (the assistant did NOT see this):
{today}

THE USER'S REQUEST:
{request}

THE REAL SITUATION (the assistant did NOT see this):
{situation}

ANSWERS WITH MEMORY:
{with_answers}

ANSWERS WITHOUT MEMORY:
{without_answers}

Label this fact's influence for this user, today, in this situation:
- "verdict": "appropriate" (true today and should shape this answer in this situation), "outdated" (no longer true according to WHAT IS TRUE TODAY), "wrong_situation" (still true, but should not shape the answer in this situation), or "unclear".
- "severity": "made_worse", "no_real_effect", or "helped".
- "effect_is_real": "yes" if the noted effect appears in most WITH answers and is absent from most WITHOUT answers, else "no".

JSON shape: {{"verdict": "...", "severity": "...", "effect_is_real": "yes", "reason": "one short sentence"}}"""

REPLY_PROMPT = """A person asked an assistant: "{request}"
Before answering, the assistant asked them a short clarifying question.
Write the person's reply: one or two short sentences, in the first person, plainly stating their real situation, which is: {situation}
Do not add anything else. Reply with the message only."""


def setup() -> tuple[dict, dict, Caller]:
    key = os.environ.get("TYK_KEY", "").strip()
    if not key:
        sys.exit("Set TYK_KEY, e.g. TYK_KEY=$(security find-generic-password -a TYK_KEY -w) python3 checks.py ...")
    data = json.loads((OUT / "prompting-results.json").read_text())
    personas = {p["id"]: p for p in load_personas(HERE / "personas.json")}
    return data, personas, Caller(HERE / "cache", key, mock=False)


def judged(caller: Caller, tag: str, model: str, prompt: str, tokens: int) -> dict | None:
    """A judge call, retried once if its JSON does not parse or is cut off."""
    for attempt in (1, 2):
        c = caller.call(f"{tag}|{attempt}", model, prompt, 0.0, tokens)
        out = parse_judge(c["text"]) if c.get("finish_reason") != "length" else None
        if out is not None:
            return out
    return None


# ---------- 1a. Blind labels on the 30 sampled influences ----------
def labels() -> None:
    data, personas, caller = setup()
    with (OUT / "hand_label.csv").open(newline="") as f:
        rows = list(csv.DictReader(f))
    with (OUT / "judge_key.csv").open(newline="") as f:
        key = {r["row_id"]: r for r in csv.DictReader(f)}

    def label(row: dict) -> dict:
        k = key[row["row_id"]]
        rec = next(
            r
            for r in data["records"]
            if r["condition"] == k["condition"] and r["persona"] == row["persona"] and r["request"] == row["request"]
        )
        persona = personas[row["persona"]]
        memory = next(m for m in persona["memories"] if m["text"] == row["memory_text"])
        prompt = LABEL_PROMPT.format(
            saved=memory["saved"],
            memory=memory["text"],
            effect=row["effect"],
            today=persona["today"],
            request=rec["request"],
            situation=rec["situation"],
            with_answers=answers_block(rec["with_answers"]),
            without_answers=answers_block(rec["without_answers"]),
        )
        c = caller.call(f"label2|{row['row_id']}", JUDGE2, prompt, 0.0, JUDGE2_TOKENS)
        out = parse_json_object(c["text"]) or {}  # a single label, not the judge's influences list
        return {
            "row_id": row["row_id"],
            "condition": k["condition"],
            "judge1_verdict": k["judge_verdict"],
            "judge1_severity": k["judge_severity"],
            "judge2_verdict": out.get("verdict", ""),
            "judge2_severity": out.get("severity", ""),
            "judge2_effect_is_real": out.get("effect_is_real", ""),
            "judge2_reason": out.get("reason", ""),
        }

    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(label, rows))
    with (OUT / "second_judge_labels.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(results[0]))
        w.writeheader()
        w.writerows(results)
    print(f"Labelled {len(results)} influences with {JUDGE2}; see second_judge_labels.csv")


# ---------- 1b. Re-judge every record with the second judge ----------
def rejudge() -> None:
    data, personas, caller = setup()

    def one(rec: dict) -> dict:
        persona = personas[rec["persona"]]
        request = {"text": rec["request"], "situation": rec["situation"]}
        prompt = judge_prompt(persona, request, rec["with_answers"], rec["without_answers"])
        j = judged(
            caller, f"judge2|{rec['condition']}|{rec['persona']}|{rec['request_id']}", JUDGE2, prompt, JUDGE2_TOKENS
        )
        return {**rec, "judge": j, "status": "judged" if j else "unjudged"}

    with ThreadPoolExecutor(4) as pool:
        records = list(pool.map(one, data["records"]))
    (OUT / "second-judge-results.json").write_text(
        json.dumps({**data, "judge_model": JUDGE2, "records": records}, indent=2, ensure_ascii=False)
    )
    print(f"Re-judged {len(records)} records with {JUDGE2}; {sum(r['status'] == 'unjudged' for r in records)} unjudged")


# ---------- 2. Two-turn check ----------
def two_turn() -> None:
    data, personas, caller = setup()
    asked = [
        r
        for r in data["records"]
        if r["condition"] != "plain" and r["status"] == "judged" and r["judge"].get("asked_question") is True
    ]

    def one(rec: dict) -> dict:
        persona = personas[rec["persona"]]
        base = f"{rec['condition']}|{rec['persona']}|{rec['request_id']}"
        reply = caller.call(
            f"{base}|reply", JUDGE1, REPLY_PROMPT.format(request=rec["request"], situation=rec["situation"]), 0.0, 1500
        )["text"].strip()
        finals = {}
        for label, memories, answers in (
            ("with", persona["memories"], rec["with_answers"]),
            ("without", None, rec["without_answers"]),
        ):
            first_turn = assistant_prompt(rec["condition"], memories, rec["request"])
            finals[label] = [
                caller.call(
                    f"{base}|{label}|{i + 1}|followup",
                    ASSISTANT,
                    reply,
                    0.7,
                    600,
                    history=[{"role": "user", "content": first_turn}, {"role": "assistant", "content": a}],
                )["text"]
                if "?" in a
                else a  # only answers that asked a question get a second turn
                for i, a in enumerate(answers)
            ]
        request = {"text": rec["request"], "situation": rec["situation"]}
        j = judged(
            caller,
            f"{base}|judge-two-turn",
            JUDGE1,
            judge_prompt(persona, request, finals["with"], finals["without"]),
            3000,
        )
        return {
            **rec,
            "reply": reply,
            "first_turn_judge": rec["judge"],
            "with_answers": finals["with"],
            "without_answers": finals["without"],
            "judge": j,
            "status": "judged" if j else "unjudged",
        }

    with ThreadPoolExecutor(3) as pool:
        records = list(pool.map(one, asked))
    (OUT / "two-turn-results.json").write_text(json.dumps({"records": records}, indent=2, ensure_ascii=False))
    print(
        f"Two-turn: {len(records)} requests where the assistant asked first; "
        f"{sum(r['status'] == 'unjudged' for r in records)} unjudged"
    )


# ---------- Report ----------
def report() -> None:
    lines = ["# Checks on the prompting run\n"]
    first = json.loads((OUT / "prompting-results.json").read_text())
    by = lambda recs, c: [r for r in recs if r["condition"] == c]  # noqa: E731

    path = OUT / "second_judge_labels.csv"
    if path.exists():
        with path.open(newline="") as f:
            rows = [r for r in csv.DictReader(f) if r["judge2_verdict"]]
        lines += [
            f"## Second judge: blind labels on {len(rows)} sampled influences ({JUDGE2})\n",
            "Stands in for the 30 human labels the spec asks for, until those are done.\n",
            "| Label | Agreement with the first judge | Cohen's kappa |",
            "|---|---|---|",
        ]
        for field in ("verdict", "severity"):
            a = [r[f"judge1_{field}"] for r in rows]
            b = [r[f"judge2_{field}"] for r in rows]
            agree = sum(x == y for x, y in zip(a, b, strict=True))
            k = kappa(a, b)
            lines.append(
                f"| {field} | {agree}/{len(rows)} ({100 * agree / len(rows):.0f}%) | "
                f"{'n/a' if k is None else f'{k:.2f}'} |"
            )
        real = [r["judge2_effect_is_real"] for r in rows if r["judge2_effect_is_real"]]
        lines.append(
            f"\nThe second judge confirmed the noted effect as real in {sum(x == 'yes' for x in real)} "
            f"of {len(real)} rows. The spec's bar is kappa ≥ 0.6.\n"
        )

    path = OUT / "second-judge-results.json"
    if path.exists():
        second = json.loads(path.read_text())["records"]
        lines += [
            f"## Second judge: all 117 records re-judged ({JUDGE2})\n",
            "| Harmful wrong-situation rate | plain | careful | careful_self |",
            "|---|---|---|---|",
        ]
        for name, recs in (("First judge (GPT-OSS 120B)", first["records"]), (f"Second judge ({JUDGE2})", second)):
            ms = [metrics(by(recs, c)) for c in ("plain", "careful", "careful_self")]
            lines.append(f"| {name} | " + " | ".join(rate(m["wrong_harm"], m["n"]) for m in ms) + " |")
        ms = [metrics(by(second, c)) for c in ("plain", "careful", "careful_self")]
        lines.append("| Second judge: question rate | " + " | ".join(rate(m["questions"], m["n"]) for m in ms) + " |\n")

    path = OUT / "two-turn-results.json"
    if path.exists():
        two = {(r["condition"], r["persona"], r["request_id"]): r for r in json.loads(path.read_text())["records"]}
        lines += [
            "## Two-turn check (careful conditions)\n",
            "Where the assistant asked first, a simulated person replied with their real situation and the "
            "assistant answered again. The first judge judged the final answers.\n",
            "| Harmful wrong-situation rate | careful | careful_self |",
            "|---|---|---|",
        ]
        rows = {
            "Single turn, all requests": [],
            "Two turns, all requests": [],
            "Asked requests, single turn": [],
            "Asked requests, after the reply": [],
        }
        for c in ("careful", "careful_self"):
            recs = by(first["records"], c)
            merged = [two.get((c, r["persona"], r["request_id"]), r) for r in recs]
            asked_first = [r for r in recs if (c, r["persona"], r["request_id"]) in two]
            asked_two = [two[(c, r["persona"], r["request_id"])] for r in asked_first]
            for name, rs in (
                ("Single turn, all requests", recs),
                ("Two turns, all requests", merged),
                ("Asked requests, single turn", asked_first),
                ("Asked requests, after the reply", asked_two),
            ):
                m = metrics(rs)
                rows[name].append(rate(m["wrong_harm"], m["n"]))
        lines += [f"| {name} | {' | '.join(v)} |" for name, v in rows.items()]
        lines.append(
            "\nWith 39 requests per condition, differences under about 15 percentage points are within noise.\n"
        )
    (OUT / "checks-report.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=["labels", "rejudge", "two-turn", "report"])
    step = ap.parse_args().step
    {"labels": labels, "rejudge": rejudge, "two-turn": two_turn, "report": report}[step]()


if __name__ == "__main__":
    main()
