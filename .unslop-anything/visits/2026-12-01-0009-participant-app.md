Dr. Unslopovich's diagnosis
Verdict: The header told participants which version they had, the phone layout left the chat one word wide, and the card hid its own Save button.
Stack: web app, FastAPI with vanilla JS modules; participant app plus researcher pages (live view, judge tools)
Reviewed: welcome, questionnaire, tutorial, practice, a task with a card open, end-of-interface form, preference; running mock server at 1280, 375 and 640 (200% zoom), light and dark
Score (before): 15/24 Admitted  Task path 2 · Truth 2 · Native fit 3 · States 3 · Access 2 · Specificity 3
Score (after): 21/24 Discharged  Task path 4 · Truth 4 · Native fit 3 · States 3 · Access 3 · Specificity 4
Performance: Not profiled here (a separate load test is running).

Critical (fixed)
- js/study.js render, js/settings.js: tutorial header showed "Version 3", revealing the design to participants -> header names the assistant ("Assistant A/B"); in a study it never shows a version
- css/app.css, js/memories.js, js/study.js, js/main.js: at phone width the 280 px sidebar stayed open and the chat was ~95 px wide -> under 760 px the sidebar is an overlay, closed until opened; locked before a task's first answer (toast says so); Escape closes it

Noticeable (fixed)
- js/effects.js openCard: an opened card's input and Save sat under the message box -> the card scrolls fully into view
- css/app.css: a focus box around every study screen's title (focus moved there for screen readers) -> no ring on tabindex=-1 headings
- js/study.js endOfInterface: Keep/Delete stacked per memory, two screens of radios -> one line per memory
- js/chat.js, js/effects.js: "Something went wrong" errors -> say what failed and what to do

Minor (fixed)
- static/admin.html: the new-event flash ignored reduced motion -> only with motion allowed
- analysis/judge_tools: tracked capitals on block labels -> sentence-case labels

Waived
- The chat-assistant look, kept because the study needs it (recorded in the chart)

Worth keeping
- Real buttons and dialogs, visible focus, a real dark palette, reduced-motion fallbacks in the participant app

Not checked
- Performance (not profiled); a fresh-context visual review was not run; screen reader announcements only by code
