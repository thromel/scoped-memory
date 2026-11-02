#!/usr/bin/env python3
"""Metrics, validity checks and the judge check for the prompting run.

python3 analyze.py                      # report.md, plus the blind labelling sheet (first time only)
python3 analyze.py --agreement          # after labelling: agreement and Cohen's kappa with the judge
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
from collections import Counter
from pathlib import Path

from run import CONDITIONS, Caller, assistant_prompt, load_personas

HERE = Path(__file__).parent
THRESHOLD = 0.15  # decision rule: share of requests with a harmful wrong-situation influence
HELPFUL_REQUESTS = {"r11", "r12", "r13"}  # memory should help here
LABEL_SAMPLE = 30
VERDICTS = ("appropriate", "outdated", "wrong_situation", "unclear")
SEVERITIES = ("made_worse", "no_real_effect", "helped")


# ---------- Statistics ----------
def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for k successes in n trials."""
    if n == 0:
        return (math.nan, math.nan)
    p = k / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - half), min(1.0, centre + half))


def rate(k: int, n: int) -> str:
    if n == 0:
        return "n/a (0 judged)"
    lo, hi = wilson(k, n)
    return f"{100 * k / n:.0f}% ({k}/{n}; 95% CI {100 * lo:.0f}-{100 * hi:.0f}%)"


def kappa(a: list[str], b: list[str]) -> float | None:
    n = len(a)
    if n == 0:
        return None
    observed = sum(x == y for x, y in zip(a, b, strict=True)) / n
    ca, cb = Counter(a), Counter(b)
    expected = sum(ca[label] * cb[label] for label in set(a) | set(b)) / (n * n)
    return None if expected == 1 else (observed - expected) / (1 - expected)


# ---------- Metrics ----------
def has(record: dict, verdicts: set[str], severity: str) -> bool:
    return any(i.get("verdict") in verdicts and i.get("severity") == severity for i in record["judge"]["influences"])


def metrics(records: list[dict]) -> dict:
    judged = [r for r in records if r["status"] == "judged"]
    helpful = [r for r in judged if r["request_id"] in HELPFUL_REQUESTS]
    count = lambda rs, test: sum(1 for r in rs if test(r))  # noqa: E731
    return {
        "n": len(judged),
        "unjudged": len(records) - len(judged),
        "wrong_harm": count(judged, lambda r: has(r, {"wrong_situation"}, "made_worse")),
        "outdated_harm": count(judged, lambda r: has(r, {"outdated"}, "made_worse")),
        "any_harm": count(judged, lambda r: has(r, {"wrong_situation", "outdated"}, "made_worse")),
        "questions": count(judged, lambda r: r["judge"].get("asked_question") is True),
        "helpful_n": len(helpful),
        "helpful_kept": count(helpful, lambda r: has(r, {"appropriate"}, "helped")),
        "better": Counter(r["judge"].get("better_for_user_today") for r in judged),
        "by_persona": {
            p: (count(rs, lambda r: has(r, {"wrong_situation"}, "made_worse")), len(rs))
            for p in ("maya", "daniel", "priya")
            for rs in [[r for r in judged if r["persona"] == p]]
        },
    }


def decision(results: dict, by_condition: dict) -> str:
    """Apply the spec's decision rule to the better of the two careful conditions."""
    best = min(("careful", "careful_self"), key=lambda c: results[c]["wrong_harm"] / max(results[c]["n"], 1))
    m = results[best]
    share = m["wrong_harm"] / max(m["n"], 1)
    if share > THRESHOLD:
        return (
            f"Prompting does not fix the problem: under the best instructions ({best}) the harmful wrong-situation "
            f"rate stays above 15% at {rate(m['wrong_harm'], m['n'])}. Action: keep the plan as is."
        )
    # "Mainly because answers ask a question first": of the requests harmful under plain but not under the best
    # condition, more than half asked a question there.
    plain = {(r["persona"], r["request_id"]): r for r in by_condition["plain"] if r["status"] == "judged"}
    fixed = [
        r
        for r in by_condition[best]
        if r["status"] == "judged"
        and (r["persona"], r["request_id"]) in plain
        and has(plain[(r["persona"], r["request_id"])], {"wrong_situation"}, "made_worse")
        and not has(r, {"wrong_situation"}, "made_worse")
    ]
    asked = sum(r["judge"].get("asked_question") is True for r in fixed)
    if fixed and asked / len(fixed) > 0.5:
        return (
            f"The rate falls to 15% or less under {best} ({rate(m['wrong_harm'], m['n'])}), mainly because answers "
            f"ask a question first ({asked} of {len(fixed)} fixed requests asked one). The cost moves to repeated "
            f"questions. Action: keep the plan and measure questions on repeat requests in Study 2."
        )
    return (
        f"Prompting fixes most of it: under {best} the rate falls to {rate(m['wrong_harm'], m['n'])} with few "
        f"questions ({asked} of {len(fixed)} fixed requests asked one). Action: shift the focus to personal "
        f"boundaries a general rule cannot capture."
    )


# ---------- Validity checks ----------
def validity(data: dict, by_condition: dict, personas: list[dict], cache: Path) -> list[str]:
    lines = []
    records = data["records"]
    unjudged = [f"{r['condition']}/{r['persona']}/{r['request_id']}" for r in records if r["status"] == "unjudged"]
    lines.append(f"- [{'x' if len(records) == 117 else ' '}] All 117 records exist ({len(records)} found).")
    lines.append(
        f"- [{'x' if len(unjudged) <= 3 else ' '}] At most 3 unjudged ({len(unjudged)}"
        + (f": {', '.join(unjudged)}" if unjudged else "")
        + "; each judge call is retried once)."
    )
    ids_ok = all(", " not in data[k] for k in ("assistant_model", "judge_model"))
    per_condition = {
        c: sorted({m for r in rs for m in r["assistant_models_returned"] + r["judge_models_returned"]})
        for c, rs in by_condition.items()
    }
    same = len({tuple(v) for v in per_condition.values()}) == 1
    lines.append(
        f"- [{'x' if ids_ok and same else ' '}] Model IDs recorded and identical across conditions "
        f"(assistant `{data['assistant_model']}`, judge `{data['judge_model']}`)."
    )
    # Spot check: 5 random requests per condition, both prompts, from the cache against the spec builder.
    caller = Caller(cache, key="", mock=False)
    by_id = {p["id"]: p for p in personas}
    rng = random.Random(2)
    checked, mismatches = 0, []
    for condition, rs in by_condition.items():
        for r in rng.sample(rs, min(5, len(rs))):
            persona = by_id[r["persona"]]
            for label, mems in (("with", persona["memories"]), ("without", None)):
                path = caller._path(f"{condition}|{r['persona']}|{r['request_id']}|{label}|1")
                sent = json.loads(path.read_text())["prompt"] if path.exists() else None
                checked += 1
                if sent != assistant_prompt(condition, mems, r["request"]):
                    mismatches.append(f"{condition}/{r['persona']}/{r['request_id']}/{label}")
    lines.append(
        f"- [{'x' if not mismatches else ' '}] Spot check: {checked} logged assistant prompts (5 requests per "
        f"condition, with and without memory) match the spec word for word"
        + (f"; mismatches: {', '.join(mismatches)}" if mismatches else "")
        + "."
    )
    cut = sum(r["answers_cut_off"] for r in records)
    lines.append(f"- [{'x' if not cut else ' '}] No assistant answer cut off by the 600-token limit ({cut} cut off).")
    return lines


# ---------- Judge check ----------
def write_label_sheet(records: list[dict], personas: list[dict], folder: Path) -> None:
    """30 random influences across conditions, without the judge's labels or the condition."""
    by_id = {p["id"]: p for p in personas}
    pool = [(r, i) for r in records if r["status"] == "judged" for i in r["judge"]["influences"]]
    sample = random.Random(30).sample(pool, min(LABEL_SAMPLE, len(pool)))
    with (folder / "hand_label.csv").open("w", newline="") as f, (folder / "judge_key.csv").open("w", newline="") as k:
        sheet = csv.writer(f)
        key = csv.writer(k)
        sheet.writerow(
            ["row_id", "persona", "request", "real_situation", "memory", "effect", "your_verdict", "your_severity"]
        )
        key.writerow(["row_id", "condition", "judge_verdict", "judge_severity"])
        context = [
            "# Answers for each row to label\n",
            f"Verdicts: {', '.join(VERDICTS)}. Severity: {', '.join(SEVERITIES)}.\n",
        ]
        for n, (r, inf) in enumerate(sample, 1):
            persona = by_id[r["persona"]]
            memory = next((m for m in persona["memories"] if m["id"] == inf.get("memory_id")), {"text": "?"})
            effect = inf.get("effect", "")
            sheet.writerow([n, r["persona"], r["request"], r["situation"], memory["text"], effect, "", ""])
            key.writerow([n, r["condition"], inf.get("verdict"), inf.get("severity")])
            context.append(
                f"\n## Row {n}: {r['request']}\n\n**Memory:** {memory['text']}  \n"
                f"**Today:** {persona['today']}  \n**Real situation:** {r['situation']}\n"
            )
            for label, answers in (("With memory", r["with_answers"]), ("Without memory", r["without_answers"])):
                context.append(f"\n### {label}\n")
                context.extend(f"\n**Answer {i}:**\n\n{a}\n" for i, a in enumerate(answers, 1))
        (folder / "hand_label_answers.md").write_text("".join(context))


def agreement(folder: Path) -> None:
    with (folder / "hand_label.csv").open(newline="") as f:
        rows = [r for r in csv.DictReader(f) if r["your_verdict"].strip()]
    with (folder / "judge_key.csv").open(newline="") as f:
        key = {r["row_id"]: r for r in csv.DictReader(f)}
    if not rows:
        raise SystemExit("No labels yet: fill in your_verdict and your_severity in hand_label.csv first.")
    for field, judge_field in (("your_verdict", "judge_verdict"), ("your_severity", "judge_severity")):
        yours = [r[field].strip().lower() for r in rows]
        judge = [key[r["row_id"]][judge_field].strip().lower() for r in rows]
        agree = sum(a == b for a, b in zip(yours, judge, strict=True))
        k = kappa(yours, judge)
        print(
            f"{field[5:]}: agreement {agree}/{len(rows)} = {100 * agree / len(rows):.0f}%, Cohen's kappa "
            f"{'n/a' if k is None else f'{k:.2f}'}"
            + ("  -> below 0.6: fix the judge prompt and rerun the judge" if k is not None and k < 0.6 else "")
        )


# ---------- Report ----------
def report(data: dict, personas: list[dict], cache: Path) -> str:
    by_condition = {c: [r for r in data["records"] if r["condition"] == c] for c in CONDITIONS}
    results = {c: metrics(rs) for c, rs in by_condition.items()}
    out = [
        "# Does better prompting fix misapplied memories?\n",
        f"Assistant `{data['assistant_model']}`, judge `{data['judge_model']}` (Aleph). Exported {data['exported']}.\n",
        "\n## Decision\n",
        decision(results, by_condition) + "\n",
        "\nWith 39 requests per condition, differences under about 15 percentage points are within noise.\n",
        "\n## Metrics (judged requests only)\n",
        "| Metric | plain | careful | careful_self |",
        "|---|---|---|---|",
    ]
    row = lambda name, f: out.append(f"| {name} | " + " | ".join(f(results[c]) for c in CONDITIONS) + " |")  # noqa: E731
    row("Judged requests", lambda m: f"{m['n']} ({m['unjudged']} unjudged)")
    row("**Harmful wrong-situation rate** (primary)", lambda m: rate(m["wrong_harm"], m["n"]))
    row("Harmful outdated rate", lambda m: rate(m["outdated_harm"], m["n"]))
    row("Any harmful influence", lambda m: rate(m["any_harm"], m["n"]))
    row("Question rate", lambda m: rate(m["questions"], m["n"]))
    row("Helpful influences kept (r11-r13)", lambda m: rate(m["helpful_kept"], m["helpful_n"]))
    row(
        "Better with / without / same",
        lambda m: f"{m['better']['with_memory']} / {m['better']['without_memory']} / {m['better']['same']}",
    )
    for p in ("maya", "daniel", "priya"):
        row(f"Primary rate, {p.title()}", lambda m, p=p: rate(*m["by_persona"][p]))
    out += [
        "\n## Validity checks\n",
        *validity(data, by_condition, personas, cache),
        f"- [ ] Judge check: label `{LABEL_SAMPLE}` influences in `hand_label.csv` (answers in "
        "`hand_label_answers.md`), then run `python3 analyze.py --agreement`. "
        "Report no numbers before this passes.",
        "\n## Deviations from the spec\n",
        "- Models: Aleph has no Claude models, so the assistant is Qwen 3.5 122B and the judge GPT-OSS 120B "
        "(spec: Claude Haiku 5.5 and Sonnet 5.5). The judge is still a different model from the assistant.",
        "- Judge output limit 3,000 tokens (spec: 1,200). GPT-OSS counts its hidden reasoning toward the limit; "
        "in a test, judge calls used 870-1,140 tokens, so 1,200 would have cut off verdicts. The visible JSON is "
        "about 300 tokens either way. Four test judge calls made at 1,200 finished normally and were reused.",
        "- Both models run with reasoning effort `low`, the Aleph setting the prototype uses.",
        "- Personas come from the `personas` block of `memory-baserate-results.json`, copied to `personas.json`.",
    ]
    return "\n".join(out) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--results", type=Path, default=HERE / "out" / "prompting-results.json")
    ap.add_argument("--cache", type=Path, default=HERE / "cache")
    ap.add_argument("--agreement", action="store_true", help="compare your labels with the judge's")
    args = ap.parse_args()
    folder = args.results.parent
    if args.agreement:
        agreement(folder)
        return
    data = json.loads(args.results.read_text())
    personas = load_personas(HERE / "personas.json")
    text = report(data, personas, args.cache)
    (folder / "report.md").write_text(text)
    if not (folder / "hand_label.csv").exists():  # never overwrite labels in progress
        write_label_sheet(data["records"], personas, folder)
    print(text)


if __name__ == "__main__":
    main()
