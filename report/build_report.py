"""Build the Scoped Memory progress report: edited screenshots, figures, report.html and the PDF.

Run from this folder:
    uv run --no-project --with playwright==1.55.0 --with pillow==11.3.0 python build_report.py

Inputs: screenshots/raw/*.png (2x captures of a 1440x900 window) and screenshots/raw/boxes.json
(element positions in CSS pixels, recorded while capturing). Outputs: screenshots/edited/*.png,
figures/*.png, report.html and scoped-memory-progress-report.pdf.
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

HERE = Path(__file__).parent
RAW = HERE / "screenshots" / "raw"
EDITED = HERE / "screenshots" / "edited"
FIGURES = HERE / "figures"
BOXES = json.loads((RAW / "boxes.json").read_text())["shots"]
SCALE = 2  # captures are at device scale 2
BLUE, ORANGE, INK, SOFT, LINE = "#2F5DA8", "#C2611F", "#1D2433", "#4B5565", "#D8D4CA"


# ---------- Edited screenshots ----------
def crop(name: str, shot: str, x: float, y: float, w: float, h: float) -> dict:
    """Crop a region (CSS px) of a raw capture into screenshots/edited/<name>.png."""
    img = Image.open(RAW / f"{shot}.png")
    box = [round(v * SCALE) for v in (x, y, x + w, y + h)]
    img.crop(box).save(EDITED / f"{name}.png")
    return {"src": f"screenshots/edited/{name}.png", "x": x, "y": y, "w": w, "h": h}


def center(b: dict) -> tuple[float, float]:
    return b["x"] + b["width"] / 2, b["y"] + b["height"] / 2


# ---------- Annotated figure: image plus labels in the margins with leader lines ----------
def annotated(c: dict, *, left: float, top: float, width: float, height: float, labels: list[dict]) -> str:
    """labels: {text, side: 'left'|'right', y (fig px), target (css x, y), via: optional elbow y in css}."""
    s = width / c["w"]

    def fig(px: float, py: float) -> tuple[float, float]:
        return left + (px - c["x"]) * s, top + (py - c["y"]) * s

    parts = [f'<img src="{c["src"]}" alt="" style="position:absolute;left:{left}px;top:{top}px;width:{width}px;'
             f'height:{c["h"] * s:.1f}px">']
    lines = []
    for lab in labels:
        tx, ty = fig(*lab["target"])
        lw = lab.get("w", 108)
        if lab["side"] == "left":
            lx, anchor = lab.get("x", 0), lab.get("x", 0) + lw + 4
        else:
            lx, anchor = lab.get("x", left + width + 10), lab.get("x", left + width + 10) - 4
        ly = lab["y"]
        parts.append(f'<div class="callout" style="left:{lx}px;top:{ly - 8}px;width:{lw}px;'
                     f'text-align:{"right" if lab["side"] == "left" else "left"}">{lab["text"]}</div>')
        if "via" in lab:  # across to the target's x, then down or up to it
            _, vy = fig(0, lab["via"])
            pts = [(anchor, ly), (tx, ly), (tx, vy)] if lab.get("drop") else [(anchor, ly), (anchor, vy), (tx, vy)]
            pts.append((tx, ty))
        else:
            pts = [(anchor, ly), (tx, ty)]
        d = " ".join(f"{px:.1f},{py:.1f}" for px, py in pts)
        lines.append(f'<polyline points="{d}" fill="none" stroke="{BLUE}" stroke-width="1.2"/>'
                     f'<circle cx="{tx:.1f}" cy="{ty:.1f}" r="3" fill="{BLUE}"/>')
    svg = (f'<svg width="{left * 2 + width + 200}" height="{height}" style="position:absolute;left:0;top:0;'
           f'overflow:visible" aria-hidden="true">{"".join(lines)}</svg>')
    return f'<div class="annot" style="height:{height}px">{"".join(parts)}{svg}</div>'


def build_figures() -> dict[str, str]:
    EDITED.mkdir(parents=True, exist_ok=True)
    b2, b5 = BOXES["02_effects"], BOXES["05_rule_editor"]
    f: dict[str, str] = {}

    # Figure 1: the answer and what each memory changed
    c = crop("fig1_effects_annotated_source", "02_effects", 456, 318, 808, 412)
    sw_x, sw_y = center(b2["kids_switch"])
    f["teaser"] = annotated(c, left=128, top=6, width=430, height=232, labels=[
        {"text": "<b>Pill:</b> shows or hides what memory changed", "side": "left", "y": 6 + (371 - 318) * 430 / 808,
         "target": (b2["pill"]["x"] + 30, b2["pill"]["y"] + b2["pill"]["height"]), "via": 371, "drop": True},
        {"text": "<b>Effect line:</b> what this memory changed, in one sentence", "side": "left", "y": 108,
         "target": (b2["kids_effect"]["x"], center(b2["kids_effect"])[1])},
        {"text": "<b>Use:</b> see this answer without the memory", "side": "right", "y": 6 + (345 - 318) * 430 / 808,
         "target": (sw_x, b2["kids_switch"]["y"] + 6), "via": center(b2["pill"])[1], "drop": True},
        {"text": "<b>Fix:</b> four ways to correct it", "side": "right", "y": 96,
         "target": (b2["kids_fix"]["x"] + b2["kids_fix"]["width"] - 4, center(b2["kids_fix"])[1])},
    ])

    # Figure 3: the workflow storyboard (small multiples)
    steps = [
        ("Ask as usual", "A familiar chat. Memories sit in the sidebar.", crop("step1_ask", "01_start", 456, 320, 808, 200)),
        ("See what changed", "Each memory that shaped the answer gets one line.",
         crop("step2_effects", "02_effects", 470, 376, 780, 346)),
        ("Turn it off, for this answer", "The answer without that memory swaps in, with Undo.",
         crop("step3_switch_off", "03_switch_off", 470, 74, 780, 250)),
        ("Fix", "Four actions, always in the same order.", crop("step4_fix", "04_fix_menu", 486, 440, 748, 340)),
        ("Set a rule and check it", "Before saving, a preview shows which requests it changes.",
         crop("step5_rule", "05_rule_editor", 1022, 120, 416, 470)),
        ("The rule applies next time", "The memory is left out, and the answer says so.",
         crop("step6_applied", "07_rule_applied", 470, 552, 780, 108)),
    ]
    cells = []
    for i, (title, text, c) in enumerate(steps, 1):
        cells.append(f'<div class="step"><div class="frame"><img src="{c["src"]}" alt=""></div>'
                     f'<p class="step-title"><span class="num">{i}</span>{title}</p><p class="step-text">{text}</p></div>')
    f["storyboard"] = f'<div class="storyboard">{"".join(cells)}</div>'

    # Figure 4: the rule editor, from the Fix menu
    menu = crop("fig_fix_menu", "04_fix_menu", 493, 446, 742, 334)
    ed = crop("fig5_rule_editor_source", "05_rule_editor", 1020, 0, 420, 900)
    s = 470 / ed["h"]
    ed_left = 300

    def ey(css_y: float) -> float:
        return css_y * s + 4

    labels = []
    for text, key, part in [("<b>Choose:</b> three suggestions, narrow to broad", "cards", 0.5),
                            ("<b>Or write your own</b>", "own", 0.5),
                            ("<b>Who is this for?</b> optional", "who", 0.5),
                            ("<b>Check:</b> requests the rule would stop and keep using it for; “Wrong?” rewords it",
                             "preview", 0.22)]:
        b = b5[key]
        y = b["y"] + b["height"] * part
        labels.append(f'<div class="callout" style="left:{ed_left + 420 * s + 22}px;top:{ey(y) - 8}px;width:136px">'
                      f'{text}</div>')
        labels.append(f'<line x1="{ed_left + 420 * s + 18}" y1="{ey(y)}" x2="{ed_left + (b["x"] + b["width"] - 1020) * s - 4}"'
                      f' y2="{ey(y)}" stroke="{BLUE}" stroke-width="1.2"/><circle cx="{ed_left + (b["x"] + b["width"] - 1020) * s - 4}"'
                      f' cy="{ey(y)}" r="3" fill="{BLUE}"/>')
    callouts = "".join(x for x in labels if x.startswith("<div"))
    shapes = "".join(x for x in labels if not x.startswith("<div"))
    menu_w = 260
    menu_h = menu["h"] * menu_w / menu["w"]
    row_y = 40 + (BOXES["04_fix_menu"]["menu"]["y"] + 155 - 446) * menu_w / menu["w"]  # "Not for things like this"
    f["rules"] = (
        f'<div class="annot" style="height:{470 + 8}px">'
        f'<img src="{menu["src"]}" alt="" style="position:absolute;left:0;top:40px;width:{menu_w}px;height:{menu_h:.1f}px">'
        f'<p class="callout" style="left:0;top:{40 + menu_h + 10}px;width:{menu_w}px">The Fix menu. '
        f'<b>Not for things like this</b> opens the rule editor.</p>'
        f'<img src="{ed["src"]}" alt="" style="position:absolute;left:{ed_left}px;top:4px;width:{420 * s:.1f}px;height:470px;'
        f'border:1px solid {LINE}">{callouts}'
        f'<svg width="680" height="480" style="position:absolute;left:0;top:0" aria-hidden="true">{shapes}'
        f'<polyline points="{menu_w - 70},{row_y:.1f} {ed_left - 6},{row_y:.1f}" fill="none" stroke="{BLUE}" stroke-width="1.6"/>'
        f'<path d="M{ed_left - 6},{row_y - 4:.1f} L{ed_left},{row_y:.1f} L{ed_left - 6},{row_y + 4:.1f} Z" fill="{BLUE}"/></svg></div>'
    )

    # Figure 5: the three versions under the same kind of answer
    v1 = crop("version1_under_answer", "10_version1", 470, 482, 780, 118)
    v2 = crop("version2_memories_used", "09_version2", 470, 386, 780, 302)
    v3 = crop("version3_what_changed", "02_effects", 470, 318, 780, 404)
    rows = [("Version 1", "Memory used silently. Only Copy under the answer.", v1),
            ("Version 2", "Names of the memories used, with Edit and Remove.", v2),
            ("Version 3 · Scoped Memory", "What each memory changed, a Use switch, Fix, and rules.", v3)]
    f["versions"] = '<div class="versions">' + "".join(
        f'<div class="vrow"><div class="vtext"><p class="vname">{n}</p><p>{t}</p></div>'
        f'<div class="frame"><img src="{c["src"]}" alt=""></div></div>' for n, t, c in rows) + "</div>"

    # Figure 7: the study session, with real screens
    shots = [("Consent", crop("study_welcome", "13_study_welcome", 400, 60, 640, 500)),
             ("Your facts", crop("study_facts", "14_study_facts", 400, 60, 640, 500)),
             ("Your requests, with private notes", crop("study_requests", "15_study_requests", 400, 60, 640, 500)),
             ("A request in Version 2, rated for fit", crop("study_task", "16_study_task", 470, 40, 780, 690))]
    f["study_screens"] = '<div class="grid4">' + "".join(
        f'<div class="cell"><div class="frame tall"><img src="{c["src"]}" alt=""></div><p class="step-text">{t}</p></div>'
        for t, c in shots) + "</div>"

    # Figure 8: tools for the researcher
    for name in ("08_settings_dialog", "11_researcher_panel", "12_prompts_dialog"):
        Image.open(RAW / f"{name}.png").save(EDITED / f"{name.split('_', 1)[1]}.png")
    tools = [("Settings: version and model", "screenshots/edited/settings_dialog.png"),
             ("Researcher panel (Ctrl+Shift+Y)", "screenshots/edited/researcher_panel.png"),
             ("Every prompt, editable and checked", "screenshots/edited/prompts_dialog.png")]
    f["tools"] = '<div class="grid3">' + "".join(
        f'<div class="cell"><div class="frame tall"><img src="{src}" alt=""></div><p class="step-text">{t}</p></div>'
        for t, src in tools) + "</div>"
    return f


# ---------- Diagrams (inline SVG; text uses the page fonts) ----------
def box(x, y, w, h, title, sub="", fill="#FCFBF8", stroke=INK, dash=False, title_color=INK, sub_color=SOFT):
    d = ' stroke-dasharray="5 4"' if dash else ""
    t = f'<text x="{x + w / 2}" y="{y + (h / 2 - 2 if sub else h / 2 + 4)}" text-anchor="middle" class="bt" fill="{title_color}">{html.escape(title)}</text>'
    s = (f'<text x="{x + w / 2}" y="{y + h / 2 + 13}" text-anchor="middle" class="bs" fill="{sub_color}">{html.escape(sub)}</text>'
         if sub else "")
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill}" stroke="{stroke}" stroke-width="1.3"{d}/>{t}{s}'


def arrow(points, color=INK, dash=False, head=True):
    d = " ".join(f"{x},{y}" for x, y in points)
    dash_attr = ' stroke-dasharray="5 4"' if dash else ""
    marker = ' marker-end="url(#ah)"' if head else ""
    return f'<polyline points="{d}" fill="none" stroke="{color}" stroke-width="1.4"{dash_attr}{marker}/>'


DEFS = (f'<defs><marker id="ah" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        f'<path d="M0,0 L10,5 L0,10 z" fill="{INK}"/></marker></defs>')


def overview_svg() -> str:
    """Three tiers: what the person sees, what the server does, the models it calls."""
    w = 680
    out = [DEFS]
    tiers = [(0, "In the browser", ["Chat", "Your memories", "What memory changed", "Rule editor", "Study screens",
                                    "Researcher panel"]),
             (150, "On the server", ["Memories per participant", "Retrieval (a few per request)", "Rule matching",
                                     "Answers without each memory", "Effect lines", "Prompts and event log"]),
             (300, "On Aleph (Vulcan)", ["Assistant model", "Helper calls: retrieval, comparison, rules"])]
    for y, name, chips in tiers:
        out.append(f'<rect x="0" y="{y}" width="{w}" height="110" rx="10" fill="#FCFBF8" stroke="{LINE}"/>')
        out.append(f'<text x="14" y="{y + 24}" class="tier">{name}</text>')
        n = len(chips)
        cw = (w - 28 - (n - 1) * 8) / n
        for i, chip in enumerate(chips):
            x = 14 + i * (cw + 8)
            fill = "#E3EBF7" if name != "On Aleph (Vulcan)" else "#ECEAE4"
            out.append(f'<rect x="{x:.1f}" y="{y + 40}" width="{cw:.1f}" height="54" rx="6" fill="{fill}"/>')
            words = chip.split(" ")
            mid = (len(words) + 1) // 2
            lines = [" ".join(words[:mid]), " ".join(words[mid:])] if len(chip) > 18 else [chip]
            for j, line in enumerate(lines):
                ty = y + 40 + 27 + (j - (len(lines) - 1) / 2) * 15 + 4
                out.append(f'<text x="{x + cw / 2:.1f}" y="{ty:.1f}" text-anchor="middle" class="chip">{html.escape(line)}</text>')
    for y in (110, 260):
        out.append(arrow([(w / 2 - 30, y + 4), (w / 2 - 30, y + 36)]))
        out.append(arrow([(w / 2 + 30, y + 36), (w / 2 + 30, y + 4)]))
    out.append(f'<text x="{w / 2 + 44}" y="132" class="small">requests, edits, events</text>')
    out.append(f'<text x="{w / 2 + 44}" y="282" class="small">one model per request</text>')
    return f'<svg viewBox="0 0 {w} 410" width="{w}" height="410" role="img" aria-label="System overview">{"".join(out)}</svg>'


def pipeline_svg() -> str:
    """What happens for one request."""
    bw, bh = 116, 54
    xs = [0, 141, 282, 423, 564]
    y_mid, y_top, y_bot, y_ctl = 110, 30, 190, 262
    out = [DEFS,
           f'<text x="{xs[0] + bw / 2}" y="76" text-anchor="middle" class="bt">Request</text>',
           arrow([(xs[0] + bw / 2, 82), (xs[0] + bw / 2, y_mid)]),
           box(xs[0], y_mid, bw, bh, "1 · Rules", "skip covered memories"),
           box(xs[1], y_mid, bw, bh, "2 · Retrieval", "keep relevant ones"),
           box(xs[2], y_top, bw, bh, "3 · Answer", "streamed to the person", fill="#E3EBF7", stroke=BLUE),
           box(xs[2], y_bot, bw, bh, "3 · Without each", "one answer per memory"),
           box(xs[3], y_bot, bw, bh, "4 · Compare", "one call per memory"),
           box(xs[4], y_mid, bw, bh, "5 · Effect lines", "what each changed", fill="#E3EBF7", stroke=BLUE),
           box(xs[4], y_ctl, bw, bh, "6 · Controls", "Use · Fix · rules"),
           arrow([(xs[0] + bw, y_mid + bh / 2), (xs[1], y_mid + bh / 2)]),
           arrow([(xs[1] + bw, y_mid + bh / 2), (xs[2] - 12, y_mid + bh / 2), (xs[2] - 12, y_top + bh / 2), (xs[2], y_top + bh / 2)]),
           arrow([(xs[2] - 12, y_mid + bh / 2), (xs[2] - 12, y_bot + bh / 2), (xs[2], y_bot + bh / 2)]),
           arrow([(xs[2] + bw, y_top + bh / 2), (xs[4] + bw / 2, y_top + bh / 2), (xs[4] + bw / 2, y_mid)]),
           arrow([(xs[2] + bw, y_bot + bh / 2), (xs[3], y_bot + bh / 2)]),
           arrow([(xs[3] + bw, y_bot + bh / 2), (xs[4] - 12, y_bot + bh / 2), (xs[4] - 12, y_mid + bh / 2), (xs[4], y_mid + bh / 2)]),
           arrow([(xs[2] + bw / 2, y_top + bh), (xs[2] + bw / 2, 158), (xs[3] + bw / 2, 158), (xs[3] + bw / 2, y_bot)], dash=True),
           f'<text x="{xs[2] + bw / 2 + 8}" y="152" class="small">the answer</text>',
           arrow([(xs[4] + bw / 2, y_mid + bh), (xs[4] + bw / 2, y_ctl)]),
           arrow([(xs[4], y_ctl + 36), (xs[0] + bw / 2, y_ctl + 36), (xs[0] + bw / 2, y_mid + bh)], color=BLUE, dash=True),
           f'<text x="{xs[1]}" y="{y_ctl + 52}" class="small" fill="{BLUE}">a saved rule applies from the next request</text>',
           f'<text x="{xs[2] + bw / 2}" y="{y_bot + bh + 14}" text-anchor="middle" class="small">in parallel with the answer</text>']
    return f'<svg viewBox="0 0 680 320" width="680" height="320" role="img" aria-label="What happens for one request">{"".join(out)}</svg>'


def session_svg() -> str:
    """One Study 2 session."""
    out = [DEFS]
    steps = ["Consent", "Your facts", "Your requests", "Prediction"]
    w, h, gap = 152, 50, 24
    for i, s in enumerate(steps):
        x = i * (w + gap)
        out.append(box(x, 0, w, h, f"{i + 1} · {s}"))
        if i:
            out.append(arrow([(x - gap, h / 2), (x, h / 2)]))
    out.append(arrow([(3 * (w + gap) + w / 2, h), (3 * (w + gap) + w / 2, 70), (110, 70), (110, 90)]))
    vw = 270
    for j, (name, x) in enumerate([("5 · First version", 0), ("6 · Second version", vw + 30)]):
        out.append(f'<rect x="{x}" y="90" width="{vw}" height="118" rx="8" fill="#E3EBF7" stroke="{BLUE}" stroke-width="1.3"/>')
        out.append(f'<text x="{x + 14}" y="112" class="bt">{name}</text>')
        for k, line in enumerate(["Tutorial, then a practice request with an", "example person’s memories",
                                  "6 of their own requests, each rated for fit", "A short questionnaire"]):
            bullet = "" if k == 1 else "• "
            indent = 22 if k == 1 else 14
            out.append(f'<text x="{x + indent}" y="{136 + k * 18}" class="bs" fill="{INK}">{bullet}{html.escape(line)}</text>')
        if j:
            out.append(arrow([(vw, 149), (vw + 30, 149)]))
    out.append(arrow([(2 * vw + 30, 149), (2 * vw + 44, 149)]))
    out.append(box(2 * vw + 44, 124, 680 - 2 * vw - 44, 50, "7 · Thanks"))
    out.append(f'<text x="0" y="234" class="small">Version order and request sets are counterbalanced. Each version starts '
               f'from the participant’s own facts, with no rules.</text>')
    return f'<svg viewBox="0 0 680 242" width="680" height="242" role="img" aria-label="One study session">{"".join(out)}</svg>'


# ---------- The report ----------
CSS = f"""
@page {{ size: Letter; margin: 0.6in 0.65in 0.65in; }}
* {{ box-sizing: border-box; }}
body {{ margin: 0; font-family: 'IBM Plex Sans', Arial, sans-serif; font-size: 10.5pt; line-height: 1.5; color: {INK}; }}
.page {{ width: 680px; margin: 0 auto; }}
h1 {{ font-family: 'Source Serif 4', Georgia, serif; font-size: 28pt; line-height: 1.1; margin: 0 0 6px; font-weight: 600; }}
h2 {{ font-family: 'Source Serif 4', Georgia, serif; font-size: 16pt; margin: 22px 0 6px; font-weight: 600; break-after: avoid; }}
p {{ margin: 0 0 8px; }}
.meta {{ color: {SOFT}; margin-bottom: 14px; }}
.lede {{ font-size: 12pt; line-height: 1.5; }}
figure {{ margin: 14px 0 16px; break-inside: avoid; background: #fff; padding: 2px 0; }}
figcaption {{ font-size: 9pt; color: {SOFT}; margin-top: 6px; line-height: 1.45; }}
figcaption b {{ color: {INK}; }}
.annot {{ position: relative; width: 680px; }}
.callout {{ position: absolute; font-size: 8.5pt; line-height: 1.3; color: {INK}; margin: 0; }}
.callout b {{ color: {BLUE}; }}
.frame {{ background: #F6F5F1; border: 1px solid {LINE}; border-radius: 6px; display: flex; align-items: center;
         justify-content: center; overflow: hidden; }}
.frame img {{ max-width: 100%; max-height: 100%; object-fit: contain; display: block; }}
.storyboard {{ display: grid; grid-template-columns: 1fr 1fr; gap: 14px 16px; }}
.storyboard .frame {{ height: 150px; padding: 6px; }}
.step-title {{ font-weight: 600; margin: 6px 0 0; display: flex; align-items: center; gap: 6px; font-size: 10pt; }}
.num {{ display: inline-flex; width: 18px; height: 18px; border-radius: 50%; background: {BLUE}; color: #fff;
        font-size: 8pt; align-items: center; justify-content: center; flex: none; }}
.step-text {{ font-size: 9pt; color: {SOFT}; margin: 2px 0 0; line-height: 1.4; }}
.versions {{ display: flex; flex-direction: column; gap: 10px; }}
.vrow {{ display: grid; grid-template-columns: 170px 1fr; gap: 14px; align-items: center; }}
.vrow .frame {{ padding: 6px; }}
.vname {{ font-weight: 600; margin: 0; }}
.vtext p:last-child {{ font-size: 9pt; color: {SOFT}; margin: 2px 0 0; }}
.grid4 {{ display: grid; grid-template-columns: repeat(2, 1fr); gap: 12px 16px; }}
.grid4 .frame.tall {{ height: 240px; }}
.grid3 {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 12px; }}
.frame.tall {{ height: 200px; padding: 6px; }}
svg text {{ font-family: 'IBM Plex Sans', Arial, sans-serif; }}
.bt {{ font-size: 10.5px; font-weight: 600; }}
.bs {{ font-size: 9.5px; }}
.chip {{ font-size: 9.5px; fill: {INK}; }}
.tier {{ font-size: 11px; font-weight: 600; fill: {SOFT}; letter-spacing: .5px; text-transform: uppercase; }}
.small {{ font-size: 9.5px; fill: {SOFT}; }}
ul {{ margin: 0 0 8px; padding-left: 18px; }}
li {{ margin-bottom: 3px; }}
.keep {{ break-inside: avoid; }}
"""


def report_html(f: dict[str, str]) -> str:
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<title>Scoped Memory: proof of concept and workflow</title>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Source+Serif+4:wght@400..700&family=IBM+Plex+Sans:wght@400;600&display=swap">
<style>{CSS}</style></head><body><div class="page">

<h1>Scoped Memory</h1>
<p class="meta">Progress report: proof of concept and workflow · November 2, 2026 · Tanzim Hossain Romel</p>
<p class="lede">Assistants that remember people use those memories everywhere, even where they do not fit: a true
fact about someone’s kids reshapes a plan for an evening the kids are not part of. Scoped Memory shows, under each
answer, what each memory changed, and lets people turn a memory off for that answer or set a rule for when not to use it.
A working prototype now covers the full workflow and the study harness around it.</p>

<figure id="fig-teaser">{f["teaser"]}
<figcaption><b>Figure 1.</b> Asked to “plan a Saturday evening,” the assistant used the memory “Has two young kids”
to plan a family evening. Under the answer, each memory that changed it gets one line, a switch and a Fix menu.
Live capture from the prototype with an example person’s ten memories.</figcaption></figure>

<h2>System overview</h2>
<p>The prototype is a ChatGPT-style web app. A small server keeps each participant’s memories, picks the few relevant
to a request, and works out what each one changed by writing the answer again without it. Answers come from models on
Aleph, the Alliance’s inference service on Vulcan.</p>
<figure id="fig-overview">{overview_svg()}
<figcaption><b>Figure 2.</b> What runs where. Everything the participant sees is in the browser; memories, rules
and the event log stay on the study laptop.</figcaption></figure>

<h2>What happens for one request</h2>
<figure id="fig-pipeline">{pipeline_svg()}
<figcaption><b>Figure 3.</b> Rules first leave out memories they cover; retrieval keeps the relevant ones. While the
answer streams, the server writes the answer without each memory and compares the two, so the effect lines are ready
shortly after the answer. A saved rule feeds back into the next request.</figcaption></figure>

<h2>The workflow, step by step</h2>
<p>One continuous session in the prototype, from a request to a rule that applies next time.</p>
<figure id="fig-workflow">{f["storyboard"]}
<figcaption><b>Figure 4.</b> (1) The participant asks as they would anywhere. (2) The kids memory planned a family
evening. (3) Switching it off shows the answer without it, for this answer only. (4) Fix offers four corrections.
(5) “Not for things like this” opens the rule editor; here the rule is “Evenings out without the kids.” (6) On the next
evening-out request the memory is left out, and the panel says so. Captures from one session.</figcaption></figure>

<h2>Correcting a memory: from Fix to a rule</h2>
<figure id="fig-rules">{f["rules"]}
<figcaption><b>Figure 5.</b> The rule editor turns one correction into a rule in three moves: choose a situation,
check which requests it would change, save (the Save button sits below the preview). A rule never deletes or changes
the memory; it only says where not to use it, and it can be removed from the sidebar at any time.</figcaption></figure>

<h2>Three versions for the comparison study</h2>
<p>The same app runs in three versions. Only what sits under the answer changes; the chat, the memories, the model
and the response time stay the same, so differences come from the design idea.</p>
<figure id="fig-versions">{f["versions"]}
<figcaption><b>Figure 6.</b> Version 1 mirrors assistants that use memory silently; Version 2 mirrors ones that list
the memories an answer used; Version 3 is Scoped Memory. Each participant uses two of them.</figcaption></figure>

<h2>Study harness</h2>
<p>A session runs entirely in the app. The participant enters their own facts and everyday requests (each with a
private note on what is really going on), then uses two versions in counterbalanced order.</p>
<figure id="fig-session">{session_svg()}
<figcaption><b>Figure 7.</b> One session, as the participant moves through it.</figcaption></figure>
<figure id="fig-study-screens">{f["study_screens"]}
<figcaption><b>Figure 8.</b> Study screens from a test session: consent, the participant’s facts, their requests
with private notes, and a request inside a version, followed by a fit rating.</figcaption></figure>
<figure id="fig-tools">{f["tools"]}
<figcaption><b>Figure 9.</b> Researcher tools, hidden from participants: the version and model, the session controls
(start or resume, move between steps, export the log), and an editor for every prompt the app sends.</figcaption></figure>

<h2>Status and next steps</h2>
<ul>
<li><b>Built:</b> the chat with memory, effect lines and the Use switch, the Fix menu and rule editor, the three
versions, the full study harness with per-participant data and export, and an editable prompt set. The code is in a
private repository with tests that run on every change.</li>
<li><b>Next:</b> check effect lines and rules by hand against the captured answers; replace the placeholder consent
text and questionnaire items; then usability rounds on November 13, 17 and 20 before the first participants.</li>
<li><b>Known limits:</b> the change highlight still marks most of an answer when a memory is switched off, because
the alternative answer is written from scratch; and one study session runs at a time.</li>
</ul>
</div></body></html>"""


def main() -> None:
    FIGURES.mkdir(exist_ok=True)
    figures = build_figures()
    # Keep each heading with its intro text and first figure, so no heading is stranded at a page bottom.
    page_html = re.sub(r"(<h2>.*?</figure>)", r'<div class="keep">\1</div>', report_html(figures), flags=re.S)
    (HERE / "report.html").write_text(page_html)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 900, "height": 1200}, device_scale_factor=3)
        page.goto((HERE / "report.html").as_uri())
        page.wait_for_load_state("networkidle")
        page.evaluate("document.fonts.ready")
        page.pdf(path=str(HERE / "scoped-memory-progress-report.pdf"), format="Letter", print_background=True,
                 prefer_css_page_size=True)
        for fig in page.locator("figure").all():
            fig_id = fig.get_attribute("id").removeprefix("fig-")
            fig.screenshot(path=str(FIGURES / f"{fig_id}.png"))
        browser.close()
    print("wrote report.html, scoped-memory-progress-report.pdf,", len(list(FIGURES.glob("*.png"))), "figures")


if __name__ == "__main__":
    main()
