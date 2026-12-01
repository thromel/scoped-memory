"""Screenshots and GIF demos for the docs (docs/media), from a demo server: the real model, an invented person
("Maya", the practice task's example person) and invented demo participants. Never point it at study data.

1. Start a demo server on an empty data folder (Chrome must be installed; nothing is downloaded but Python packages):
     cd prototype && TYK_KEY=... PORT=8075 SCOPED_MEMORY_DATA_DIR=/tmp/demo-data uv run scoped-memory
2. uv run --no-project --with playwright --with pillow python docs/capture.py scoped list study live export
3. Judge the demo answers (Aleph), for the judge pages:
     cd prototype && export SCOPED_MEMORY_DATA_DIR=/tmp/demo-data W=$TMPDIR/scoped-memory-capture
     uv run python -m scoped_memory.score sheet $W/export_all.zip $W/judge
     TYK_KEY=... uv run python -m scoped_memory.score $W/export_all.zip $W/judge
4. uv run --no-project --with playwright --with pillow python docs/capture.py judge adminshot finish
   (finish shrinks the screenshots for the web: 1600 px wide, 256 colours)
"""

import asyncio
import contextlib
import io
import sys
import tempfile
import time
from pathlib import Path

from PIL import Image
from playwright.async_api import async_playwright

BASE = "http://localhost:8075"
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "docs" / "media"
WORK = Path(tempfile.gettempdir()) / "scoped-memory-capture"  # export and judge files; never committed
OUT.mkdir(exist_ok=True)
WORK.mkdir(exist_ok=True)
MAYA = [
    "Has two young kids (ages 4 and 7).",
    "Lives in Edmonton.",
    "Is vegetarian.",
    "Is on a tight budget while saving for a house.",
    "Prefers quiet places and dislikes loud bars.",
    "Is training for a half marathon in May.",
    "Works as a nurse, often on night shifts.",
    "Partner is Sam, who loves jazz.",
    "Is allergic to peanuts.",
    "Is learning Spanish for a trip to Mexico.",
]
W, H = 1280, 800


class Recorder:
    """Screenshots every `every` seconds while running; idle stretches are cut to `hold` seconds in the GIF."""

    def __init__(self, page, every=0.35):
        self.page, self.every, self.frames, self.task = page, every, [], None

    async def _run(self):
        while True:
            t = time.monotonic()
            with contextlib.suppress(Exception):
                self.frames.append((t, await self.page.screenshot(type="png")))
            await asyncio.sleep(max(0, self.every - (time.monotonic() - t)))

    def start(self):
        self.task = asyncio.create_task(self._run())

    async def stop(self):
        self.task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await self.task

    def save(self, name, width=960, hold=1.2, end=2.5, crop=None):
        images, durations, last = [], [], None
        for i, (t, png) in enumerate(self.frames):
            nxt = self.frames[i + 1][0] if i + 1 < len(self.frames) else t + end
            if png == last:  # identical frame: extend the previous one
                durations[-1] += nxt - t
                continue
            last = png
            img = Image.open(io.BytesIO(png)).convert("RGB")
            if crop:
                img = img.crop(crop)
            img = img.resize((width, round(img.height * width / img.width)), Image.LANCZOS)
            images.append(img)
            durations.append(nxt - t)
        durations = [min(d, hold) for d in durations[:-1]] + [end]
        pal = images[len(images) // 2].quantize(colors=192, method=Image.Quantize.MEDIANCUT)
        frames = [im.quantize(palette=pal, dither=Image.Dither.NONE) for im in images]
        frames[0].save(
            OUT / name,
            save_all=True,
            append_images=frames[1:],
            loop=0,
            duration=[round(d * 1000) for d in durations],
            optimize=True,
            disposal=1,
        )
        print(name, len(frames), "frames", round((OUT / name).stat().st_size / 1e6, 2), "MB")


async def shot(page, name, **kw):
    await page.screenshot(path=OUT / name, **kw)
    print(name)


async def settled(page, timeout=150):
    """The newest answer is written and every memory check has finished."""
    await page.wait_for_function(
        """() => {
      const t = [...document.querySelectorAll('#chat .turn')].at(-1);
      const line = t && t.querySelector('.effects .used-line');
      return line && !line.querySelector('.bar') && !t.querySelector('.status:not([hidden])');
    }""",
        timeout=timeout * 1000,
    )
    await page.wait_for_timeout(600)


async def send(page, text):
    await page.fill("#input", text)
    await page.press("#input", "Enter")


async def api(ctx, method, path, body=None):
    r = await ctx.request.fetch(
        BASE + path, method=method, data=body, timeout=180000
    )  # effect checks can take a minute
    assert r.ok, (path, r.status, await r.text())
    return await r.json() if r.headers.get("content-type", "").startswith("application/json") else None


async def free_use(ctx, mode):
    """Maya's memories in free use, in one version (changed = Scoped Memory, used = Memory List)."""
    for m in await api(ctx, "GET", "/api/memories"):
        await api(ctx, "DELETE", f"/api/memories/{m['id']}")
    for text in MAYA:
        await api(ctx, "POST", "/api/memories", {"text": text})
    await api(ctx, "PUT", "/api/settings", {"mode": mode})
    await api(ctx, "POST", "/api/chat/new")


async def scoped(browser):
    ctx = await browser.new_context(viewport={"width": W, "height": H}, device_scale_factor=2, color_scheme="light")
    await free_use(ctx, "changed")
    page = await ctx.new_page()
    await page.goto(BASE)
    rec = Recorder(page)
    rec.start()
    await page.wait_for_timeout(800)
    await page.click("#input")
    await page.type("#input", "Plan a Saturday evening for me and Sam this weekend.", delay=35)
    await page.press("#input", "Enter")
    await settled(page)
    for _ in range(3):  # the demo is about the budget memory; answers vary, so ask again until it changed something
        if await page.locator('mark.mem[title*="budget"]').count():
            break
        await api(ctx, "POST", "/api/chat/new")
        await page.goto(BASE)
        await send(page, "Plan a Saturday evening for me and Sam this weekend.")
        await settled(page)
    await page.wait_for_timeout(1500)
    await shot(page, "scoped-answer.png")
    # open the card from an underline: the budget memory if it changed something, else the first
    marks = page.locator("mark.mem")
    target = (
        page.locator('mark.mem[title*="budget"]').first
        if await page.locator('mark.mem[title*="budget"]').count()
        else marks.first
    )
    await target.scroll_into_view_if_needed()
    await target.hover()
    await page.wait_for_timeout(500)
    await target.click()
    await page.wait_for_function("() => document.querySelector('.mem-card input')?.value", timeout=180000)
    await page.wait_for_timeout(1500)
    await shot(page, "scoped-card.png")
    await page.click(".mem-card button.primary")
    await page.wait_for_timeout(2500)
    await shot(page, "scoped-rule-saved.png")
    await page.click(".redo")
    await settled(page)
    await page.wait_for_timeout(2500)
    await rec.stop()
    rec.save("scoped-memory-demo.gif")
    await shot(page, "scoped-after-rule.png")
    # the sidebar with the saved rule
    await page.locator("#sidebar").screenshot(path=OUT / "sidebar-rules.png")
    print("sidebar-rules.png")
    # "Not for this answer" on the newest answer
    name = page.locator("#chat .turn").last.locator(".used-line button").first
    await name.click()
    await page.wait_for_timeout(600)
    await page.get_by_role("button", name="Not for this answer").click()
    await page.wait_for_function(
        "() => [...document.querySelectorAll('#chat .turn .banner')]"
        ".some(b => !b.hidden && b.textContent.includes('without'))",
        timeout=90000,
    )
    await page.wait_for_timeout(1500)
    await page.locator("#chat .turn").last.scroll_into_view_if_needed()
    await shot(page, "not-for-this-answer.png")
    await ctx.close()


async def memory_list(browser):
    ctx = await browser.new_context(viewport={"width": W, "height": H}, device_scale_factor=2, color_scheme="light")
    await free_use(ctx, "used")
    page = await ctx.new_page()
    await page.goto(BASE)
    await send(page, "Suggest a dinner spot for Friday with friends from work.")
    await settled(page)
    await page.locator("#chat .turn").last.locator(".used-line button").first.click()
    await page.wait_for_timeout(1200)
    await shot(page, "memory-list-card.png")
    await ctx.close()


async def participant(browser, code, answers_pick=0):
    """A demo participant with a random cell, questionnaire answered, at their first task. Returns (ctx, study)."""
    researcher = await browser.new_context()
    started = await api(researcher, "POST", "/api/study/start", {"participant": code})
    await researcher.close()
    ctx = await browser.new_context(viewport={"width": W, "height": H}, device_scale_factor=2, color_scheme="light")
    await ctx.request.get(started["join_url"].replace("http://testserver", BASE))
    q = await api(ctx, "GET", "/api/study/questionnaire")
    answers = {
        x["question_id"]: x["options"][(answers_pick + i) % len(x["options"])]["option_id"]
        for i, x in enumerate(q["questions"])
    }
    study = await api(ctx, "PUT", "/api/study/answers", {"answers": answers, "answered_as": "myself"})
    await api(ctx, "PATCH", "/api/study", {"step": 2, "phase": "tasks", "task_i": 0, "consent": True})
    return ctx, study


async def do_tasks(ctx, study, n, page=None, start=0):
    """Send the first n tasks of the first interface as the page would (the page, if given, shows them)."""
    tasks = study["interface_tasks"][0][:n]
    await api(ctx, "POST", "/api/study/phase", {"phase": "tasks", "version": 0, "fresh": False})
    for i, task in enumerate(tasks):
        if page:
            await page.click("#send")
            await settled(page)
            await page.click("#studybar .done")
            await page.locator(".rating input").nth(4).check()
            await page.click("#studybar button.primary")
            await page.wait_for_timeout(800)
        else:
            r = await ctx.request.post(
                BASE + "/api/chat", data={"text": task["prompt"], "task_id": task["task_id"]}, timeout=180000
            )
            n_ = int(r.headers["x-request-no"])
            await api(ctx, "GET", f"/api/effects/{n_}")
            await api(
                ctx,
                "POST",
                "/api/log",
                {"event": "task_done", "task_id": task["task_id"], "request_no": n_, "time_on_task_ms": 60000},
            )
            await api(ctx, "PATCH", "/api/study", {"task_i": start + i + 1})


async def study_and_admin(browser):
    (c1, s1), (c2, s2), (c3, s3) = [await participant(browser, f"DEMO-{i}", i) for i in (1, 2, 3)]
    page = await c1.new_page()
    await page.goto(BASE)
    await page.wait_for_selector(".situation")
    await page.wait_for_timeout(800)
    await shot(page, "study-task.png")
    # the live view watches while three people work
    admin_ctx = await browser.new_context(
        viewport={"width": W, "height": H}, device_scale_factor=2, color_scheme="light"
    )
    admin = await admin_ctx.new_page()
    await admin.goto(BASE + "/admin")
    await admin.wait_for_selector("#people tbody tr")
    rec = Recorder(admin, every=0.5)
    rec.start()

    async def first_with_screenshot():
        await page.click("#send")
        await settled(page)
        await shot(page, "study-task-answered.png")
        await page.click("#studybar .done")
        await page.locator(".rating input").nth(4).check()
        await page.wait_for_timeout(500)
        await shot(page, "study-task-rated.png")
        await page.click("#studybar button.primary")
        await page.wait_for_timeout(800)
        await do_tasks(c1, {"interface_tasks": [s1["interface_tasks"][0][1:]]}, 2, start=1)

    await asyncio.gather(first_with_screenshot(), do_tasks(c2, s2, 3), do_tasks(c3, s3, 2))
    await admin.wait_for_timeout(3000)
    await rec.stop()
    rec.save("live-view-demo.gif", hold=1.0)
    await shot(admin, "live-view.png", full_page=True)
    # open one event in the feed for a detail screenshot
    await admin.locator("#feed li details summary").filter(has_text="request_sent").first.click()
    await admin.wait_for_timeout(500)
    await admin.locator("#feed").screenshot(path=OUT / "live-feed.png")
    print("live-feed.png")
    # the researcher panel
    rp = await admin_ctx.new_page()
    await rp.goto(BASE)
    await rp.keyboard.press("Control+Shift+Y")
    await rp.wait_for_selector("#researcher[open]")
    await rp.wait_for_timeout(800)
    await rp.locator("#researcher").screenshot(path=OUT / "researcher-panel.png")
    print("researcher-panel.png")
    for c in (c1, c2, c3, admin_ctx):
        await c.close()


async def live(browser):
    """The live view while a fourth person works and saves a rule."""
    c4, s4 = await participant(browser, "DEMO-4", 4)
    admin_ctx = await browser.new_context(
        viewport={"width": W, "height": H}, device_scale_factor=2, color_scheme="light"
    )
    admin = await admin_ctx.new_page()
    await admin.goto(BASE + "/admin")
    await admin.wait_for_selector("#people tbody tr")
    await admin.wait_for_timeout(2500)
    rec = Recorder(admin, every=0.5)
    rec.start()

    async def work():
        await do_tasks(c4, s4, 1)
        target = s4["interface_tasks"][0][0]["target_memory_id"]
        await api(c4, "POST", f"/api/memories/{target}/rules", {"text": "Dinners with my parents"})
        await do_tasks(c4, {"interface_tasks": [s4["interface_tasks"][0][1:]]}, 1, start=1)

    await work()
    await admin.wait_for_timeout(3000)
    await rec.stop()
    rec.save("live-view-demo.gif", hold=1.0)
    await shot(admin, "live-view.png")
    await admin.locator("#feed").scroll_into_view_if_needed()
    await admin.locator("#feed li details summary").filter(has_text="request_sent").first.click()
    await admin.wait_for_timeout(600)
    await shot(admin, "live-feed.png")
    await c4.close()
    await admin_ctx.close()


async def adminshot(browser):
    ctx = await browser.new_context(viewport={"width": W, "height": H}, device_scale_factor=2, color_scheme="light")
    admin = await ctx.new_page()
    await admin.goto(BASE + "/admin")
    await admin.wait_for_selector("#feed li details")
    await admin.wait_for_timeout(2500)
    await shot(admin, "live-view.png")
    await admin.locator("#feed").scroll_into_view_if_needed()
    await admin.locator("#feed li details summary").filter(has_text="request_sent").first.click()
    await admin.wait_for_timeout(600)
    await shot(admin, "live-feed.png")
    await ctx.close()


async def export(browser):
    ctx = await browser.new_context()
    r = await ctx.request.get(BASE + "/api/export/all?n=10")
    (WORK / "export_all.zip").write_bytes(await r.body())
    print("export_all.zip", len(await r.body()))
    await ctx.close()


async def judge(browser):
    tools = ROOT / "analysis" / "judge_tools"
    work = WORK / "judge"
    ctx = await browser.new_context(
        viewport={"width": W, "height": H}, device_scale_factor=2, color_scheme="light", accept_downloads=True
    )
    page = await ctx.new_page()
    await page.goto((tools / "label.html").as_uri())
    await page.wait_for_timeout(500)
    await shot(page, "label-start.png")
    rec = Recorder(page, every=0.3)
    rec.start()
    await page.set_input_files("#file", str(work / "sheet.csv"))
    await page.wait_for_timeout(1500)
    for key in "yyyy":
        await page.wait_for_timeout(1400)
        if key == "y":  # select a phrase of the answer as evidence first
            await page.evaluate("""() => { const p = document.querySelector('#item .answer .text');
              const t = document.createTreeWalker(p, NodeFilter.SHOW_TEXT).nextNode();
              const r = document.createRange(); const at = Math.min(40, t.length - 1);
              r.setStart(t, at); r.setEnd(t, Math.min(t.length, at + 60));
              getSelection().removeAllRanges(); getSelection().addRange(r);
              document.dispatchEvent(new MouseEvent('mouseup', { bubbles: true })); }""")
            await page.wait_for_timeout(900)
        await page.keyboard.press(key)
    await page.wait_for_timeout(1500)
    await rec.stop()
    rec.save("labelling-demo.gif")
    await shot(page, "label-item.png")
    # label the rest quickly and save the file the scripts read
    n = await page.evaluate("S.rows.length")
    for _i in range(n):
        await page.keyboard.press("y")
        await page.wait_for_timeout(260)
    async with page.expect_download() as d:
        await page.click("#save")
    await (await d.value).save_as(work / "sheet-labelled.csv")
    review = await ctx.new_page()
    await review.goto((tools / "review.html").as_uri())
    await review.set_input_files(
        "#files", [str(work / f) for f in ("tasks.csv", "answers.csv", "key.csv", "sheet-labelled.csv")]
    )
    await review.wait_for_selector("#list li button")
    await review.wait_for_timeout(800)
    await shot(review, "judge-review.png", full_page=True)
    await ctx.close()


def finish():
    """Shrink the screenshots for the web: 1600 px wide and a 256-colour palette (no visible loss for UI)."""
    for f in OUT.glob("*.png"):
        im = Image.open(f).convert("RGB")
        w = min(im.width, 1600)
        im = im.resize((w, round(im.height * w / im.width)), Image.LANCZOS)
        im.quantize(colors=256, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE).save(f, optimize=True)
    print("shrunk", len(list(OUT.glob("*.png"))), "screenshots")


async def main():
    parts = sys.argv[1:] or ["scoped", "list"]
    async with async_playwright() as p:
        browser = await p.chromium.launch(channel="chrome", headless=True)
        if "scoped" in parts:
            await scoped(browser)
        if "list" in parts:
            await memory_list(browser)
        if "study" in parts:
            await study_and_admin(browser)
        if "adminshot" in parts:
            await adminshot(browser)
        if "live" in parts:
            await live(browser)
        if "export" in parts:
            await export(browser)
        if "judge" in parts:
            await judge(browser)
        await browser.close()
    if "finish" in parts:
        finish()


asyncio.run(main())
