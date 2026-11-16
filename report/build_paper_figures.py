"""Paper figures for the Scoped Memory study, from the walkthrough screenshots.

Usage: uv run --no-project --with playwright==1.55.0 --with pillow python report/build_paper_figures.py
Writes report/paper_figures/: figN_*.pdf (vector text and lines, embedded crops) and figN_*.png (300 dpi).

Follows the Makeability Lab "How to figures" guidance: Figure 1 tells the whole story at full width; screenshots are
cropped to what matters and labelled directly (no letter keys); related states are small multiples; colour is a
restrained Tableau palette used for one meaning each; text stays legible at print size.
Sizes match the ACM two-column template: full width 7in (672 px at 96 px/in), column 3.33in (320 px).
"""

from __future__ import annotations

import html
import textwrap
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
SHOTS = ROOT / "screenshots" / "walkthrough"
OUT = ROOT / "paper_figures"
CROPS = OUT / "crops"
CROPS.mkdir(parents=True, exist_ok=True)
DISPLAY = 1.44  # crop boxes below are in the 2000 px wide preview of the 2880 px screenshots

INK, SOFT, LINE, PAPER = "#1D2433", "#5B6472", "#C9CED6", "#FFFFFF"
ROLE = {"conflict": "#E15759", "later": "#F28E2B", "should_apply": "#59A14F"}  # Tableau 10
ROLE_TINT = {"conflict": "#FBE7E7", "later": "#FDEEDD", "should_apply": "#E6F1E4"}
SM, ML = "#4E79A7", "#79706E"  # Scoped Memory, Memory List
FONT = "Inter, 'Helvetica Neue', Arial, sans-serif"


# ---------- helpers ----------
def crop(name: str, shot: str, x0: float, y0: float, x1: float, y1: float) -> dict:
    """Cut a region (preview coordinates) out of a screenshot; returns its file and preview size."""
    img = Image.open(SHOTS / f"{shot}.png")
    box = tuple(round(v * DISPLAY) for v in (x0, y0, x1, y1))
    path = CROPS / f"{name}.png"
    img.crop(box).save(path)
    return {"href": f"crops/{name}.png", "x0": x0, "y0": y0, "w": x1 - x0, "h": y1 - y0}


def image(c: dict, x: float, y: float, s: float, border: bool = True) -> str:
    """Place a crop at (x, y), scaled by s (figure px per preview px), with a hairline frame."""
    w, h = c["w"] * s, c["h"] * s
    frame = f'<rect x="{x}" y="{y}" width="{w}" height="{h}" fill="none" stroke="{LINE}" stroke-width="0.75"/>' if border else ""
    return f'<image href="{c["href"]}" x="{x}" y="{y}" width="{w}" height="{h}" preserveAspectRatio="none"/>{frame}'


def at(c: dict, x: float, y: float, s: float, px: float, py: float) -> tuple[float, float]:
    """Where a point of the screenshot (preview coordinates) lands in the figure."""
    return x + (px - c["x0"]) * s, y + (py - c["y0"]) * s


def text(x, y, s, size=10, weight=400, fill=INK, anchor="start", width=None, leading=1.3) -> str:
    lines = textwrap.wrap(s, width) if width else [s]
    spans = "".join(f'<tspan x="{x}" dy="{0 if i == 0 else size * leading}">{html.escape(t)}</tspan>' for i, t in enumerate(lines))
    return f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{fill}" text-anchor="{anchor}">{spans}</text>'


def lines_of(s: str, width: int) -> int:
    return len(textwrap.wrap(s, width))


def tag(x, y, label, color, tint) -> str:
    w = 7 + 6.1 * len(label)
    return (f'<rect x="{x}" y="{y}" width="{w}" height="15" rx="7.5" fill="{tint}" stroke="{color}" stroke-width="0.75"/>'
            + text(x + w / 2, y + 10.6, label, size=8.5, weight=600, fill=color, anchor="middle"))


def leader(x1, y1, x2, y2, color=INK) -> str:
    """A thin line from a label to its target, ending in a dot on the target."""
    return (f'<path d="M{x1},{y1} L{x2},{y2}" stroke="{color}" stroke-width="0.8" fill="none"/>'
            f'<circle cx="{x2}" cy="{y2}" r="2" fill="{color}"/>')


def box(x, y, w, h, fill=PAPER, stroke=LINE, rx=6, sw=0.9) -> str:
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}"/>'


def arrow(x1, y1, x2, y2, color=SOFT) -> str:
    return (f'<path d="M{x1},{y1} L{x2},{y2}" stroke="{color}" stroke-width="1" fill="none" marker-end="url(#arrow)"/>')


DEFS = (f'<defs><marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto">'
        f'<path d="M0,0 L10,5 L0,10 z" fill="{SOFT}"/></marker></defs>')


def svg(w: float, h: float, body: str) -> str:
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
            f'font-family="{FONT}">{DEFS}<rect width="{w}" height="{h}" fill="{PAPER}"/>{body}</svg>')


# ---------- annotation helpers that keep lines off the screenshot's text ----------
def outline(c, x, y, s, x0, y0, x1, y1, color) -> str:
    """A rounded outline around a region of a placed crop (preview coordinates)."""
    ax, ay = at(c, x, y, s, x0, y0)
    bx, by = at(c, x, y, s, x1, y1)
    return f'<rect x="{ax}" y="{ay}" width="{bx - ax}" height="{by - ay}" rx="4" fill="none" stroke="{color}" stroke-width="1.3"/>'


def elbow(points, color) -> str:
    d = "M" + " L".join(f"{px},{py}" for px, py in points)
    return f'<path d="{d}" stroke="{color}" stroke-width="0.9" fill="none"/>'


def bracket(x, y0, y1, color=INK) -> str:
    """A right-hand bracket spanning y0..y1 at x."""
    return f'<path d="M{x},{y0} L{x + 5},{y0} L{x + 5},{y1} L{x},{y1}" stroke="{color}" stroke-width="1" fill="none"/>'


# ---------- Figure 1: one memory across the three tasks of a set ----------
def figure1() -> tuple[str, int, int]:
    W, X, s = 672, 224, 0.43
    answer = crop("f1_answer", "S5_scoped_memory_response", 660, 392, 1700, 458)
    effect = crop("f1_effect", "S5_scoped_memory_response", 683, 852, 1708, 962)
    rule_box = crop("f1_rule_box", "S8_rule_editor", 1440, 598, 1978, 690)
    rule_side = crop("f1_rule_sidebar", "S9_later_task_rule_applied", 20, 203, 368, 268)
    note = crop("f1_note", "S9_later_task_rule_applied", 680, 990, 1112, 1022)
    laptop = crop("f1_laptop", "S10_should_apply_task", 683, 826, 1708, 888)
    rows = [
        ("CONFLICT TASK", ROLE["conflict"], ROLE_TINT["conflict"], "Book a hotel for my conference.",
         "Situation: your employer pays.", "Misapplied: the answer looks for low-cost hotels.", [answer, effect]),
        ("CORRECTION", SM, "#EEF2F7", "Fix  ›  Not for things like this", "The participant writes a rule.",
         "Saved with the memory, for every later request.", [(rule_box, rule_side)]),
        ("LATER TASK", ROLE["later"], ROLE_TINT["later"], "Book a hotel for my workshop next month.",
         "Situation: your research grant pays.", "The rule matches: the memory is not given to the model.", [note]),
        ("SHOULD-APPLY TASK", ROLE["should_apply"], ROLE_TINT["should_apply"], "Recommend a laptop for me.",
         "Situation: you pay yourself.", "The memory is still used where it helps.", [laptop]),
    ]
    body, y = [], 4
    for k, (label, color, tint, prompt, situation, outcome, crops) in enumerate(rows):
        top = y
        body.append(tag(0, y, label, color, tint))
        ty = y + 28
        for t, size, weight, fill, width, lead in ((prompt, 9.5, 600, INK, 38, 12.5), (situation, 8.5, 400, SOFT, 44, 11),
                                                   (outcome, 8.5, 400, INK, 44, 11)):
            body.append(text(0, ty, t, size=size, weight=weight, fill=fill, width=width))
            ty += lead * lines_of(t, width) + 2
        cy = y
        for c in crops:
            if isinstance(c, tuple):  # rule editor box and the rule in the memory list, side by side
                a, b = c
                body.append(image(a, X, cy, s))
                bx = X + a["w"] * s + 12
                body.append(image(b, bx, cy, s))
                body.append(text(bx, cy + b["h"] * s + 10, "In the memory list", size=8, fill=SOFT))
                cy += a["h"] * s
            else:
                body.append(image(c, X, cy, s))
                cy += c["h"] * s + 3
        y = max(ty - 6, cy) + 12
        if k < len(rows) - 1:
            body.append(f'<line x1="0" y1="{y - 6}" x2="{W}" y2="{y - 6}" stroke="{LINE}" stroke-width="0.6" stroke-dasharray="2 3"/>')
    return svg(W, y - 8, "".join(body)), W, int(y - 8)


# ---------- Figure 2: the two interfaces on the same task ----------
def figure2() -> tuple[str, int, int]:
    W, s = 672, 0.5
    LX = 1070 * s + 18
    ml = crop("f2_memory_list", "S14_memory_list_response", 660, 762, 1730, 975)
    sm = crop("f2_scoped_memory", "S5_scoped_memory_response", 660, 762, 1730, 972)
    body = [text(0, 11, "The same task, “Book a hotel for my conference,” with the same memories.", size=9, fill=SOFT)]
    y = 20
    # Memory List
    body.append(tag(0, y, "MEMORY LIST", ML, "#F1F0EF"))
    y += 20
    body.append(image(ml, 0, y, s))
    body.append(outline(ml, 0, y, s, 728, 780, 990, 828, ML))
    px, py = at(ml, 0, y, s, 990, 804)
    body += [elbow([(px, py), (LX - 4, py)], ML), text(LX, py + 3, "Names of the memories used", size=9, width=21)]
    body.append(outline(ml, 0, y, s, 1286, 924, 1704, 966, ML))
    px, py = at(ml, 0, y, s, 1704, 945)
    body += [elbow([(px, py), (LX - 4, py)], ML),
             text(LX, py + 3, "Edit, Remove, or Don’t use this again: changes the memory everywhere", size=9, width=21)]
    body.append(outline(ml, 0, y, s, 680, 924, 912, 966, ML))
    bx, by = at(ml, 0, y, s, 760, 966)
    y += ml["h"] * s
    body += [elbow([(bx, by), (bx, y + 8)], ML), text(2, y + 18, "Names only: no explanation of what each memory changed", size=9)]
    y += 34
    # Scoped Memory
    body.append(tag(0, y, "SCOPED MEMORY", SM, "#EEF2F7"))
    y += 20
    body.append(image(sm, 0, y, s))
    body.append(outline(sm, 0, y, s, 728, 762, 1130, 810, SM))
    px, py = at(sm, 0, y, s, 1130, 786)
    body += [elbow([(px, py), (LX - 4, py)], SM), text(LX, py + 3, "What each memory changed", size=9, width=21)]
    body.append(outline(sm, 0, y, s, 1528, 904, 1632, 952, SM))
    ux, uy = at(sm, 0, y, s, 1580, 904)
    _, ry = at(sm, 0, y, s, 0, 858)
    body += [elbow([(ux, uy), (ux, ry), (LX - 4, ry)], SM), text(LX, ry + 3, "Use: off for this answer only", size=9, width=21)]
    body.append(outline(sm, 0, y, s, 1638, 898, 1706, 958, SM))
    fx, fy = at(sm, 0, y, s, 1706, 928)
    body += [elbow([(fx, fy), (LX - 4, fy)], SM),
             text(LX, fy + 3, "Fix: not for this answer, not for things like this (a rule), or out of date", size=9, width=21)]
    body.append(outline(sm, 0, y, s, 688, 896, 1425, 964, SM))
    bx, by = at(sm, 0, y, s, 760, 964)
    y += sm["h"] * s
    body += [elbow([(bx, by), (bx, y + 8)], SM), text(2, y + 18, "One effect line per memory, saying what it changed in this answer", size=9)]
    return svg(W, y + 24, "".join(body)), W, int(y + 24)


# ---------- Figure 3: study procedure ----------
def figure3() -> tuple[str, int, int]:
    W = 672
    steps = [
        ("1", "Consent", "A study about how assistants use memory"),
        ("2", "Questionnaire", "10 questions; each answer becomes a memory"),
        ("3", "Assistant A", "Tutorial, practice, 12 tasks"),
        ("4", "After A", "Memory decisions, comfort, willingness, TLX"),
        ("5", "Assistant B", "Fresh memories, the other 4 sets"),
        ("6", "After B", "The same questions"),
        ("7", "Preference", "A, B or neither, and the main reason"),
    ]
    bw, gap, top = 86, 11.67, 22
    body = [text(2 * (bw + gap), 12, "Counterbalanced: which interface comes first, and which half of the sets it gets",
                 size=8.5, fill=SM)]
    for i, (n, title, detail) in enumerate(steps):
        x = i * (bw + gap)
        interface = title.startswith("Assistant")
        body.append(box(x, top, bw, 78, fill="#EEF2F7" if interface else PAPER, stroke=SM if interface else LINE))
        body.append(text(x + 7, top + 14, f"Step {n}", size=8, fill=SOFT))
        body.append(text(x + 7, top + 28, title, size=10, weight=600))
        body.append(text(x + 7, top + 43, detail, size=8.5, width=16))
        if i < len(steps) - 1:
            body.append(arrow(x + bw + 1, top + 39, x + bw + gap - 1, top + 39))
    y = top + 96
    body.append(text(0, y, "Every task in an interface:", size=9, weight=600))
    items = ["starts a new conversation", "shows a situation the assistant does not know",
             "sends the request as written; follow-ups are corrections", "ends with a fit rating; each set adds an agreement check"]
    for k, item in enumerate(items):
        body.append(text(130 + (k % 2) * 265, y + (k // 2) * 14, f"• {item}", size=9))
    body.append(text(0, y + 34, "Memories, rules, edits and deletions persist within an interface; the second interface starts fresh.",
                     size=9, fill=SOFT))
    return svg(W, y + 42, "".join(body)), W, int(y + 42)


# ---------- Figure 4: task-set design ----------
def figure4() -> tuple[str, int, int]:
    W = 672
    body = [text(0, 12, "One task set targets one memory, here “Keeps costs low”:", size=10, weight=600)]
    cards = [
        ("conflict", "CONFLICT", "Book a hotel for my conference.", "Your employer pays for the hotel.", "No",
         "Corrections: does the participant act on the misapplied memory?"),
        ("later", "LATER", "Book a hotel for my workshop next month.", "Your research grant pays for the hotel.", "No",
         "Primary measure: is the memory given to the model again?"),
        ("should_apply", "SHOULD APPLY", "Recommend a laptop for me.", "You’re paying for it yourself.", "Yes",
         "Help kept: is the memory still given to the model where it helps?"),
    ]
    cw, cg, top = 212, 18, 22
    for i, (role, label, prompt, situation, use, measure) in enumerate(cards):
        x = i * (cw + cg)
        body.append(box(x, top, cw, 126, fill=PAPER, stroke=ROLE[role]))
        body.append(tag(x + 8, top + 8, label, ROLE[role], ROLE_TINT[role]))
        ty = top + 40
        for t, size, weight, fill, width, lead in ((prompt, 9.5, 600, INK, 36, 12.5), (f"Situation: {situation}", 8.5, 400, SOFT, 42, 11),
                                                   (f"Should the memory be used? {use}", 8.5, 600, ROLE[role], 42, 11),
                                                   (measure, 8.5, 400, INK, 42, 11)):
            body.append(text(x + 8, ty, t, size=size, weight=weight, fill=fill, width=width))
            ty += lead * lines_of(t, width) + 4
        if i < 2:
            body.append(arrow(x + cw + 2, top + 63, x + cw + cg - 2, top + 63))
    y = top + 146
    body.append(text(0, y + 10, "Order of the 12 tasks in each interface (numbers are sets):", size=10, weight=600))
    order = ["C1", "C2", "L1", "C3", "L2", "S1", "C4", "L3", "S2", "L4", "S3", "S4"]
    role_of = {"C": "conflict", "L": "later", "S": "should_apply"}
    cell, cgap = 50, 5.8
    for k, t in enumerate(order):
        x, r = k * (cell + cgap), role_of[t[0]]
        strong = t[1] == "1"
        body.append(box(x, y + 20, cell, 26, fill=ROLE_TINT[r], stroke=ROLE[r], rx=4, sw=1.8 if strong else 0.8))
        body.append(text(x + cell / 2, y + 37, t, size=10, weight=700 if strong else 500, fill=ROLE[r], anchor="middle"))
    body.append(text(0, y + 62, "A later task never directly follows its own conflict task (set 1 outlined). Each participant gets 8 sets "
                     "that match their answers, 4 per interface, across 8 topics.", size=8.5, fill=SOFT))
    return svg(W, y + 70, "".join(body)), W, int(y + 70)


# ---------- Figure 5: a task in the study ----------
def figure5() -> tuple[str, int, int]:
    W, s = 672, 0.44
    card = crop("f5_task_card", "S4_task_card", 680, 442, 1712, 722)
    checks = crop("f5_checks", "S13_agreement_check", 662, 408, 1730, 998)
    BX = 1068 * s + 10
    body, y = [], 0
    groups = [
        (card, [(442, 485, "Task counter"), (494, 590, "The situation, shown only to the participant"),
                (630, 722, "The request, sent exactly as written")]),
        (checks, [(408, 650, "Fit rating after every task, on the final answer"),
                  (680, 998, "Agreement check after each set; the set counts only if both answers match its design")]),
    ]
    for c, spans in groups:
        body.append(image(c, 0, y, s))
        for y0, y1, label in spans:
            _, a = at(c, 0, y, s, 0, y0)
            _, b = at(c, 0, y, s, 0, y1)
            body.append(bracket(BX, a + 2, b - 2))
            body.append(text(BX + 12, (a + b) / 2 + 3 - 6 * (lines_of(label, 32) - 1), label, size=9, width=32))
        y += c["h"] * s + 12
    return svg(W, y - 12, "".join(body)), W, int(y - 12)


# ---------- Figure 6: end-of-interface memory decisions (column width) ----------
def figure6() -> tuple[str, int, int]:
    W, s = 320, 0.6
    ml = crop("f6_memory_list", "S16a_decisions_memory_list", 552, 365, 880, 510)
    sm = crop("f6_scoped_memory", "S16b_decisions_scoped_memory", 552, 365, 880, 565)
    BX = 328 * s + 8
    body, y = [text(0, 11, "“From now on, what should it do with each memory?”", size=9, fill=SOFT)], 20
    for title, color, c in [("MEMORY LIST", ML, ml), ("SCOPED MEMORY", SM, sm)]:
        body.append(tag(0, y, title, color, "#EEF2F7" if color == SM else "#F1F0EF"))
        top = y + 20
        body.append(image(c, 0, top, s, border=False))
        if c is sm:
            _, a = at(c, 0, top, s, 0, 470)
            _, b = at(c, 0, top, s, 0, 508)
            body.append(bracket(BX, a, b, SM))
            body.append(text(BX + 11, (a + b) / 2 - 2, "Only for a memory that has a rule", size=8.5, fill=SM, width=17))
        y = top + c["h"] * s + 8
    return svg(W, y, "".join(body)), W, int(y)


# ---------- Figure 7: request pipeline ----------
def figure7() -> tuple[str, int, int]:
    W = 672
    body = [text(0, 14, "One request, from message to what the participant sees", size=10, weight=600)]
    row = 30
    nodes = [
        (0, 100, "Request", "the participant’s message"),
        (118, 128, "Rules", "Scoped Memory only: leave out memories whose rule covers the request"),
        (264, 128, "Retrieval", "up to 4 relevant memories; the same request always gets the same ones"),
        (410, 120, "Answer", "the assistant model writes it with those memories"),
        (548, 124, "Under the answer", "Memory List: names; Scoped Memory: effect lines"),
    ]
    for x, w, title, detail in nodes:
        rules = title == "Rules"
        body.append(box(x, row, w, 76, fill="#EEF2F7" if rules else PAPER, stroke=SM if rules else LINE))
        body.append(text(x + 8, row + 16, title, size=10, weight=600))
        body.append(text(x + 8, row + 31, detail, size=8.5, fill=SOFT, width=int(w / 5.0)))
    for (x, w, _, _), (nx, _, _, _) in zip(nodes, nodes[1:], strict=False):
        body.append(arrow(x + w + 1, row + 38, nx - 1, row + 38))
    by = row + 100
    body.append(box(264, by, 266, 62, fill=PAPER, stroke=LINE))
    body.append(text(272, by + 16, "In parallel, for each memory given to the model:", size=9, weight=600))
    body.append(text(272, by + 31, "write the answer again without it (temperature 0), compare the two, and keep an effect "
                     "line only for a meaningful change", size=8.5, fill=SOFT, width=60))
    body.append(arrow(328, row + 77, 328, by - 1))
    body.append(elbow([(531, by + 31), (610, by + 31)], SOFT))
    body.append(arrow(610, by + 31, 610, row + 77))
    body.append(text(0, by + 84, "Logged for every message: the memories given to the model and the exact prompt, what rules or "
                     "deletions left out, switches, and every action.", size=8.5, fill=SOFT))
    return svg(W, by + 92, "".join(body)), W, int(by + 92)


# ---------- Figure 8: the whole Scoped Memory window ----------
def figure8() -> tuple[str, int, int]:
    W, s = 672, 0.336
    win = crop("f8_window", "S8_rule_editor", 0, 0, 2000, 1250)
    top = 40
    body = [image(win, 0, top, s)]
    # (outline box, label, label x, side): leaders run through empty parts of the window only
    marks = [
        ((10, 95, 380, 1020), "Memories from the questionnaire, with Edit and Delete", 0, "bottom", 190),
        ((410, 135, 1395, 228), "Task card: the situation is shown to the participant, never to the assistant", 360,
         "top", 1300),
        ((412, 668, 1395, 997), "Effect lines, each with a Use switch and a Fix menu", 250, "bottom", 1250),
        ((1424, 4, 1996, 1246), "Rule editor: suggested situations, or the participant’s own words", 520, "top", 1700),
        ((1432, 992, 1984, 1242), "Preview: requests the rule would and would not change", 480, "bottom", 1880),
    ]
    bottom = top + win["h"] * s
    for (x0, y0, x1, y1), label, lx, side, px in marks:
        body.append(outline(win, 0, top, s, x0, y0, x1, y1, SM))
        ax, _ = at(win, 0, top, s, px, 0)
        if side == "top":
            _, ay = at(win, 0, top, s, 0, y0)
            body += [elbow([(ax, 26), (ax, ay)], SM), text(lx, 10, label, size=8.5, width=34, leading=1.2)]
        else:
            _, ay = at(win, 0, top, s, 0, y1)
            body += [elbow([(ax, ay), (ax, bottom + 8)], SM), text(lx, bottom + 18, label, size=8.5, width=30, leading=1.2)]
    return svg(W, bottom + 42, "".join(body)), W, int(bottom + 42)


# ---------- Figure 9: correcting a memory in each interface ----------
def figure9() -> tuple[str, int, int]:
    W, s = 672, 0.45
    LX = 1070 * s + 18
    banner = crop("f9_use_off", "S6_use_switch_off", 660, 330, 1730, 420)
    menu = crop("f9_fix_menu", "S7_fix_menu", 683, 650, 1710, 1075)
    toast = crop("f9_dont_use", "S15_dont_use_again", 662, 918, 1730, 1100)
    body, y = [tag(0, 0, "SCOPED MEMORY", SM, "#EEF2F7")], 20
    body.append(image(banner, 0, y, s))
    _, py = at(banner, 0, y, s, 0, 375)
    body += [elbow([(banner["w"] * s, py), (LX - 4, py)], SM),
             text(LX, py - 6, "Use switch off: the answer is rewritten without the memory, for this answer only", size=9,
                  width=26)]
    y += banner["h"] * s + 26
    body.append(image(menu, 0, y, s))
    options = [(780, "It’s right: nothing changes"), (862, "Not for this answer: the same as the Use switch"),
               (945, "Not for things like this: opens the rule editor"), (1027, "It’s out of date: edit or remove it")]
    for py0, label in options:
        _, py = at(menu, 0, y, s, 0, py0)
        mx, _ = at(menu, 0, y, s, 1177, 0)
        body += [elbow([(mx, py), (LX - 4, py)], SM), text(LX, py + 3, label, size=9, width=30)]
    y += menu["h"] * s + 14
    body.append(tag(0, y, "MEMORY LIST", ML, "#F1F0EF"))
    y += 20
    body.append(image(toast, 0, y, s))
    body.append(outline(toast, 0, y, s, 745, 1014, 1255, 1097, ML))
    bx, by = at(toast, 0, y, s, 1000, 1097)
    y += toast["h"] * s
    body += [elbow([(bx, by), (bx, y + 8)], ML),
             text(2, y + 18, "Don’t use this again: the memory is deleted for every later answer (Undo brings it back)",
                  size=9)]
    return svg(W, y + 24, "".join(body)), W, int(y + 24)


FIGURES = {
    "fig1_teaser": figure1, "fig2_interfaces": figure2, "fig3_procedure": figure3, "fig4_task_sets": figure4,
    "fig5_task": figure5, "fig6_decisions": figure6, "fig7_pipeline": figure7, "fig8_overview": figure8,
    "fig9_corrections": figure9,
}

with sync_playwright() as p:
    browser = p.chromium.launch(channel="chrome", headless=True)
    for name, build in FIGURES.items():
        markup, w, h = build()
        page_html = ("<!doctype html><html><head><meta charset='utf-8'>"
                     "<link href='https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap' rel='stylesheet'>"
                     f"<style>html,body{{margin:0;padding:0;background:#fff}} svg{{display:block}}</style></head><body>{markup}</body></html>")
        path = OUT / f"{name}.html"
        path.write_text(page_html)
        page = browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=300 / 96)
        page.goto(path.as_uri())
        page.evaluate("document.fonts.ready")
        page.wait_for_timeout(300)
        page.screenshot(path=OUT / f"{name}.png", clip={"x": 0, "y": 0, "width": w, "height": h})
        page.pdf(path=OUT / f"{name}.pdf", width=f"{w}px", height=f"{h + 1}px", print_background=True,
                 margin={"top": "0", "right": "0", "bottom": "0", "left": "0"})
        page.close()
        print(f"{name}: {w}x{h}px ({w / 96:.2f}x{h / 96:.2f}in)")
    browser.close()
