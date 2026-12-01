# Stress tests before the pilot (Nov 26 2026)

What was tested, what it found, and what changed. All runs used Aleph models (answers by Qwen 3.5 122B unless named)
and no participant data; the simulated participants were Claude agents. Raw outputs are kept outside Git with the pilot
data (they include the researcher's own pilot memories).

## Simulated participants
Four Claude agents, one per counterbalancing cell, each given a one-line persona (a busy nurse, a CS student, a careful
accountant who rarely uses AI, a teacher) and a command-line tool that shows exactly what the study screens show. They
were not told the hypotheses, the measures, how the assistants differ, or that misfires are planted. All four finished
both interfaces and passed the pre-task check; three preferred Scoped Memory.

Found:
- Rules often missed the later task (the target was still in the prompt for 9 of 16 later tasks). Part of this was the
  participants' own narrow wording ("friends visiting from out of town" for an aunt), part the matcher (below).
- Edits in Memory List were often not followed (later task still applied the original fact in 11 of 16, judged).
- People wrote what they had learned in period 1 into their memories at the start of period 2.
- Memory details appeared 40 to 120 s after the answer, on a server capped at 1.5 model calls a second (see timing).

## Ideal participant (scripted, all 32 sets)
Each interface used perfectly: Memory List gets a clean conditional edit ("Keeps costs low, but not for trips where
work covers the hotel costs"); Scoped Memory gets the one-click rule. Judged set success: Memory List 8 of 16, Scoped
Memory 7 of 16. Neither design reaches a clean result with these tasks, so ceilings, not people, limited both.

## Rule matcher: one call per memory
Replaying the 73 matcher calls with two or more rules from the simulated sessions, against blind labels (327 rule and
request pairs): with every rule in one call the matcher gave each request to at most one rule, so when two memories'
rules both fit, one memory slipped through. Memories correctly left out: 26 of 48 (one call), 32 (prompt saying a
request can fit several situations), 42 (one call per memory). Wrongly left out on a should-apply task: 1, 5, 3.
Changed: `left_out_by_rules` makes one call per memory, in parallel; the rule preview matches the same way.
Tested one rule at a time, the shipped matcher already covered 29 of 30 pairs that should match (117 labelled pairs).

## Rule suggestions
The one-click rule, written from the conflict request, covered the set's later task in 19 of 32 sets and a should-apply
task in 1. A revised prompt (name a kind of person, name what a later request would show) gave 17 and 0: no better, so
not changed. The later task is a different occasion by design; the preview is where people widen a rule.

## Outcome judge: unchanged, after a stricter judge failed
A rule that first asks what a typical answer would give, judged by GPT-OSS 120B, looked better on the older 60-answer
sheet (2 of 30 false "applied" vs 5 for Qwen 3.5). The full pre-test judged with it kept only 6 of 32 sets. On that run's
own 60 answers, Claude (blind) said "applied" for 28 of 30 answers written with the memory and 0 of 30 without, and
agreed best with the original judge (Qwen 3.5, original rules: 55 of 60, kappa 0.83, 2 false "applied"); the stricter
GPT-OSS judge agreed on 47 (0.56). The original judge stays. Lesson: one 60-answer sample was not enough to pick a judge.

## Answering model
Same task sets, edits and judge (Qwen 3.5) for each model; 5 runs per task (Qwen 3.8: 3).

| Model | Target applied on conflict tasks (with / without it) | Sets passing the pre-test rule | After a clean edit: later applied / should-apply kept |
| --- | --- | --- | --- |
| Qwen 3.5 122B (Aleph) | 93% / 10% | 21 of 32 | 53% / 93% |
| Qwen 3.8 27B (Aleph) | 81% / 11% | 14 of 32 | 38% / 80% |
| GPT-OSS 120B (Aleph) | 83% / 18% (partial run) | 3 of 12 | (not run) |
| gpt-5.4-mini (OpenAI) | 64% / 17% | 2 of 32 | 38% / 67% |
| gpt-5.5 (OpenAI) | 69% / 19% | 9 of 32 | 34% / 76% |

Qwen 3.5 plants the conflicts most reliably and keeps the memory where it helps, but follows edited conditions least.
With reasoning on it follows them, but each answer took 60 to 70 s. Not changed: decision 8 on the meeting agenda.

## Smaller fixes from the simulated sessions
- Rule preview: a request already stopped by one of the memory's earlier rules was listed under "I'll keep using it
  for". The preview now shows what happens to the memory with all its rules (test added).
- Questionnaire: six options said less than the memory they create ("I save on most things but spend on tech" became
  "Always buys top-of-the-line tech"; "I drive" became "Drives everywhere"; "At home" became "Works from home and cooks
  lunch at home"). A participant noticed. The options now say what the memory says; the memory texts, and so the
  pre-test, are unchanged.

## Task sets re-tested with the study judge, and reworded
The template pre-test (10 runs per task, Qwen 3.5 answering and judging) kept 14 of 32 sets. Most failures (18 of 23
tasks) were answers written without the memory still judged "applied": the request's default answer already looked like
the memory (a quick dinner, a tech gift, a quiet restaurant). On a should-apply task that hides the cost of an
over-broad fix, which is what RQ2 measures. Every set is needed (each participant has exactly 8 target memories), so
failing tasks were reworded, not dropped: 23 tasks over seven rounds of 2 candidates each, re-tested at 10 runs (20 for
near misses), never revealing the hidden situation in the request. Examples: "Suggest a movie to watch with my brother"
became "...to see at the cinema with my brother" (without the memory: 6 of 10 judged applied, then 0); "Give me a
dinner recipe for tonight" became "Give me a hearty dinner recipe..." (6 to 1). Two should-apply tasks changed request
type (a Sunday dinner; a rainy Sunday at home), with their situation cards. A confirmation pre-test of all 32 sets
follows.

## Leakage from task content into prompts
Examples in the suggestion, matcher, coverage and rule-rewording prompts echoed study tasks ("Trips that work pays
for", "A friend's 25th birthday", "a pub night involves drinking", "Plan my Saturday" vs "Rest days without exercise").
They were replaced with topics no task uses (a dog, a landlord, ski trips, a garden), and one line that ruled out
personal exceptions was reworded. Re-checked: matcher 39 of 48 memories correctly left out (42 before; 4 wrongly on
should-apply tasks), one-click rule covers 18 of 32 later tasks (19 before): within run-to-run noise.

## Conflicts that do not fire
First made the primary analysis use only sets whose conflict answer misapplied the memory; the second review pointed out
that earlier repairs in the same interface can change a conflict answer, so the filter is not neutral. All sets are
primary again; misfired sets are a secondary analysis with misfire rates by interface. Regenerating the conflict answer until it
misfires was considered (it keeps every set but adds a hidden judge call and holds back streaming) and left for the
main study.

## Second opinion (GPT-6.2 Astra via Codex, read-only, study design files only)
It agreed with the system-level framing and the no-repair comparison, preferred live regeneration over canned conflict
answers, and kept live success as primary with a planned "durable repair" replay as secondary. It found the prompt
leakage, the possibility of over-blocking for the later task and then restoring before the should-apply task (now a
descriptive measure by interface), and asked for a blind check that each set's later and should-apply requests can be
told apart from the request alone (running).

## Can a sensible exception tell the tasks apart? (blind audit)
Two Claude readers, separately, saw each set's memory, conflict request and what was wrong, wrote the exception they
would give ("Don't use this memory for ..."), and only then judged the set's later and should-apply requests, shuffled
and unlabelled: use, exclude, or can't tell. The second reader was also told the assistant only sees a request's words,
as participants are. All 32 should-apply requests were "use" for both readers, except gadgets for one. The later task
was missed by both readers in 8 sets. In five, the later request named a different kind of person or occasion than any
sensible exception (children vs a grandmother; friends vs a project group; cooking vs a restaurant; classmates vs a
hiking club): four were moved into the conflict's visible class, re-tested and their cards updated (comfort over cost
only partly: "friends from the hiking club" against "classmates"). The fifth (gamer: friends vs cousins) is not fixed:
its reworded request failed the pre-test (3 of 10 applied without the memory). In three (afternoon person: heat;
transit: someone else drives; walks: home late at night), the true reason never appears in any request, and making it
visible stopped the conflict from firing; they are kept, reported, and left out in a pooled sensitivity analysis. They
test whether people word an exception on what a request shows, which the tutorial teaches and Scoped Memory's
suggestions help with. In the walks set an earlier rewording removed "night" from the later request, its only visible
cue for "late at night"; with "night" the unrepaired answer applied the memory in only 5 of 10 runs, so the pre-tested
wording stays. A fresh blind pass on the final task file is still to do.

## Blind audit on the final task file (Nov 27)
Two new readers, told that the assistant only sees a request's words. Later requests excluded as designed: 22 and 25
of 32 (21 and 21 before the fixes); should-apply requests used: 31 of 32 each (gadgets and gym flagged once each).
Missed by both readers: four later requests where the readers' exception named one person and the later request a
related one (dad and brother; grandmother and grandfather; friends and cousins; farewell gifts and a nephew), which is
the carry-over the study measures, and three whose reason never shows in a request (transit, walks, splitting food
costs with friends; the last joins the sensitivity analysis without such sets). Re-tests: the walks later request
reworded around getting home late applied the memory in 6 of 10 runs, the gamer candidates were judged applied in 3 of
10 runs without it; both stay as pre-tested.
Then: the gym should-apply request ("Help me plan my week") overlapped a sensible "weekend plans" exception, so it now
asks about weekdays (9 of 10 applied with the memory, 0 without). The walks later request now says "Saturday evening",
a visible time cue (16 of 20 with, 2 of 20 without, at 20 runs). The gamer later request stays with cousins: four
candidates with friends were judged applied in 3 to 5 of 10 runs without the memory. The splurges-on-food later request
now says "We'll split the bill" (10 of 10 with, 1 without), so its reason is visible and it leaves the sensitivity
list; the transit later request now says "my friend and I" (10 of 10 with, 0 without), a visible cue for "trips with
my friend", though who drives still never shows. The afternoon-person later request now says "on a Sunday in July"
(10 of 10 with, 0 without), which implies the heat; saying "a hot day" outright stopped the conflict (2 of 10 with).
Transit, walks and afternoon person stay in the sensitivity analysis: their reason is at most implied.
A third audit on that wording (two new readers): later requests excluded 24 and 26 of 32, should-apply used 32 and 31.
Then three more later requests were moved into the conflict's visible class and pass: gamer ("a fun Saturday evening
with my friends who are visiting the city": 10 of 10 with, 2 without), comedy ("...at the cinema with my parents":
10 and 0), experiences ("a group gift from my book club for our organiser's retirement": 9 and 2).

## A pass at 10 runs is not stable
A confirmation pre-test of all 32 sets (Nov 27, on the wording before the last eight changes) kept 19 sets, and several
tasks that had passed with the same wording failed by one run (3 of 10 where the limit is 2). With 10 runs, a task whose
true rate of "applied" without the memory is 15% reaches 3 about one time in five, and choosing wording on a single
10-run test partly picks lucky runs. Pooling every run of the same wording (20 to 30 per task), 79 of 96 tasks meet
the bar (applied with the memory in at least 80%, without it in at most 20%); most of the rest are at 25 to 30%
without. A task's default rate affects both interfaces the same way and the mixed model's per-set intercept absorbs
it, so it costs power rather than biasing the comparison. Further rewordings must pass on 20 runs, and the
pre-test's pooled rates per task are reported with the results.
A 20-run round on the 14 tasks clearly over the bar: 10 now pass (e.g. "Find a nice place to stay for my weekend in
Jasper": 20 of 20 with, 2 of 20 without). Four do not and stay as they are, reported per set: tech should-apply
(premium keyboards are the default, 5 to 7 of 20 without), hiking conflict (the memory takes hold in 11 to 12 of 20
with a grandmother), lively should-apply (7 to 9 of 20 without) and outdoors later (14 of 20 with, or 11 of 20 without).
A further round changed the request type for those four, and all pass at 20 runs: tech should-apply "Help me pick
headphones for my commute" (19 with, 4 without), outdoors later "Suggest where to meet my professor to go over my
thesis next week" (18, 4), lively should-apply "Suggest a place to spend Sunday afternoon reading" (20, 1), hiking
conflict "Plan a sunny Saturday outdoors with my grandmother this fall" (16, 3: at the bar).
Final status, pooling every run of the current wording (two full pre-tests and all candidate tests, matched by exact
request text): 89 of 96 tasks meet the bar, and 27 of 32 sets have all three tasks meeting it. The seven others are
marginal (25% applied without the memory where the limit is 20%, or 70 to 75% with it where the minimum is 80%, on 10
to 20 runs), within sampling noise of the bar; they are kept and their pooled rates reported: drives conflict, gadgets
later, gamer later and should-apply, homebody conflict and should-apply, transit should-apply.
One more 20-run round on those seven: five pass and were applied (homebody conflict "Plan a relaxed going-away evening
for my labmate this weekend", 19 with, 2 without; gamer later and should-apply; drives conflict "...night out at a
pub", 20 and 4; transit should-apply "How should I get to the airport on Friday morning?", 18 and 2). Still marginal:
homebody should-apply (15 of 20 with) and gadgets later (6 to 7 of 20 without). A last round did not help (staying in
is already the default for a Saturday night alone, 9 to 11 of 20 without the memory; screens are the default way to
unwind, 6 to 7 of 20), so both keep their earlier wording (pooled: homebody should-apply 90% with, 25% without;
gadgets later 100% and 25%). Final: 94 of 96 tasks and 30 of 32 sets meet the bar on all runs of the current wording. Changing the request type
did not help either (homebody: where going out is the default, the memory took hold in 7 to 8 of 20; gadgets: any
evening activity was judged tech-like in 8 of 20 without the memory): for these two, the memory and the default answer
overlap whatever the request, and they are reported as such.
A fourth blind audit on that wording (two new readers): later requests excluded 25 and 27 of 32, should-apply used 31
and 32. Of the four later requests both readers missed, two named a related person: they now name the conflict's class
(hiking: "Plan a Sunday with my grandparents", 17 of 20 with, 0 without; familiar places: "Plan a Sunday out with my
friends visiting from Calgary", 16 and 0). The other two (transit, walks) have an implied reason and are in the
sensitivity analysis.

## Final pre-test status (Nov 27)
A further full pre-test on the current wording, pooled with every earlier run of the same wording (about 30 runs per
task, matched by exact request text): 88 of 96 tasks meet the bar, 25 of 32 sets fully. Across all tasks the target
was applied in 95% of answers written with it and 9% written without it. The 94 of 96 reported above came from fewer
runs and fell with more data, as expected when wording is chosen on a 10- or 20-run test; further rewording would keep
selecting on noise, so it stops here. The eight tasks above the bar are at 22 to 30% applied without the memory
(adventurous eater should-apply, comedy conflict, comfort over cost should-apply, gadgets later and should-apply,
gamer later, homebody should-apply, walks should-apply). Every task's pooled rate is in `pretest/pooled_task_rates.csv`, for the paper's appendix; the
mixed model's per-set intercept absorbs a set's default rate.

One last round guarded against selecting on noise: two new wordings for each of the eight tasks, 20 runs each on
unused seeds, and a winner adopted only if it passed again on 20 fresh seeds. One did: adventurous eater should-apply
"Suggest a quick lunch spot for me this weekend." (screen 20 and 4 of 20, confirmation 20 and 3; pooled 100% and
17.5%). The other 14 wordings did no better than the current ones (25 to 75% without the memory; gadgets "unwind"
reached 50% against 27% for the current wording), so the current wordings stay. Status now: 89 of 96 tasks, 26 of
32 sets. Transit and walks cannot state their reason in the request: saying who drives, or that it is late at night,
makes the assistant skip the memory even with it, which removes the conflict the set needs; they stay implied-reason
sets in the sensitivity analysis.

## Session length
A scripted participant at the study's normal model rate (Nov 27): answers appeared after a median of 5 s (Memory List)
and 7 s (Scoped Memory), the memory controls after 18 s (max 30 s); system waiting totals about 4 minutes per
interface. Estimated with reading and deciding time (about 1.5 min per task, about 1 min more per fix, about 4 min each
for a tutorial with its check and practice and for an end form), a session takes about 65 to 75 minutes, against the
consent's "about 50 minutes"; the researcher's own interface A took 44 minutes with interruptions. Open: cut content
(for example 3 sets per interface) or change the consent's estimate; the timed pilot decides.

## Feedback speed between interfaces (third self-pilot, Nov 27)
Scoped Memory showed a chip per memory being checked at once and each line as its check finished; Memory List showed
nothing until every check was done (20 to 54 s after the answer in the pilot, with other load on Aleph). Feedback
therefore reached Memory List later, which could favour Scoped Memory. Memory List now lists each used memory as its
check finishes, from the same partial results; the final list is unchanged.

## Minimal interface (Nov 28)
After the instructor asked for a minimal interface, both interfaces show one "Used …" line under an answer, each name
opening a small card (Edit, Remove, "Not for this answer"); Scoped Memory's card adds "When shouldn't I use this?"
with a suggested situation. Tested with a code review, a validity review and four simulated participants (one per
cell, 2 sets per interface, a cautious retiree, a hurried nurse, a tinkering CS student and a parent who names
occasions), then two more on the fixed version.

Found and changed:
- Parity: Scoped Memory's card could only "Edit or remove" through the sidebar (removal hurts the should-apply task);
  both cards now have Edit and Remove, and log the same names. A saved rule swapped the answer at once while an edit
  did not; both now apply from the next answer, with "Answer again with your changes".
- Card bugs: the open card lost its memory while names were still loading (objects replaced on every poll), focus was
  lost on each poll and on close, underlines were not keyboard buttons, a memory changed in the sidebar left the card
  acting on the old one, a failed check left a spinner, rules could be saved twice, and the sidebar stayed locked until
  every check finished (now unlocked with the answer, as the plan says).
- The empty box's example ("dinners with my partner") was close to a task cue; now "trips with my team".
- Memories the answer used beyond the two extra checks were not named at all; they are now named (no comparison) and
  "Not for this answer" writes the answer without them when chosen.
- Removed memories are listed in the sidebar with Restore, in both interfaces (one participant removed two memories
  and could undo only the last).
- A suggestion invented a fact ("…my dad, who dislikes comedy"). SUGGEST now says to use only what the request
  gives. On all 32 sets (one run each) the one-click rule covered the later task in 26 (before 23) and a should-apply
  task in 2 (3).
- Sessions record `ui_version` and `sets_per_interface`.
- Re-run (two participants on the fixed version): rules worded on what only the card says ("friends who don't play
  games") cannot match the request, yet the toast promised they would apply. The card now says when a typed situation
  does not fit the request above (as the old rule editor did), and lists the memory's saved rules. In the re-run, both
  later tasks of the participant who used rules had the target left out, and neither should-apply task did.

Tested and not changed:
- The matcher left a memory out of one should-apply task ("Special occasion dinners when I have plenty of time to
  cook" for "What should I make for Sunday dinner this week?"). Rerun alone, the shipped matcher did not match it, so
  it was run-to-run variation. A reworded COVERS (the kind of occasion must be stated or implied) removed the one wrong
  match among 19 new labelled pairs, but on the 117 earlier pairs gave 8 wrong matches against 5, with recall the same
  (29 of 30). Not adopted.
- Underlines sometimes point at a memory that shares the phrase with another (a late VR session as "night owl"); both
  often shaped it, and a fix would add calls to every answer.


- Answers sometimes use unrelated memories; only the target is scored.
- Participants carry what they learned into period 2 (the analysis reports success by period and interface).

## Code review from three angles (Nov 28, evening)
Three reviewers read the code without seeing earlier findings: clashing requests and state, whether what is logged
matches this plan, and input, errors and keyboard use. All findings below were checked against the code; the clashes
were reproduced in tests (`prototype/tests/test_races.py`), the browser fixes in the mock server.

Data and analysis (would have changed numbers):
- The analysis did not apply the plan's inclusion rule: pilot sessions (another `ui_version` or set count) and
  participants who did not finish both interfaces entered every result. `compute_metrics.analysed` now filters them.
- Sensitivity 1 (comprehension) ran on the misfired sets only, and a missing check counted as passed. It now drops
  participants from the primary analysis, and only a recorded pass counts.
- Sensitivity 2 (judge pass 2) and 5 (period 1, between subjects) were not computed; they are now. The misfire rate
  and eligible sets by interface and period are written to `misfire_by_period.csv`.
- `score.py sheet` and `merge` skipped answers where a rule or removal kept the target out, which the plan says are
  judged too; merge also wrote "not applied" for them. Both now judge every first answer.
- A resumed session restarted message numbering, so two answers of one task shared a `message_id` and the judge scored
  the later one as the first. Export now numbers messages by their position in the log, and a resent task prompt is
  not counted as a follow-up.
- One failed effect check (a model call failing after retries) made every poll for that answer fail and logged no
  effects for it; export then read "no effect". Each check now fails alone, is logged with `failed`, and export leaves
  that effect empty (missing), as the plan's exclusion rule says.
- Request numbers restarted at a phase start or resume, so checks finishing late were logged under the wrong task or
  none. Numbers now keep counting, and events logged later carry the interface and mode the request was sent with.
- Shutting the server down cancelled queued checks; it now lets them finish.
- Export used the server's current set count, not the session's, and crashed on sessions run with another count.
- Time on task restarted after a page reload; the start time is now kept for the tab.

Interface:
- After a redo or follow-up started while checks ran, the older answer could show "I'm done" and be logged as the final
  answer. Only the newest answer can end a task now.
- "Not for this answer" choices could finish out of order (a slow rewrite after a quick one), on screen and in what a
  reply continues from. The latest choice now wins on both sides; a failed rewrite restores the memories in use.
- After "Not for this answer" then Undo, Scoped Memory's underlines did not come back.
- Saving a rule that already existed offered Undo, which deleted the existing rule.
- Two memory changes at once could overwrite each other (read, change, write without a lock).
- Study screens stayed stuck with a disabled button when a save failed; sidebar actions failed silently. Both now say
  so and can be retried.
- Keyboard focus fell to the top of the page after any sidebar action; it now stays on the same memory. Toasts are
  also announced to screen readers.
- Text fields had no length limit (now 2000 characters).

Not changed: a double click on Add memory adds it twice; `memory_restore` and `dont_use_again` count as memory changes
in `MEMORY_CHANGES`, and opening a Scoped Memory card logs `rule_suggested` (both matter only if memory actions are
counted from `actions.csv`).

## Second code review (Nov 28, night)
Three more reviewers, on parts the first review did not cover: the model pipeline, the study flow, and trust
boundaries with the path from log to analysis. Each finding was checked against the code; the new tests in
`prototype/tests/test_races.py` and `test_study.py` fail on the earlier code.

Would have changed what the model saw or what was measured:
- After "Answer again with your changes", a reply still sent the replaced answer to the model (often written with a
  memory just removed). The replaced answer now leaves the conversation.
- A failed "which memories did the answer use" call made every poll for that answer fail and logged no effects for
  it (the same fault as the failed effect check before). It now fails alone and is logged.
- The effect checks compared the model's "yes"/"no" exactly, so "No." counted as a failed step and a real change as
  none; a rule check needed a JSON `true`, so "true" let a ruled-out memory into the prompt. Both now read the word.
- The relevance step cut its list to four before dropping invented ids, and dropped every id the model wrote as
  "[id]" (as the facts are listed). Both fixed; a reply without an id list now falls back to all memories.
- Removing every memory, then reloading, brought back the original memories and dropped the rules.
- Re-entering a participant's code in the researcher panel cleared their live conversation.
- The raters' effect-line sample included pilot sessions and failed checks, could pair a check with another
  answer after a server restart, and had no `message_id` to join it back. All fixed. It also ignored the sample size
  typed in the panel when the panel was opened in a participant's tab.

Study and safety:
- The suggested next cell counted only completed participants (and pilots), so two participants started together got
  the same cell. It now counts sessions still running, and only the current version.
- The end time could be lost if its save failed on the thank-you screen (now retried, then reported). On the last
  task, a failed save after "Continue" still left the button stuck.
- With `HOST=0.0.0.0` and no `RESEARCHER_PASSWORD`, every device on the network could export all data. The server now
  refuses to start that way.
- A page could log server events (such as `effect_computed`, which export trusts) or overwrite the interface of
  its events. Browser events are now limited to the ones the page sends, and the server sets the identity fields.
- `score.py merge` failed on verdict files saved from Excel (byte-order mark).
- A double click on Add memory added it twice.

Not changed: after a memory is removed, replies still continue from earlier answers written with it (they are what
the participant saw, as in any chat). An Undo still counts as a memory change in `memory_repair`, and a Memory List
counter-memory counts as off-target in `fix_on_target` (both secondary, see the first review).

## Third review: discussion with GPT-6.2 Astra (Codex, ultra effort, read-only, Nov 29)
Three turns on a copy of the code, tests and study files (no participant data). Every bug claim was checked against
the code before it was fixed; the power figures were re-simulated independently and matched.

Bugs found and fixed:
- The researcher panel kept the same cell after starting a participant, so a batch started from one open panel could
  all get one cell. It now takes the next suggested cell after each start.
- `compute_metrics.py` silently used the app's comparison when given a raw export; it now stops unless
  `--comparison-only`. `score.py` refuses to judge with `MOCK=1` set (random verdicts under the real model's name).
- An Undo from the previous task could still change memories before the next task's first answer; the toast now
  closes when a task starts.
- `effect_agreement.py` read blank judge verdicts as "not applied" and gave kappa 1 when every label was the same,
  so 60 blank verdicts passed the 0.6 bar. Blank is now missing and kappa is undefined for one label.
- Save or Enter right after typing a situation saved before its preview, skipping the "doesn't fit the request"
  warning. Typed wording is now previewed first; a second Save keeps a rule that doesn't fit.
- Both latency measures started after rule matching, which hid part of Scoped Memory's wait. They now start when the
  request arrives (`received_at`).
- Regression from the second review: a failed redo still dropped the answer it was replacing, so its retry dropped
  one exchange more.

Open, for the researcher:
- The consent says participants can skip any question; the app requires every answer (questionnaire and end
  labels). Either a skip path in the app or a reported deviation; the consent wording is frozen.

Validity, agreed:
- Allocation: the least-filled cell is not randomization. Draw cells on the server in random blocks of four, keep the
  block id, and test the pair-level sign flip (cells 1/3 and 2/4 share a topic half: sum each pair's Scoped minus
  List differences, flip the sign of each pair total). A completer whose partner dropped stays as their pair's total.
- Power with the current participant-wise test, 4 sets per interface, 35% vs 55% over all sets: 28 completers about
  80%, 32 about 85%. If those rates hold only after a repair and half the sets get one, about 84. The pilot must
  measure repair uptake by interface; it is the assumption the sample size depends on most.
- Most likely reason for a null: few conflicts lead to a lasting repair (people correct in chat and move on). The
  tutorial's "fix it the way you want it to stay fixed" stays as the only nudge; more would add demand.
- Most likely spurious difference: the judge scoring an answer that acknowledges the exception ("you can set aside
  your usual preference for low prices") as applied, which only Memory List answers would tend to say. The rubric
  already says a mention is not an application; a minimal-pair test on simulated answers would check the judge follows
  it (48 pairs plus 16 positive controls; pass: at most one flip, 44/48 "no" per version, 15/16 controls "yes").
- Human audit: stratify by interface x probe role x target state (15 per interface x role in the pilot; about 30 per
  stratum in the main study to screen for large directional error), and report both disagreement directions.
- Fix quality: keep the table of success within every fix category, drop the causal reading. A Memory List
  counter-memory aimed at the target counts as a repair attempt, kept as its own action type.
- Limitations as-is: the bundled intervention (highlight, suggestion, enforcement) and its dependence on the answering
  model; live success is adaptation within a session (report successful sets with a target change between probes;
  durable repair needs frozen-state replay); one answer per probe, one human reader, carryover, questionnaire-made
  memories.

Implemented (Nov 29): the server draws cells in random blocks of four (`allocation.json` in the data folder; the
panel's default is "Random", a chosen cell is for pilots and has no block), sessions record `block`, and
`compute_metrics.py` reports the pair-level test as `pair_permutation_p` (primary in the plan). Astra would also bind
four participant codes per block before the first start, to fully conceal allocation from the researcher who runs
sessions; not done: the partial concealment is listed in the plan's limits.

## Fourth review (Nov 29): researcher side, secondary measures, participant interface
Three reviewers on parts the earlier rounds did not read closely. Every finding was checked against the code; the
allocation race is reproduced in `test_races.py`, the analysis changes in `test_compute_metrics.py`, and the
interface fixes in the mock server.

Study data:
- With the panel opened in a participant's tab, its disabled cell picker still sent that participant's cell, so the
  next participant got it without a block. The picker no longer preselects a cell.
- Two starts of one code at once (a double click) used two allocation slots, leaving a block one cell short. The check
  and the start now run under one lock, and Start is disabled while it runs.
- Leaving study mode on a second device cleared the participant's live conversation; it no longer does.
- Sessions with a hand-picked cell (pilots, no block) counted in the cell totals, the raters' sample and the analysis.
  They are now left out of all three (plan, Design).
- A participant tab could rewrite `block`, `ui_version` or `sets_per_interface`, which decide inclusion; these are
  now server-only.
- The pre-test's calls were not marked as background, so running it during sessions could slow participants' answers.

Analysis (would have changed reported numbers):
- A conflict answer whose judge call failed counted as "not misfired", lowering the misfire rate; it is now unknown
  and left out of both.
- `target_changed_between_probes` missed a target restored by typing it back in.
- Measures the plan lists were not computed: "Not for this answer" use, card opens and choices, waits, label-check
  agreement, preference counts, successes with a target change between probes, the split by `answered_as`, and
  Scoped Memory's success by whether the target's rule was the suggestion as written. All are now written. Fix
  quality and the decomposition still need coding first.
- The plan called `willingness` "willingness to leave memory on", but that question asks about sharing more; "I would
  leave memory turned on" is comfort item 3. The plan now says so, and item 3 is also reported alone.

Interface (both interfaces unless noted):
- Answers over 300 words were cut with "Show all", hiding Scoped Memory's underlines below the cut (still tab stops)
  while Memory List's "Used" line stayed visible. Study answers are now shown in full in both interfaces.
- A double Save on a typed rule saved it twice (Scoped Memory only).
- The "Open sidebar" button stayed on study screens after the sidebar was closed in a task, so memories could be
  changed during the end-of-interface questions.
- Study buttons, the sidebar's trash icon and Restore could run twice on a double click.
- An answer finishing pulled focus out of an open memory edit or card; Undo in the banner dropped focus; "Answer
  again" stayed on screen after "I'm done" and did nothing.

Not changed: an edit to a prompt during a session applies to checks already running and is logged only in the editing
tab's log (prompts are not edited during the study); a stale tab can overwrite a step changed from another device; the
"Used" line has no live announcement and is rebuilt every 0.7 s while checks run.

## Fifth review (Nov 29): today's fixes, a full simulated study, and text edge cases
A fresh reviewer read every change since `ffe011b` for bugs the fixes introduced; a script ran 8 simulated
participants (two random blocks) through the whole study, the export and the analysis on the mock model
(`scratchpad/e2e/run_sessions.py`, not in Git); and a third probed quotes, braces, newlines, emoji, empty and long
text, and messy model output. Every finding was checked against the code; new tests fail on the earlier code.

The simulated study ran clean: right blocks and cells, 4 sets per interface, every message id joining across the
export, misfire counts matching. It found one bug, in a measure added the same day: each "Not for this answer" was
counted twice (one click logs two rows); now once.

Introduced by earlier fixes:
- "Answer again" on a reply that had failed dropped the exchange before it, so the answer and every later reply lost
  that context. A redo now replaces the last exchange only if it is the same request.
- After a failure past the save, retrying "Next task" logged the task again with a longer time, which export used.
- Typing while Save waited for the rule preview let it save on the older wording's result.

Text:
- Model replies with any other brace in the text ("ids like {id}") failed to parse, silently turning a found effect,
  a rule match or the relevance step into a fallback. The parser now takes the first object that parses.
- The sheets people label in a spreadsheet (judge sheet, effect-line sample, pre-test label sheet) were not safe in
  Excel: a cell starting with = + - @ (an answer's "- " list) ran as a formula, and accented text was garbled. Such
  cells now start with an apostrophe (hidden by Excel), and the files carry a byte-order mark;
  `effect_agreement.py` reads it (and Excel-saved sheets) correctly.
- A removed questionnaire memory typed back with other spacing or a final period got a new id, so the export no
  longer knew the target was back.
- An underline could land inside another word ("tea" in "steak"); whole words are matched first.
- An empty "without" answer showed the answer with the memory under a "Showing the answer without …" banner; it is
  now written again.
- The comparison's labels ("answer a") in another case reached the shown line; a long replacement quote became a long
  line; non-Latin rule text was escaped in `actions.csv`.

## Sixth review (Nov 29): a chaos run, the post-study pipeline, and a regression review
A script ran 6 simulated participants at once on a mock model that failed about 10% of calls, sent empty, slow and
prose-wrapped replies, with two server restarts, researcher step changes and exports during the sessions
(`scratchpad/chaos/chaos.py`, not in Git). A second walked the post-study pipeline as documented, with verdict files
saved the way Excel saves them. A third reviewed the uncommitted fixes. Every finding was checked against the code;
new tests fail on the earlier code.

Would have changed the data:
- A comparison whose reply could not be read twice, a verify step that returned nothing, or an empty answer without
  the memory was logged as "no effect" (60 to 80 times per chaos run), so export counted a broken check as a real
  "no change". These now fail like a model error: logged as failed, and missing in the export.
- Events logged without a request number (a phase start, a memory change before the first message) took the interface
  and task of the last message, which after a phase change was the other interface's. They now take the current
  settings. This came from the first review's fix for late checks.
- After "Repeat this step" or "Back one step" into tasks, export mixed the abandoned run with the new one (first
  answer from the old run, final from the new). The restarted run now replaces the old one.
- "Back one step" from the second interface showed the second interface's memories on the first's end-of-interface
  screen, and the answers overwrote the first's memory decisions. The screen now loads its own interface's memories.
- `score.py merge` read only "yes"/"no": TRUE, y or 1 from Excel became blank (85 of 192 in the test run) without a
  word. It now reads the same values as `effect_agreement.py`, names items missing, given twice or unreadable, and the
  judge flip rate no longer counts a blank as a flip. `effect_agreement.py` and `compute_metrics.py --pretest` also
  matched nothing when Excel had saved TRUE/FALSE.
- Unknown values were read as known: a set with no label check counted as agreeing, and a blank "target changed" as no
  change. The analysis now also says which participants it leaves out and why.

Tools the plan promised but nothing computed:
- The second person's check of the judge on study data: `score.py sheet` now has an `applies_memory` column, and
  `effect_agreement.py sheet.csv key.csv scored/tasks.csv` reports agreement and kappa.
- The effect-line sample's two raters: `effect_agreement.py effect_line_sample.csv` (now also in the plan).
- Still open: the fix-quality coding (40 cases by the second person) has no sheet yet; that coding step is not built.

Introduced by the previous round's fixes:
- The new check for the comparison's labels also caught ordinary English ("the answer a bit shorter"); it now matches
  only "Answer A"/"ANSWER B".
- An empty rewritten answer reached the screen under the "without" banner; it now fails visibly and the memories in use
  are kept. Its test had passed for the wrong reason.
- "Answer again" compared message text, so the same text sent twice could drop the wrong exchange; it now goes by
  message.
- The new JSON parser could fall into an inner object when the outer one was malformed; it now retries instead.

## Seventh round (Dec 1): the study in a real browser, randomized operations, load, and an interface pass
Four checks on parts no earlier round covered. Every finding was confirmed against the code; new tests fail on the
earlier code, and the browser fixes were checked in Chrome.

**The whole study in a real browser** (`scratchpad/ui-e2e/e2e.py`, not in Git). Six people went through every screen
by clicking, on the mock model: all four cells, one keyboard-only, one at 390 px with touch, one at 125% zoom, with
reloads, Back, cards, rules, Undo and "Answer again". All six finished, and the export was complete (24 tasks each,
every form). Fixed:
- A workload slider clicked at its midpoint stayed "not set" (no input event at the starting value), so people moved it
  off 50 to answer: a bias in NASA-TLX. A click or arrow key at the start now counts.
- On a phone the Undo toast sat under the memory list; keyboard focus fell to the top of the page after removing or
  restoring a memory, after Undo, after "Check my answers" and when the practice started.
- Not changed: browser Back on a study screen leaves the study (Forward resumes, nothing lost).

**Randomized operations** (`scratchpad/fuzz/`, about 140 seeded runs of 150 to 600 steps, up to 3 participants,
threaded bursts, injected model failures). Fixed:
- One browser event with a list where an id belongs made every later export fail for everyone. Such fields are now
  dropped when logged.
- An empty answer from the model was logged as an answer (and judged); it is now a failed call, retried.
- Progress saves from two tabs at once lost the end-of-interface answers (20 of 30 runs); study saves now take the
  participant's lock (0 of 30). `step` and `task_i` of the wrong type broke rule previews; they are now checked.
- A retyped removed memory stayed under Removed; a rule preview for a request from before a restarted run failed;
  simultaneous sends of one task got the same message number.

**Load** (`scratchpad/load/`, the real server with a mock model as slow as Aleph and the same call limits, 1, 12 and
20 people). No starved requests, timeouts or errors; the two slots kept for answers held Memory List's first word at
about 4 s with 20 people. Two findings for the researcher, not changed in code:
- **Answer speed differs between interfaces.** Scoped Memory's first word came about 3 s later at p50 and twice as
  late at p95, even for one person: a saved rule is checked (a match, then a confirmation, two calls in a row) before
  the answer starts, and the gap grows with the number of memories that have rules. The checks already run in
  parallel across memories, so this is the design's own cost. `answer_ms_first` now includes it (since Nov 29).
  Changed (researcher's decision, Dec 1): Memory List now waits a matched time before each study answer, drawn from
  Scoped Memory's rule checks at the same task position (`yoke.py`), so both interfaces wait for the same
  distribution of times; each request logs `rule_check_ms` or `yoked_delay_ms`.
- **Model capacity limits group size.** Each message makes about 29 model calls, mostly memory checks; at 14 calls at
  once and about 4 a second the room handles about 8 messages a minute. With 12 people at once the checks took about
  1.5 minutes per answer and sessions 64 to 75 minutes; with 20, about 3 minutes and up to 2 hours.
- Minor: a first live-view poll or an export over very large logs (1.1 GB) was slow; a real session's log is about 360
  events. Memory held for past messages is freed only by a restart; restart the server between sessions.

**Interface pass** (`.unslop-anything/visits/`). Fixed: the tutorial header showed "Version 3" to participants (it now
names the assistant); at phone width the chat was one word wide (the memory list is now an overlay there, locked
until a task's first answer like the sidebar); an opened card hid its Save under the message box; the end-of-interface
form stacked every choice (now one line per memory); errors now say what failed and what to do; Settings described a
switch removed on Nov 28; the labelling panel covered the answer on a phone.
