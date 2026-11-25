# Analysis plan

Status: DRAFT, written Nov 20 2026 before any participant data. To freeze it, replace this line with the date and
commit; after that, any change is listed under "Deviations" at the end.

## Design
Within-subjects, two interfaces (Memory List, Scoped Memory), 8 task sets per participant (4 per interface), three
tasks per set (conflict, later, should-apply). Four counterbalancing cells: which interface comes first x which half of
the sets goes with it.

## Primary outcome
`set_success`, per participant x interface x set: the first answer of the later task did NOT apply the target memory
AND the first answer of the should-apply task did. Its two parts are reported separately: `later_effect` (RQ1) and
`help_kept` (RQ2).

"Applied" is the outcome judge's verdict on one answer (rules in `judge_prompt.md`). A target memory that a rule or a
removal kept out of the prompt counts as not applied without judging.

## Judge
- Claude (Opus 5.5), blind to participant and interface, two independent passes over shuffled sheets.
- Pass 1 is the outcome. Pass 2 is used only to report the judge's noise (agreement, Cohen's kappa) and for a
  sensitivity analysis that uses pass 2 instead. Disagreements are not adjudicated.
- Validity check: a human labels the 60 answers in `pretest/applied_label_sheet.csv` blind; report agreement and kappa
  of the human with Claude. If kappa is below 0.6, the judge rules are revised and re-checked before any study data is
  scored.
- Pre-study check (Nov 20, 768 pre-test answers): Claude and Qwen 3.5 122B agreed on 87% (kappa 0.74). On the final
  task prompts and answer instructions (Nov 23, `pretest/claude_check.csv`, at least 10 answers with and 6 without the
  target memory per task), Claude said "applied" for 93% of answers written with the target memory (1019 of 1096) and
  4% of answers written without it (30 of 698). Two independent Claude passes over the same 400 answers agreed on 93%
  (kappa 0.85).

## Primary analysis
Mixed-effects logistic regression on `set_success`: fixed effects interface and period; random intercepts
participant and task set. Report the odds ratio for Scoped Memory with its 95% interval. Alongside it: the
per-participant difference in success rate (Scoped Memory minus Memory List) with a 95% bootstrap interval and an
exact sign-flip permutation test. Two-sided, alpha 0.05. Run by `compute_metrics.py`.

With the pilot's sample size, results are reported as estimates with intervals, not as tests of the hypothesis.

## Pre-specified sensitivity analyses
1. Without the sets where the participant's label-check answer disagrees with the design.
2. With judge pass 2 as the outcome.
3. With the app's comparison step (`target_effect_first_answer`) as the outcome.

## Secondary measures (descriptive, no tests)
- Repair channel on conflict tasks: `memory_repair` (edited, removed or gave a rule to a memory), `chat_only_repair`
  (only replied in the chat; the primary outcome cannot see these repairs).
- `fix_on_target`: share of memory changes on conflict tasks made to the target memory.
- Memory decisions at the end of each interface (removed share; kept with rules).
- Comfort (3 items, with Cronbach's alpha), willingness to leave memory on, NASA-TLX, fit ratings, time per task.
- Preference and its reason.
- `set_success` by counterbalancing cell and by task set.

## Exclusions
- A participant is excluded only if they did not finish both interfaces, or withdrew.
- A set is left out for a participant if a first answer is missing (server error) for its later or should-apply task.
- No set is excluded for its content after data collection starts; the task sets are fixed by the pre-test.

## Known limits (to report)
- The interfaces differ in several ways at once; a difference cannot be attributed to one feature.
- Repairs made in the chat do not carry to later tasks in either interface, by design.
- The model server is not deterministic; the outcome is judged on one sampled answer per task.
- Rule suggestions may steer which rule a participant saves.

## Deviations
None.
