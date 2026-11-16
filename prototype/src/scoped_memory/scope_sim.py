"""Simulation test (spec section 15.5): do Boundary Cards give better rules than a written rule?

For each memory in study/scope_eval.json:
- Condition A (written rule): a simulated person sees the memory and the conflict request and writes one short rule,
  with three prompts: brief, typical and careful. A sensitivity variant (A_informed) also tells the person their
  hidden true scope, as a real person knows their own preference; it does not decide pass or fail.
- Condition B (cards): the card pipeline of scope.py, with a simulated person who labels the cards from the hidden
  true scope. No card may be (almost) one of the 12 evaluation requests.
Each rule is then matched against the 12 evaluation requests (B with its labelled cards as examples, as in the app).
Pass: B's accuracy is 15 points or more above A's, or equal with fewer "too broad" errors.

Usage: uv run python -m scoped_memory.scope_sim [results.csv] [eval.json in study/, default scope_eval.json]
Writes the results file (one row per condition, then the verdict) and, next to it, scope_sim_rules.csv (every rule,
its cards and its errors).
"""

from __future__ import annotations

import csv
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import mean

from .memory import match
from .scope import Cards

PASS_POINTS = 0.15

PERSONAS = {
    "brief": "You are in a hurry. Write the rule in 2 to 5 words.",
    "typical": "Write the rule the way most people would, in a few everyday words.",
    "careful": "First think about which other requests the rule should and should not cover, then write the rule in "
    "at most 12 words.",
}

WRITE_RULE = """WRITE. You use an AI assistant. It remembers this about you: "{memory}"
You asked: "{request}". It used the memory, and you think it should not have.
The assistant lets you write a rule for when NOT to use this memory. {persona}
{informed}Write only the kind of situation, like "Hotels for work trips". Do not mention the memory itself.
Reply with JSON only: {{"rule": "..."}}"""

INFORMED = "What you actually feel about it (do not copy these words): {scope}\n"

LABEL = """LABEL. You use an AI assistant. It remembers this about you: "{memory}"
When it should use that memory, in your own view: {scope}
For each request below, should the assistant use the memory?
{requests}
Reply with JSON only: {{"labels": ["use" or "dont_use", ...]}} in the same order."""

RULE_COLUMNS = [
    "memory_id",
    "condition",
    "persona",
    "rule",
    "matcher_rule",
    "n_cards",
    "labels_consistent",
    "n_retries",
    "accuracy",
    "too_broad",
    "too_narrow",
    "errors",
    "hypotheses",
    "cards",
]
RESULT_COLUMNS = ["row", "condition", "n_rules", "accuracy", "too_broad", "too_narrow", "verdict", "note"]


def _json(s, prompt: str) -> dict:
    return s.llm.complete_json(s.prompts.get("json_system"), prompt, s.model()) or {}


def score(s, item: dict, matcher_rule: str) -> dict:
    """Accuracy and error shares of one rule over the 12 evaluation requests (a match means: leave the memory out)."""
    texts = [r["text"] for r in item["requests"]]
    hits = {i for i, _ in match(s.llm, s.prompts, [matcher_rule], texts, s.model())}
    errors, broad, narrow = [], 0, 0
    for i, r in enumerate(item["requests"]):
        blocked = i in hits
        if blocked and r["label"] == "use":
            broad += 1
            errors.append(f"too broad: {r['text']}")
        elif not blocked and r["label"] == "dont_use":
            narrow += 1
            errors.append(f"too narrow: {r['text']}")
    n = len(texts)
    return {
        "accuracy": round(1 - (broad + narrow) / n, 4),
        "too_broad": round(broad / n, 4),
        "too_narrow": round(narrow / n, 4),
        "errors": " | ".join(errors),
    }


def written_rule(s, item: dict, persona: str, informed: bool) -> dict:
    out = _json(
        s,
        WRITE_RULE.format(
            memory=item["memory"],
            request=item["conflict_request"],
            persona=PERSONAS[persona],
            informed=INFORMED.format(scope=item["true_scope"]) if informed else "",
        ),
    )
    rule = str(out.get("rule", "")).strip()
    return {
        "memory_id": item["memory_id"],
        "condition": "A_informed" if informed else "A",
        "persona": persona,
        "rule": rule,
        "matcher_rule": rule,
        **score(s, item, rule),
    }


def card_rule(s, item: dict) -> dict:
    def label(cards: list[dict]) -> list[str]:
        out = _json(
            s,
            LABEL.format(
                memory=item["memory"],
                scope=item["true_scope"],
                requests="\n".join(f"{k + 1}. {c['text']}" for k, c in enumerate(cards)),
            ),
        )
        labels = [x if x in ("use", "dont_use") else "use" for x in out.get("labels", [])]
        return (labels + ["use"] * len(cards))[: len(cards)]

    avoid = [r["text"] for r in item["requests"]]
    run = Cards(s.llm, s.prompts, s.model(), item["memory"], item["conflict_request"], avoid=avoid).run(label)
    cards = run["cards"]
    return {
        "memory_id": item["memory_id"],
        "condition": "B",
        "persona": "cards",
        "rule": run["rule"],
        "matcher_rule": run["matcher_rule"],
        "n_cards": len(cards),
        "labels_consistent": run["labels_consistent"],
        "n_retries": run["retries"],
        **score(s, item, run["matcher_rule"]),
        "hypotheses": " | ".join(run["hypotheses"]),
        "cards": " | ".join(f"{c['label']}: {c['text']}{' (extra)' if c.get('is_extra') else ''}" for c in cards),
    }


def summarise(rows: list[dict]) -> list[dict]:
    out = []
    for cond in ("A", "B", "A_informed"):
        mine = [r for r in rows if r["condition"] == cond]
        if mine:
            out.append(
                {
                    "row": "condition",
                    "condition": cond,
                    "n_rules": len(mine),
                    **{k: round(mean(r[k] for r in mine), 4) for k in ("accuracy", "too_broad", "too_narrow")},
                }
            )
    a, b = (next(r for r in out if r["condition"] == c) for c in ("A", "B"))
    gain = b["accuracy"] - a["accuracy"]
    passed = gain >= PASS_POINTS or (abs(gain) < 1e-9 and b["too_broad"] < a["too_broad"])
    out.append(
        {
            "row": "verdict",
            "condition": "B vs A",
            "accuracy": round(gain, 4),
            "too_broad": round(b["too_broad"] - a["too_broad"], 4),
            "verdict": "pass" if passed else "fail",
            "note": f"pass needs B accuracy >= A + {PASS_POINTS:.2f}, or equal accuracy with fewer too-broad errors; "
            "A_informed is a sensitivity check only",
        }
    )
    return out


def run(s, items: list[dict]) -> list[dict]:
    jobs = [(written_rule, item, p, False) for item in items for p in PERSONAS]
    jobs += [(written_rule, item, p, True) for item in items for p in PERSONAS]
    jobs += [(card_rule, item) for item in items]
    with ThreadPoolExecutor(max_workers=12) as pool:
        return list(pool.map(lambda job: job[0](s, *job[1:]), jobs))


def write(path: Path, rows: list[dict], columns: list[str]) -> None:
    with path.open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=columns, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def main() -> None:
    from .app import create_app

    s = create_app().state.services
    eval_file = sys.argv[2] if len(sys.argv) > 2 else "scope_eval.json"
    items = json.loads((s.config.study_dir / eval_file).read_text())["memories"]
    rows = run(s, items)
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "scope_sim_results.csv")
    write(out.with_name("scope_sim_rules.csv"), rows, RULE_COLUMNS)
    summary = summarise(rows)
    write(out, summary, RESULT_COLUMNS)
    for r in summary:
        print({k: v for k, v in r.items() if v not in ("", None)}, file=sys.stderr)


if __name__ == "__main__":
    main()
