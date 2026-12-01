Dr. Unslopovich's diagnosis
Verdict: Settings described a switch removed on Nov 28, and on a phone the labelling panel covered the very answer being judged.
Stack: web app, FastAPI with vanilla JS; researcher panel, settings dialog, live view (/admin), judge pages (analysis/judge_tools)
Reviewed: running mock server at 1280, 375 and 640 (200% zoom), light and dark; judge pages with the demo judge files
Score (before): 17/24 Outpatient  Task path 3 · Truth 2 · Native fit 3 · States 3 · Access 3 · Specificity 3
Score (after): 21/24 Discharged  Task path 4 · Truth 4 · Native fit 3 · States 3 · Access 3 · Specificity 4
Performance: Not profiled here (the load test covers the live view and export).

Critical (fixed)
- analysis/judge_tools/label.html: on a phone the sticky decision panel, with the rules open, covered the answer being judged -> on narrow screens the panel takes at most a third of the screen and the rules start closed

Noticeable (fixed)
- static/index.html: Settings described Version 3 with "a switch to see the answer without it" (removed Nov 28) and Version 2 without "Not for this answer" -> descriptions match what each version shows
- static/css/app.css: researcher panel's cell picker ran off the dialog on a phone -> label and field wrap, fields shrink to fit

Minor (fixed)
- analysis/judge_tools/label.html: "(first 8 needed)" on an 8-answer sheet -> shown only when fewer than all are needed
- static/js/admin.js: "quiet, last 3 min ago" -> "no events for 3 min"
- static/admin.html, analysis/judge_tools/review.html: stat tiles one per row on a phone -> two to a row

Follow-up (participant app, from the visit of 00:09)
- All fixes hold at 1280, 375, 200% zoom, light and dark; no regressions seen. Task path 4 · Truth 4 · Native fit 3 · States 3 · Access 3 · Specificity 4 (unchanged)

Waived
- The live view's and review page's stat tiles (a row of numbers): real, labelled data the researcher acts on

Not checked
- Performance; a fresh-context visual review; screen reader output beyond the code
