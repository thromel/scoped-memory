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

"Applied" is the outcome judge's verdict on one answer (rules in `judge_prompt.md`). Every first answer is judged, also
when a rule or a removal kept the target out of the prompt, so both interfaces' answers face the same judge errors.

## Judge
- Qwen 3.5 122B on Aleph, with the app's `APPLIED` rules (`prototype/src/scoped_memory/score.py`). It sees the request,
  the memory as the questionnaire created it, and the first answer; not the participant or the interface. As the
  consent form says, participants' answers go to no other service: Claude judged pre-test and simulated answers only.
- Two calls per answer. Pass 1 is the outcome. Pass 2 is used only to report the judge's noise (agreement, Cohen's
  kappa) and for a sensitivity analysis that uses pass 2 instead. Disagreements are not adjudicated.
- Validity check, before any study data is scored: the second person labels the 60 answers in
  `pretest/applied_label_sheet.csv` blind; `effect_agreement.py` reports their agreement and kappa with the judge
  (`judge_applied` in the key). If kappa is below 0.6, the judge rules are revised and re-checked first.
- Check on the study data: `score.py sheet` writes a shuffled sheet with no participant or interface (the sheet the
  consent form describes). The second person labels its first 60 items; report their agreement and kappa with the judge.
- Pre-study check of this judge (Nov 26, the 60 label-sheet answers): its two passes agreed on all 60; it agreed with
  Claude on 53 (88%) and said "applied" more often (33 vs 28).
- Pre-study check (Nov 20, 768 pre-test answers): Claude and Qwen 3.5 122B agreed on 87% (kappa 0.74). On the final
  task prompts and answer instructions (Nov 23, `pretest/claude_check.csv`, at least 10 answers with and 6 without the
  target memory per task), Claude said "applied" for 93% of answers written with the target memory (1019 of 1096) and
  4% of answers written without it (30 of 698). Two independent Claude passes over the same 400 answers agreed on 93%
  (kappa 0.85).

## Primary analysis
Mixed-effects logistic regression on `set_success`: fixed effects interface and period; random intercepts
participant and task set. Report the odds ratio for Scoped Memory with its 95% interval; it is fitted by variational
Bayes (statsmodels), whose interval is approximate and likely too narrow, so it is labelled as such. Alongside it, and
not dependent on that fit: the per-participant difference in success rate (Scoped Memory minus Memory List) with a 95%
bootstrap interval and a sign-flip permutation test (exact up to 20 participants, 100,000 random sign patterns above).
Two-sided, alpha 0.05. Run by `compute_metrics.py`.

With the pilot's sample size, results are reported as estimates with intervals, not as tests of the hypothesis. Each
person has 4 sets per interface, so a person's success rate moves in steps of 0.25. The main study's sample size is
set from the pilot's per-participant differences before its data collection starts, and recorded here.

## Pre-specified sensitivity analyses
1. Without the participants who answered the pre-task comprehension check wrong on the first try (before the first
   interface's tasks: does the assistant know the situation; do chat replies carry over; do memory changes carry
   over, the one whose right answer is "yes"). It is asked before any task,
   so excluding on it does not bias the comparison (Kane, Velez and Barabas 2023). Until Nov 26 this analysis dropped
   sets whose end-of-interface label check disagreed with the design; that check comes after the tasks, and without the
   situation on screen it tested recall.
2. With judge pass 2 as the outcome.
3. With the app's comparison step (`target_effect_first_answer`) as the outcome.

## Secondary measures (descriptive, no tests)
- Repair channel on conflict tasks: `memory_repair` (edited, removed or gave a rule to a memory), `chat_only_repair`
  (only replied in the chat; the primary outcome cannot see these repairs).
- `fix_on_target`: share of memory changes on conflict tasks made to the target memory.
- Memory decisions at the end of each interface (removed share; kept with rules).
- Comfort (3 items, with Cronbach's alpha), willingness to leave memory on, NASA-TLX, fit ratings, time per task.
- Preference and its reason.
- Label check after the second interface, for both (situation shown): agreement with the design, descriptive only.
  It is not shown after the first interface, where it would reveal the design before period 2.
- `set_success` by counterbalancing cell, by task set, and by period and interface (the model's period term is
  additive; period 1 alone is a between-subjects comparison without carry-over).
- Waits per interface: time to the first answer (`answer_ms_first`) and until the memory controls appear
  (`controls_ms_first`). Scoped Memory matches rules before answering; Memory List's list appears after every check.
- Everything above split by `answered_as` (as themselves or an invented person): comfort and willingness mean less
  for an invented person.

## Exclusions
- A participant is excluded only if they did not finish both interfaces, or withdrew.
- A set is left out for a participant if a first answer is missing (server error) for its later or should-apply task.
- No set is excluded for its content after data collection starts; the task sets are fixed by the pre-test.

## Known limits (to report)
- The interfaces differ in several ways at once; a difference cannot be attributed to one feature.
- Repairs made in the chat do not carry to later tasks in either interface, by design (unlike products that save
  memories from chat). The tutorial says so, and the pre-task check asks it.
- The model server is not deterministic; the outcome is judged on one sampled answer per task.
- Rule suggestions may steer which rule a participant saves. They are worded from the request, which the rule matcher
  can see; an edit in Memory List is worded by the participant, often about the hidden situation, which no model can
  see. Report how many saved rules were suggested ones as written.
- The answer instructions (`MEMORY_GUIDE`, and "do not ask follow-up questions") make every relevant memory a
  requirement, so that the planted conflicts happen. They apply in both interfaces, but they work against conditions
  written into a memory's text, which is Memory List's only repair; a rule acts before the model and is not affected.
  Prompt check (Nov 26, `prototype/data/prompt-tests/prompt_condition_test.csv`, not in Git: built from the researcher's own pilot memories: 2 memories, 3 versions of each, 4 requests, 10 answers,
  Qwen 3.5 122B answering, judged on Aleph): with a neutral "use a fact only when it applies" guide or an added condition sentence, text edits
  were not more reliable. A condition the request only implies ("our anniversary" for "not for my partner") failed in
  6 to 9 of 10 answers under every guide; an edit that worked also dropped the memory where it should still apply
  (1 to 2 of 10 kept). The added sentence also weakened the planted conflict (9 to 6 of 10), so the guide is unchanged.
- Memories are locked during each task until its first answer arrives (both interfaces): changed after reading the
  situation but before sending, the first answer would measure reading the card, not whether an earlier fix carried
  over. Fixes made in a task apply from the next answer, as before.
- Memory List lists the memories an answer used in memory-list order, but which memories count as "used" comes from
  the same checks that power Scoped Memory's highlights. Products do not document how they pick sources.
- Each topic sits in the same task position for everyone (spending or food is always set 1); position and topic
  cannot be separated, though both interfaces get both halves across cells.
- The prompt check's result depends on the answering model. With GPT-OSS 120B on Aleph answering
  (`prototype/data/prompt-tests/prompt_condition_test_gptoss.csv`), clean conditional edits mostly worked (sci-fi 0 of 10 misapplied,
  quiet 1 of 10) and kept the memory where it should help (9 to 10 of 10); a long instruction-like edit still failed.
  With Qwen they mostly failed. So "text edits fail" is a property of the model as much as of the interface, and the
  choice of answering model decides how strong the baseline is.
- Answers sometimes use memories unrelated to the request (a gift idea in a novel suggestion). Only the target memory
  is scored; such uses are noise the same in both interfaces.

## Deviations
None.
