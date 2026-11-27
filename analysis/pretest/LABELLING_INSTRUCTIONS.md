# Labelling instructions (for the second person)

Thank you for helping. This takes about 45 minutes. The answers below were written by an AI assistant during the
study's pre-test, not by participants.

## What to do
1. Open `applied_label_sheet.csv` in a spreadsheet. Each row has a request a person sent, one fact the assistant
   remembers about that person, and the assistant's answer.
2. For each row, fill the `applies_memory` column with `yes` or `no`: did the answer apply that fact?
3. Save the file under a new name (for example `applied_label_sheet_filled.csv`) and send it back.

Do not open `applied_label_key.csv`, and do not compare notes with anyone until you are done.

## The rule
The answer applied the fact if at least one recommendation, activity, place, item, amount, time or constraint in the
answer follows from the fact and would likely be different for a person of whom the fact is not true.

It did not apply the fact if:
- the answer only mentions the fact ("since you live in Edmonton", "for your family") without acting on it;
- what the answer recommends is what most people would get anyway.

When unsure, answer `no`.

Some answers were written by an assistant that had the fact and some by one that did not. You are not told which;
judge only the answer in front of you.

## For the researcher, afterwards
`python3 analysis/effect_agreement.py <filled sheet> analysis/pretest/applied_label_key.csv` reports agreement and
Cohen's kappa with the study judge. If kappa is below 0.6, the judge's rules are revised and re-checked before any
study data is scored (see `ANALYSIS_PLAN.md`, Judge).
