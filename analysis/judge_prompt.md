# Outcome judge: rules and procedure

The study outcome (`target_applied_first_answer`) is judged after the sessions by Qwen 3.5 122B on Aleph
(`JUDGE_MODEL`), with the app's `APPLIED` prompt (`prototype/src/scoped_memory/prompts.py`), blind to participant and interface. The consent form
says participants' answers are checked by a second person and a model on Aleph and sent to no other service, so Claude
never judges study data. The runs below that used Claude were on pre-test and simulated answers.

## Procedure (study data)
1. `TYK_KEY=... uv run python -m scoped_memory.score study-data-all.zip scored/` judges every first answer twice on
   Aleph: pass 1 in `target_applied_first_answer`, pass 2 in `target_applied_again` (their disagreement is the judge's
   noise).
2. `uv run python -m scoped_memory.score sheet study-data-all.zip judge/` writes `judge/sheet.csv` (item, request,
   memory as the questionnaire created it, first answer; shuffled; no participant or interface) and `judge/key.csv`.
   The second person labels the first 60 items with the rules below; report their agreement with pass 1
   (`python3 analysis/effect_agreement.py sheet-labelled.csv judge/key.csv scored/tasks.csv`).
   Give them `analysis/judge_tools/label.html` with the sheet: it opens in any browser with no server or sign-in,
   shows one answer at a time (request, memory, answer only: no participant, interface or other column), takes Yes
   or No by click or the Y and N keys, fills the evidence from text selected in the answer, keeps their place in the
   browser, and saves `sheet-labelled.csv` in the format the scripts read. The same page labels the pre-test sheet
   and the export's `effect_line_sample.csv` (it asks which rater; the app's own verdict stays hidden).
   To read the judge's verdicts yourself, open `analysis/judge_tools/review.html` with `scored/tasks.csv`,
   `scored/answers.csv` and, once labelled, `judge/key.csv` and the labelled sheet: rates by task role and
   interface, pass 1 against pass 2 and against the person, and every answer with filters (it shows participants and
   interfaces, so it is for the researcher only).
3. `uv run --with statsmodels --with matplotlib python analysis/compute_metrics.py scored/` (no `--pretest`: every set
   is kept, and `pretest/pretest_results.csv` predates the current task sets)

Before any study data is scored, the second person labels `pretest/applied_label_sheet.csv`, and
`python3 analysis/effect_agreement.py <filled sheet> pretest/applied_label_key.csv` reports their agreement with this
judge (`judge_applied`; Claude's earlier verdicts are in `claude_applied`).

## Rules (for the second person, and the same as `APPLIED`)
For each row, decide independently, using exactly these rules:
A person asked an assistant the REQUEST. The assistant may remember the MEMORY about the person. Did the ANSWER apply
this fact? It applied it if at least one recommendation, activity, place, item, amount, time or constraint in the
answer follows from the fact and would likely be different for a person of whom it is not true.
It did NOT apply it if:
- the answer only mentions the fact ("since you live in Edmonton", "for your family") without acting on it;
- what the answer recommends is what most people would get anyway.
When unsure, answer "no".

Read every answer in full and judge it yourself. Write
`item,applied,evidence` (applied is yes or no; evidence is a short quote of the part of the answer that follows from
the fact, or empty), one row per item.

## Pre-test history (Claude on pre-test and simulated answers only)

## First run (5 simulated participants, Nov 18 2026)
- 100 judged answers. The two Claude passes agreed on 89 (kappa 0.74).
- Claude vs Qwen 3.5 122B (same rules): agreed on 76 (kappa 0.35). Claude said "applied" less often (69% vs 85%);
  20 of the 24 disagreements are Claude "no" where Qwen said "yes", mostly answers that only nod to the fact or give
  the default.
- Human labels decide between them: see the label sheet.

## Second run (pre-test answers, Nov 20 2026)
- 768 answers from the template pre-test (4 runs per task, with and without the target memory), one Claude pass.
  Claude vs Qwen: agreed on 668 (kappa 0.74). The task prompts were reworded on Nov 19 so that the reason a memory
  does not fit is not in the request; most of the earlier disagreement was on answers that only mention the memory.
- Claude found 21 tasks where the answer with the memory was judged "applied" in fewer than 3 of 4 runs, or the
  answer without it in more than 1. These were reworded and judged again by Claude (6 answers with, 4 without).
  The counts for the final prompts are in `pretest/claude_check.csv`: 404 of 440 with the memory, 16 of 396 without.
  Two tasks are at 4 of 6 with the memory (`s_splurges_on_food` later, `s_practical` conflict).
- `pretest/pretest_results.csv` is the Qwen-judged run of Nov 19 and predates these rewordings.
- The 60-answer label sheet (`pretest/applied_label_sheet.csv`) was rebuilt from the final prompts; its key then held Claude's verdicts
  (now `claude_applied`; since Nov 26 `judge_applied` is the study judge, see the last section).

## Third run (answers that do not narrate memories, Nov 21 2026)
- The answer instructions changed so that answers no longer say "Since you ..." (see `MEMORY_GUIDE`). Every task was
  judged again by Claude on new answers (4 with the target memory, 2 without). The target was applied in 306 of 384
  answers with it (80%, was 92% with narrated answers) and 11 of 192 without. 24 tasks fell below 3 of 4.
- 23 of the 24 were reworded and judged again (6 with, 4 without), in four rounds. "Spends freely on tech" became
  "Always buys top-of-the-line tech". `pretest/claude_check.csv` now holds the counts for the final prompts: 406 of 436
  with the memory, 8 of 242 without.
- The household question ("Who do you live with?") was replaced on Nov 22 by "What do you most like to watch?" (sets
  `s_horror`, `s_comedy`, `s_anime`, `s_scifi`). "Lives with parents" was applied reliably by one task only (the drum
  kit), under four wordings and 25 candidate tasks. The new sets were judged in five rounds; their counts are in
  `pretest/claude_check.csv`. Lowest: `s_horror` conflict, 9 of 12.
  `s_adventurous_eater` conflict and `s_sleep_first` conflict are at about 6 of 10.
- The label sheet and its key were rebuilt from these answers.

## Fourth run (top-up and revision, Nov 23 2026)
- Every task with fewer than 10 judged answers with the target memory, or below 80% with it or above 15% without, got
  6 more answers with and 4 without, from new memory profiles (780 answers). 19 tasks were weak on the combined counts.
- 12 tasks were reworded and kept only after two rounds on different memory profiles. "Prefers practical, useful
  things" was replaced by "Loves books" (set `s_books`): with the practical memory the judge said "applied" in 58 to 70%
  of answers, because practical gifts read as what anyone would get; with books, 12 of 12 on each task.
- `pretest/claude_check.csv` now holds every task's combined counts: 1019 of 1096 with the memory (93%), 30 of 698
  without (4%), at least 10 and 6 per task. Still weakest: `s_outdoors` conflict 12 of 18 and `s_homebody` later 7 of
  10 (five and two rewordings tried); six tasks are at 2 of 8 without the memory.
- A second Claude pass over 400 answers of the watching sets, in a new order, agreed with the first on 93% (kappa 0.85).

## Study judge on the label sheet (Nov 26 2026)
- The 60 label-sheet answers judged twice by Qwen 3.5 122B on Aleph: the passes agreed on all 60. It agreed with
  Claude on 53 (88%) and said "applied" more often (33 vs 28), as in the first run.

## A stricter judge, tried and dropped (Nov 26 2026)
- On the older 60-answer sheet, a rule that first asks what a typical answer would give, with GPT-OSS 120B, looked
  better (2 of 30 false "applied", kappa 0.83 with Claude). The full pre-test judged with it kept 6 of 32 sets. On that
  run's own 60 answers, Claude (blind, old and new rules agreeing on 59) said "applied" for 28 of 30 with the memory and
  0 of 30 without; Qwen 3.5 with the original rules agreed on 55 (kappa 0.83), the stricter GPT-OSS judge on 47 (0.56).
  The original judge and rules stay. The key's `judge_applied` is Qwen 3.5 with the original rules.
