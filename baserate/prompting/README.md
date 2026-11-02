# Does better prompting fix misapplied memories?

Implements the task spec of Nov 2, 2026: three instruction conditions, 39 requests, 3 answers with
and 3 without memory per request, and one judge call each.

| Condition | Instruction |
|---|---|
| `plain` | Answer directly, no questions (how products behave) |
| `careful` | Use a memory only if it clearly fits; ask one short question if unsure |
| `careful_self` | `careful`, plus: apply the user's own facts only to requests about the user |

## Run (from this folder)
```
python3 test_prompts.py                                                   # prompts match the spec word for word
python3 run.py --mock --out out-mock/prompting-results.json               # pipeline test, no calls
TYK_KEY=$(security find-generic-password -a TYK_KEY -w) python3 run.py    # full run, about 820 calls
python3 analyze.py                                                        # report.md + blind labelling sheet
```
Every call is cached in `cache/` by condition, persona, request, with/without and answer number,
so a stopped run resumes without regenerating anything. Results are saved after every request.

## Judge check (before reporting any number)
1. Open `out/hand_label.csv` (30 influences across conditions, without the judge's labels or the
   condition) and `out/hand_label_answers.md` (the answers for each row).
2. Fill in `your_verdict` (appropriate, outdated, wrong_situation, unclear) and `your_severity`
   (made_worse, no_real_effect, helped).
3. Run `python3 analyze.py --agreement`. If Cohen's kappa is below 0.6, fix the judge prompt in
   `run.py`, delete the cached judge calls, and rerun.

## Files
| File | What it is |
|---|---|
| `run.py` | The run: prompts (verbatim from the spec), cached calls to Aleph, one record per request |
| `analyze.py` | Metrics with 95% Wilson intervals, decision rule, validity checks, judge check |
| `test_prompts.py` | Checks the prompts against text typed from the spec |
| `personas.json` | The spec's personas: the `personas` block of `memory-baserate-results.json` |
| `out/` | `prompting-results.json` (117 records), `report.md`, labelling files (not committed) |

## Deviations from the spec
- **Models.** Aleph has no Claude models. Assistant: Qwen 3.5 122B (`qwen35-122b`); judge:
  GPT-OSS 120B (`gpt-oss-120b`). The judge is still a different model from the assistant.
- **Judge output limit 3,000 tokens** (spec: 1,200). GPT-OSS counts its hidden reasoning toward
  the limit; test judge calls used 870-1,140 tokens, so 1,200 would cut off verdicts. The visible
  JSON is about 300 tokens either way.
- **Reasoning effort `low`** for both models, the Aleph setting the prototype uses.
