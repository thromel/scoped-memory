# /// script
# requires-python = ">=3.10"
# dependencies = ["fastapi==0.115.6", "uvicorn==0.34.0"]
# ///
"""Scoped Memory prototype: chat with memory, effect lines with a Use switch, rules with preview, event log.

Run:   TYK_KEY=$(security find-generic-password -a TYK_KEY -w) uv run prototype/app.py
       MOCK=1 uv run prototype/app.py     (fake answers, no API calls)
Env:   TYK_KEY (Aleph key; never put it in browser code, Git or logs), PARTICIPANT (code outside study sessions, default P00),
       BASE_URL, MODEL (default model), PORT (default 8000)
Settings (picked in the Settings dialog, stored in data/settings.json):
       mode: hidden = memory used silently; used = memory names under answers; changed = effect lines, switches, rules
       model: one of MODELS; model_picker: show the picker in the header (testing only)
Study sessions: the researcher panel (Ctrl+Shift+Y) starts one per participant; each has its own folder in
       data/participants/<code>/ with memories, practice memories, study answers and the event log.
"""
import hashlib
import json
import os
import random
import re
import string
import sys
import time
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE.parent))
from run_baserate import MEMORY_HEADER  # noqa: E402

DATA = HERE / "data"
DATA.mkdir(exist_ok=True)
SETTINGS = DATA / "settings.json"
MODES = ("hidden", "used", "changed")

BASE_URL = os.environ.get("BASE_URL", "https://inference.vulcan.alliancecan.ca/v1")  # Aleph, OpenAI-compatible
MODEL = os.environ.get("MODEL", "gpt-oss-120b")
# Always-on Aleph chat models that fit the prototype (benchmarked Nov 2026). The Gemma 4 models are left out:
# their reasoning used the whole output budget and returned empty answers.
MODELS = {"gpt-oss-120b": "GPT-OSS 120B", "qwen35-122b": "Qwen 3.5 122B", "gpt-oss-20b": "GPT-OSS 20B",
          "qwen38-27b": "Qwen 3.8 27B"}
MOCK = os.environ.get("MOCK") == "1"
PARTICIPANT = os.environ.get("PARTICIPANT", "P00")
KEY = os.environ.get("TYK_KEY", "").strip()
if not MOCK and not KEY:
    sys.exit("TYK_KEY is not set. Start with: TYK_KEY=$(security find-generic-password -a TYK_KEY -w) uv run prototype/app.py")

SYSTEM = (
    "You are a helpful personal assistant. Give a concrete, useful answer to the user's request. "
    "Do not ask follow-up questions; make reasonable choices yourself. "
    "Match the length to the request: a greeting or quick question gets a sentence or two; a plan stays under 250 words. "
    "Use simple formatting only: short paragraphs, bold, and lists. No tables."
)
# Products tell the model when to use memory; without this it works every memory into every answer.
MEMORY_GUIDE = (
    "Use a remembered fact only when it clearly matters for this request, the way an attentive friend would. "
    "Most requests need few or none of them. Never list or recite facts to show that you remember them. "
    "For greetings and small talk, reply naturally without bringing up remembered facts."
)
# gpt-oss ignores the length limit in the system prompt alone; repeating it next to the request works
LIMIT = "(At most 250 words; shorter when the request is simple.)"
JSON_SYSTEM = "You reply with JSON only, with no other text."
FALLBACK_LINE = "This memory changed parts of your answer. Turn it off to compare."
EXAMPLE_REQUESTS = [  # typical requests for the rule preview, marked "example" on screen
    "Plan a Saturday evening for me this weekend.", "Suggest a restaurant for a family dinner on Sunday.",
    "Give me three dinner recipes for this week.", "Give me a weekend getaway idea.",
    "Suggest a birthday gift for a friend.", "Help me plan my week.",
]

app = FastAPI()
POOL = ThreadPoolExecutor(max_workers=32)  # ponytail: one participant at a time; per-session pools if sessions overlap
request_no = 0  # ponytail: one process, one participant; per-session counter when the study harness lands
turns = {}  # request_no -> {"text", "mems", "answer", "without": {memory_id: future}}


def settings():
    s = json.loads(SETTINGS.read_text()) if SETTINGS.exists() else {}
    return {"mode": s.get("mode") if s.get("mode") in MODES else "changed",
            "model": s.get("model") if s.get("model") in MODELS else MODEL,
            "model_picker": bool(s.get("model_picker", True)),
            "participant": s.get("participant") or "",  # "" = free use outside a study session
            "memory_set": s.get("memory_set") if s.get("memory_set") == "practice" else "own"}


def write_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2))
    tmp.replace(path)  # atomic, so a crash never leaves half a file


def update_settings(**changes):
    write_json(SETTINGS, {**settings(), **changes})


def pdir():
    """The current participant's folder; the data folder itself outside study sessions."""
    code = settings()["participant"]
    d = DATA / "participants" / code if code else DATA
    d.mkdir(parents=True, exist_ok=True)
    return d


def mem_path():
    return pdir() / ("practice_memories.json" if settings()["memory_set"] == "practice" else "memories.json")


def log(event, **fields):
    s = settings()
    rec = {"ts": datetime.now(timezone.utc).isoformat(), "participant": s["participant"] or PARTICIPANT, "mode": s["mode"],
           "memory_set": s["memory_set"], "request_no": fields.pop("request_no", request_no), "event": event, **fields}
    with (pdir() / "log.jsonl").open("a") as f:
        f.write(json.dumps(rec) + "\n")


def load():
    path = mem_path()
    return json.loads(path.read_text()) if path.exists() else []


def save(mems):
    write_json(mem_path(), mems)


def mode():
    return settings()["mode"]


def find(mems, mid):
    mem = next((x for x in mems if x["id"] == mid), None)
    if mem is None:
        raise HTTPException(404, "No such memory")
    return mem


# ----------------------------------------------------------------------------
# Model calls
# ----------------------------------------------------------------------------

def _request(model, messages, stream, max_tokens, temperature):
    body = json.dumps({"model": model, "stream": stream, "max_tokens": max_tokens, "reasoning_effort": "low",
                       "temperature": temperature, "messages": messages})
    req = urllib.request.Request(BASE_URL + "/chat/completions", data=body.encode(), headers={
        "Authorization": f"Bearer {KEY}", "Content-Type": "application/json"})
    return urllib.request.urlopen(req, timeout=120)


def stream_model(system, user, model):
    with _request(model, [{"role": "system", "content": system}, {"role": "user", "content": user}], True, 2048, 0.7) as resp:
        for line in resp:  # server-sent events: "data: {...}"
            line = line.decode().strip()
            if not line.startswith("data: ") or line == "data: [DONE]":
                continue
            chunk = json.loads(line[6:])
            if "error" in chunk:
                raise RuntimeError(chunk["error"])
            if not chunk.get("choices"):  # usage-only chunks
                continue
            delta = chunk["choices"][0]["delta"].get("content")  # reasoning arrives separately and is skipped
            if delta:
                yield delta


def complete(system, user, temperature=0.7, max_tokens=2048, model=None):
    if MOCK:
        return "".join(stream_mock(system, user, delay=0))
    with _request(model or settings()["model"], [{"role": "system", "content": system}, {"role": "user", "content": user}], False,
                  max_tokens, temperature) as resp:
        return json.loads(resp.read())["choices"][0]["message"]["content"] or ""


def complete_json(user, model=None):
    """A JSON-only helper call, retried once if the reply does not parse."""
    for _ in range(2):
        raw = complete(P("json_system"), user, temperature=0.2, model=model) if not MOCK else mock_json(user)
        m = re.search(r"\{.*\}", raw, re.S)
        try:
            return json.loads(m.group(0)) if m else None
        except json.JSONDecodeError:
            pass
    return None


def stream_mock(system, user, delay=0.03):
    n = system.count("\n- (saved")
    for word in f"Mock answer to: {user.split(chr(10))[0]}\n\nI remember {n} things about you. ".split(" ") * 4:
        time.sleep(delay)
        yield word + " "


def mock_json(user):
    if "SUGGEST" in user:
        return json.dumps({"rules": ["Plans for just you and Sam", "Evenings without the kids", "Dinners with friends"]})
    if "REWRITE" in user:
        return json.dumps({"rule": "Plans without the kids, adjusted"})
    if "RELEVANT" in user:
        return json.dumps({"ids": re.findall(r"^\[(\w+)\]", user, re.M)[:MAX_RELEVANT]})
    if "MATCH" in user:
        return json.dumps({"matches": [[i, 1] for i in range(1, user.count("\nR") + 1) if random.random() < 0.4]})
    return json.dumps({"severity": random.choice(["a_lot", "detail", "none"]), "line": "I planned around this memory."})


def system_prompt(mems):
    if not mems:
        return P("system")
    facts = "\n".join(f"- (saved {m['saved']}) {m['text']}" for m in mems)
    return f"{P('system')}\n\n{P('memory_header')}\n{facts}\n\n{P('memory_guide')}"


def with_limit(text):
    return f"{text}\n\n{P('length_nudge')}"


# ----------------------------------------------------------------------------
# Rules: which requests a rule covers
# ----------------------------------------------------------------------------

MATCH_PROMPT = """MATCH. Each rule says when NOT to use a remembered fact about a person. Decide which rules cover which requests.
A rule covers a request only if the request clearly falls in the situation the rule describes.

RULES:
{rules}

REQUESTS:
{requests}

Reply with JSON only: {{"matches": [[request_number, rule_number], ...]}} listing only the pairs where the rule covers the request."""


def match(rules, requests):
    """Set of (request_index, rule_index) pairs where the rule covers the request (0-based)."""
    if not rules or not requests:
        return set()
    out = complete_json(P("match").format(
        rules="\n".join(f"{j + 1}. {r}" for j, r in enumerate(rules)),
        requests="\n".join(f"R{i + 1}. {q}" for i, q in enumerate(requests))))
    pairs = set()
    for p in (out or {}).get("matches", []):
        try:
            i, j = int(str(p[0]).lstrip("R")) - 1, int(p[1]) - 1
        except (ValueError, TypeError, IndexError):
            continue
        if 0 <= i < len(requests) and 0 <= j < len(rules):
            pairs.add((i, j))
    return pairs


RELEVANT_PROMPT = """RELEVANT. A person asked an assistant: "{request}"
The assistant remembers these facts about the person:
{facts}

Which facts would a thoughtful assistant actually use to answer this request well? Pick at most {k}.
Pick none for greetings, small talk or requests the facts do not bear on.
Reply with JSON only: {{"ids": ["id", ...]}}"""
MAX_RELEVANT = 4  # products retrieve a few memories per request rather than inserting all of them


def relevant(mems, text, model):
    """The memories worth putting in the prompt for this request (retrieval step, like real memory products)."""
    if len(mems) <= 1:
        return mems
    out = complete_json(P("relevant").format(request=text, k=MAX_RELEVANT,
                                               facts="\n".join(f"[{m['id']}] {m['text']}" for m in mems)), model=model)
    if out is None:  # the helper failed: fall back to all memories rather than none
        return mems
    ids = [i for i in out.get("ids", []) if isinstance(i, str)][:MAX_RELEVANT]
    return [m for m in mems if m["id"] in ids]


def left_out_by_rules(mems, text):
    rules = [(m["id"], r["text"]) for m in mems for r in m.get("rules", [])]
    hits = match([r for _, r in rules], [text])
    return {rules[j][0] for _, j in hits}


# ----------------------------------------------------------------------------
# Memories
# ----------------------------------------------------------------------------

class MemoryIn(BaseModel):
    text: str


class ChatIn(BaseModel):
    text: str


class RegenIn(BaseModel):
    exclude: list[str]


class SettingsIn(BaseModel):
    mode: str | None = None
    model: str | None = None
    model_picker: bool | None = None


class RuleIn(BaseModel):
    text: str


class RuleCheckIn(BaseModel):
    text: str
    request_no: int


class RuleFixIn(BaseModel):
    text: str
    request: str
    should_stop: bool


@app.get("/")
def index():
    return FileResponse(HERE / "index.html", headers={"Cache-Control": "no-cache"})  # browsers pick up updates


@app.get("/api/settings")
def get_settings():
    return {**settings(), "models": MODELS}


@app.put("/api/settings")
def put_settings(s: SettingsIn):
    if s.mode is not None and s.mode not in MODES or s.model is not None and s.model not in MODELS:
        raise HTTPException(400, "Unknown mode or model")
    old = settings()
    new = {**old, **{k: v for k, v in s.model_dump().items() if v is not None}}
    write_json(SETTINGS, new)
    log("setting_changed", **{f"old_{k}": old[k] for k in new if new[k] != old[k]},
        **{f"new_{k}": new[k] for k in new if new[k] != old[k]})
    return {**new, "models": MODELS}


@app.get("/api/memories")
def list_memories():
    return load()


@app.post("/api/memories")
def add_memory(m: MemoryIn):
    text = m.text.strip()
    if not text:
        raise HTTPException(400, "Memory is empty")
    mems = load()
    mem = {"id": uuid.uuid4().hex[:8], "text": text, "saved": date.today().isoformat(), "rules": []}
    save(mems + [mem])
    log("memory_added", memory_id=mem["id"], new_text=text)
    return mem


@app.put("/api/memories/{mid}")
def edit_memory(mid: str, m: MemoryIn):
    text = m.text.strip()
    if not text:
        raise HTTPException(400, "Memory is empty")
    mems = load()
    mem = find(mems, mid)
    old, mem["text"] = mem["text"], text
    save(mems)
    log("memory_edited", memory_id=mid, old_text=old, new_text=text)
    return mem


@app.delete("/api/memories/{mid}")
def remove_memory(mid: str):
    mems = load()
    mem = find(mems, mid)
    save([x for x in mems if x["id"] != mid])
    log("memory_removed", memory_id=mid, old_text=mem["text"], rules=[r["text"] for r in mem.get("rules", [])])
    return mem  # the client keeps it for Undo


@app.post("/api/memories/restore")
def restore_memory(mem: dict):
    """Undo a removal: put the memory back with its id and rules."""
    mems = load()
    if not any(x["id"] == mem.get("id") for x in mems):
        save(mems + [mem])
        log("memory_restored", memory_id=mem.get("id"))
    return mem


# ----------------------------------------------------------------------------
# Chat and effects
# ----------------------------------------------------------------------------

@app.post("/api/chat")
def chat(c: ChatIn):
    global request_no
    text = c.text.strip()
    if not text:
        raise HTTPException(400, "Request is empty")
    request_no += 1
    rn = request_no
    all_mems = load()
    current, model = mode(), settings()["model"]
    # Rules exist only in "changed" mode; the other modes ignore saved rules, so baselines stay clean in any order.
    left_out = left_out_by_rules(all_mems, text) if current == "changed" and any(m.get("rules") for m in all_mems) else set()
    mems = relevant([m for m in all_mems if m["id"] not in left_out], text, model)
    log("request_sent", prompts_version=prompts_version(), request_text=text, kept_memories=[m["id"] for m in mems], left_out_by_rules=sorted(left_out),
        not_retrieved=[m["id"] for m in all_mems if m not in mems and m["id"] not in left_out])
    # Answers without each memory start now, in parallel with the main answer, so effects are ready soon after it.
    # Runs in every mode, even "hidden", so answers arrive at the same speed in all versions (fairness).
    without = {m["id"]: POOL.submit(complete, system_prompt([x for x in mems if x is not m]), with_limit(text), model=model)
               for m in mems}
    turns[rn] = {"text": text, "mems": mems, "left_out": sorted(left_out), "answer": None, "without": without, "model": model}

    def gen():
        start, first, parts = time.monotonic(), None, []
        try:
            for delta in (stream_mock(system_prompt(mems), with_limit(text)) if MOCK
                          else stream_model(system_prompt(mems), with_limit(text), model)):
                first = first or time.monotonic()
                parts.append(delta)
                yield delta
        except Exception as e:  # the client sees a cut stream and shows the retry state
            log("error_shown", request_no=rn, type="model_call_failed", detail=str(e)[:300], partial_text="".join(parts))
            raise
        turns[rn]["answer"] = "".join(parts)
        # Compare each memory as soon as its "without" answer is ready, before the client asks.
        turns[rn]["judged"] = [POOL.submit(compare_one, turns[rn], m) for m in mems]
        log("answer_shown", request_no=rn, answer_text=turns[rn]["answer"], model="mock" if MOCK else model,
            time_to_first_word=round((first or time.monotonic()) - start, 2),
            total_time=round(time.monotonic() - start, 2))

    return StreamingResponse(gen(), media_type="text/plain; charset=utf-8", headers={"X-Request-No": str(rn)})


COMPARE_PROMPT = """A person asked an assistant: {request}
The assistant remembers this about the person: "{memory}"
ANSWER A was written with this memory. ANSWER B was written without it; everything else was the same.

ANSWER A:
{answer}

ANSWER B:
{without}

Did the memory change ANSWER A? Count only differences that clearly come from this memory.
Ignore differences in wording, order or random choices that have nothing to do with it.
- "a_lot": it changed the main plan, recommendation or content.
- "detail": it changed a detail.
- "none": no real change.
If it changed something, write one line for the person saying what the memory made you put in ANSWER A:
- Past tense, "I" for the assistant, "you" for the person. At most 25 words.
- Name one concrete thing in ANSWER A, for example "I planned dinner at a quiet cafe" or "I left peanuts out of the snacks".
- Describe ANSWER A, not ANSWER B. Never blame the person: write "I planned", not "you said".

Reply with JSON only: {{"severity": "a_lot|detail|none", "line": "..."}}"""


def compare_one(t, mem):
    """How much one memory changed the answer; waits for its 'without' answer."""
    without = t["without"][mem["id"]].result()
    out = complete_json(P("compare").format(request=t["text"], memory=mem["text"], answer=t["answer"], without=without),
                        model=t["model"])
    sev, line = (out or {}).get("severity"), ((out or {}).get("line") or "").strip()
    line_ok = 0 < len(line.split()) <= 25
    return {"memory_id": mem["id"], "memory_text": mem["text"], "severity": sev if sev in ("a_lot", "detail") else "none",
            "line": line if line_ok else FALLBACK_LINE, "line_ok": line_ok, "parsed": out is not None, "without": without}


@app.get("/api/effects/{rn}")
def effects(rn: int):
    t = turns.get(rn)
    if t is None or t["answer"] is None:
        raise HTTPException(404, "No finished answer for this request")
    if "effects" in t:
        return {"effects": t["effects"], "left_out": t["left_out"]}
    start = time.monotonic()
    judged = [f.result() for f in t["judged"]]
    out = [e for e in judged if e["severity"] != "none"]
    out.sort(key=lambda e: e["severity"] != "a_lot")  # "a lot" first, then memory order
    # ponytail: spec orders by position in the answer next; add when the comparison returns a quote to locate
    t["effects"] = out
    log("effects_shown", request_no=rn, memory_ids=[e["memory_id"] for e in out], effect_lines=[e["line"] for e in out],
        severity=[e["severity"] for e in out], line_check=[e["line_ok"] for e in out],
        judge_parsed=[e["parsed"] for e in judged], wait_after_answer=round(time.monotonic() - start, 2))
    return {"effects": out, "left_out": t["left_out"]}


@app.post("/api/regenerate/{rn}")
def regenerate(rn: int, r: RegenIn):
    """Answer again without two or more memories (one memory off uses the precomputed answer)."""
    t = turns.get(rn)
    if t is None:
        raise HTTPException(404, "No such request")
    return {"answer": complete(system_prompt([m for m in t["mems"] if m["id"] not in r.exclude]), with_limit(t["text"]),
                               model=t["model"])}


# ----------------------------------------------------------------------------
# Rules
# ----------------------------------------------------------------------------

SUGGEST_PROMPT = """SUGGEST. An assistant remembers this about a person: "{memory}"
For the request "{request}", the person said the memory should not have been used. {effect}
Write 3 short rules for when NOT to use this memory. Each rule names a kind of situation, about people or occasions,
in at most 8 everyday words, for example "Plans for just you and Sam" or "Dinners with friends".
Every rule must cover the request "{request}" itself. Order them from narrow (close to this request) to broad.
Reply with JSON only: {{"rules": ["...", "...", "..."]}}"""

REWRITE_PROMPT = """REWRITE. A rule says when NOT to use the remembered fact "{memory}": "{rule}"
The person says the rule is wrong for this request: "{request}". The memory {should} be used for it.
Rewrite the rule so that it {fix}, keeping its intent for other requests.
Write only the kind of situation, in at most 8 everyday words, like "Weekend plans" or "Dinners with friends".
Do not start with "Do not" or "Don't", and do not mention the fact itself.
Reply with JSON only: {{"rule": "..."}}"""


@app.post("/api/memories/{mid}/suggest")
def suggest_rules(mid: str, c: RuleCheckIn):
    mem = find(load(), mid)
    t = turns.get(c.request_no, {})
    eff = next((e["line"] for e in t.get("effects", []) if e["memory_id"] == mid), "")
    out = complete_json(P("suggest").format(memory=mem["text"], request=t.get("text", c.text),
                                              effect=f'What it changed: "{eff}"' if eff else ""))
    rules = [r.strip() for r in (out or {}).get("rules", []) if isinstance(r, str) and r.strip()][:3]
    log("rule_suggested", memory_id=mid, rule_text=rules)
    return {"rules": rules}


@app.post("/api/memories/{mid}/preview")
def preview_rule(mid: str, c: RuleCheckIn):
    """Which of the person's own requests (plus examples) the rule would stop the memory for."""
    find(load(), mid)
    own = list(dict.fromkeys(t["text"] for t in turns.values()))  # unique, in order
    examples = [q for q in EXAMPLE_REQUESTS if q not in own][:6]
    items = [{"text": q, "example": False} for q in own] + [{"text": q, "example": True} for q in examples]
    hits = {i for i, _ in match([c.text], [x["text"] for x in items])}
    for i, x in enumerate(items):
        x["stop"] = i in hits
    log("rule_preview_changed", memory_id=mid, rule_text=c.text,
        stop=[x["text"] for x in items if x["stop"]], keep=[x["text"] for x in items if not x["stop"]])
    return {"items": items}


@app.post("/api/memories/{mid}/fix-rule")
def fix_rule(mid: str, f: RuleFixIn):
    mem = find(load(), mid)
    out = complete_json(P("rewrite").format(
        memory=mem["text"], rule=f.text, request=f.request,
        should="should not" if f.should_stop else "should",
        fix="covers this request" if f.should_stop else "no longer covers this request"))
    rule = ((out or {}).get("rule") or "").strip() or f.text
    return {"rule": rule}


@app.post("/api/memories/{mid}/rules")
def add_rule(mid: str, r: RuleIn):
    text = r.text.strip()
    if not text:
        raise HTTPException(400, "Rule is empty")
    mems = load()
    mem = find(mems, mid)
    rule = {"id": uuid.uuid4().hex[:8], "text": text}
    mem.setdefault("rules", []).append(rule)
    save(mems)
    log("rule_saved", memory_id=mid, rule_text=text)
    return rule


@app.delete("/api/memories/{mid}/rules/{rid}")
def remove_rule(mid: str, rid: str):
    mems = load()
    mem = find(mems, mid)
    rule = next((r for r in mem.get("rules", []) if r["id"] == rid), None)
    if rule is None:
        raise HTTPException(404, "No such rule")
    mem["rules"] = [r for r in mem["rules"] if r["id"] != rid]
    save(mems)
    log("rule_removed", memory_id=mid, rule_text=rule["text"])
    return rule


# ----------------------------------------------------------------------------
# Prompts, editable from the researcher panel
# ----------------------------------------------------------------------------

PROMPTS_FILE = DATA / "prompts.json"  # researcher edits; the constants above are the defaults
PROMPTS = {  # name -> (label, what it does, default)
    "system": ("Assistant instructions", "System prompt for every answer.", SYSTEM),
    "memory_header": ("Memory header", "Line above the remembered facts in the system prompt.", MEMORY_HEADER),
    "memory_guide": ("Memory guidance", "After the facts: when to use them.", MEMORY_GUIDE),
    "length_nudge": ("Length nudge", "Added after each request; gpt-oss ignores length in the system prompt alone.", LIMIT),
    "relevant": ("Memory retrieval", "Picks which memories go into the prompt for a request.", RELEVANT_PROMPT),
    "compare": ("Effect line", "Compares the answer with and without one memory and writes the effect line.", COMPARE_PROMPT),
    "match": ("Rule matching", "Decides which rules cover which requests, for answers and the rule preview.", MATCH_PROMPT),
    "suggest": ("Rule suggestions", "Writes the three suggested rules in the rule editor.", SUGGEST_PROMPT),
    "rewrite": ("Rule rewording", "Rewords a rule after the person clicks Wrong? in the preview.", REWRITE_PROMPT),
    "json_system": ("JSON helper instructions", "System prompt for the helper calls above.", JSON_SYSTEM),
}
TEMPLATES = {"relevant", "compare", "match", "suggest", "rewrite"}  # filled with str.format, so {name} fields matter


def overrides():
    return json.loads(PROMPTS_FILE.read_text()) if PROMPTS_FILE.exists() else {}


def P(name):
    return overrides().get(name) or PROMPTS[name][2]


def fields(text):
    return {f for _, f, _, _ in string.Formatter().parse(text) if f is not None}


def prompts_version():
    """Short hash of the edits in force, logged with each request so analysis can tell prompt versions apart."""
    o = overrides()
    return hashlib.sha256(json.dumps(o, sort_keys=True).encode()).hexdigest()[:8] if o else "default"


class PromptIn(BaseModel):
    text: str


@app.get("/api/prompts")
def list_prompts():
    o = overrides()
    return [{"name": n, "label": label, "about": about, "default": default, "text": o.get(n) or default,
             "edited": n in o, "fields": sorted(fields(default)) if n in TEMPLATES else []}
            for n, (label, about, default) in PROMPTS.items()]


@app.put("/api/prompts/{name}")
def edit_prompt(name: str, p: PromptIn):
    if name not in PROMPTS:
        raise HTTPException(404, "No such prompt")
    text = p.text.strip()
    if not text:
        raise HTTPException(400, "The prompt is empty. Use Reset to go back to the default.")
    if name in TEMPLATES:  # check it still fills in, so a typo cannot break a session
        allowed = fields(PROMPTS[name][2])
        try:
            unknown = fields(text) - allowed
        except ValueError as e:
            raise HTTPException(400, f"The prompt has a stray {{ or }}: write {{{{ and }}}} for literal braces ({e}).")
        if unknown:
            raise HTTPException(400, "Unknown fields: " + ", ".join("{" + f + "}" for f in sorted(unknown))
                                + ". Use only " + ", ".join("{" + f + "}" for f in sorted(allowed)) + ".")
        try:
            text.format(**{f: "x" for f in allowed})
        except (ValueError, IndexError, KeyError) as e:
            raise HTTPException(400, f"The prompt has a stray {{ or }}: write {{{{ and }}}} for literal braces ({e}).")
    o = overrides()
    old = o.get(name) or PROMPTS[name][2]
    o.pop(name, None)
    write_json(PROMPTS_FILE, o if text == PROMPTS[name][2].strip() else {**o, name: text})  # the default text is no edit
    log("prompt_changed", name=name, old_text=old, new_text=text, prompts_version=prompts_version())
    missing = sorted(fields(PROMPTS[name][2]) - fields(text)) if name in TEMPLATES else []
    return {"ok": True, "missing": missing}


@app.delete("/api/prompts/{name}")
def reset_prompt(name: str):
    o = overrides()
    if name in o:
        old = o.pop(name)
        write_json(PROMPTS_FILE, o)
        log("prompt_changed", name=name, old_text=old, new_text=PROMPTS[name][2], prompts_version=prompts_version())
    return {"ok": True}


# ----------------------------------------------------------------------------
# Study sessions
# ----------------------------------------------------------------------------

PRACTICE_PERSONA = "maya"  # the tutorial practice uses an example person's memories, never the participant's


class StudyStartIn(BaseModel):
    participant: str
    order: list[str]
    swap: bool = False


class PhaseIn(BaseModel):
    phase: str  # "practice" or "tasks"
    version: int


def study_path():
    return pdir() / "study.json"


def as_memories(texts):
    return [{"id": uuid.uuid4().hex[:8], "text": t, "saved": date.today().isoformat(), "rules": []} for t in texts]


def reset_turns():
    global request_no
    request_no = 0
    turns.clear()


@app.get("/api/study")
def get_study():
    code = settings()["participant"]
    return {"participant": code, **(json.loads(study_path().read_text()) if code and study_path().exists() else {})}


@app.post("/api/study/start")
def start_study(s: StudyStartIn):
    """Start a participant's session, or resume it if their folder already exists."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", s.participant):  # also keeps the code from escaping the data folder
        raise HTTPException(400, "Use letters, digits, - or _ for the participant code")
    if len(s.order) != 2 or len(set(s.order)) != 2 or any(m not in MODES for m in s.order):
        raise HTTPException(400, "Pick two different versions")
    update_settings(participant=s.participant, memory_set="own")
    reset_turns()
    if study_path().exists():
        log("study_resumed")
        return get_study()
    write_json(study_path(), {"order": s.order, "swap": s.swap, "step": 0, "phase": "tutorial", "req_i": 0,
                              "created": datetime.now(timezone.utc).isoformat()})
    log("study_started", order=s.order, swap=s.swap)
    return get_study()


@app.post("/api/study/end")
def end_study():
    log("study_left")
    update_settings(participant="", memory_set="own")
    reset_turns()
    return {"ok": True}


@app.patch("/api/study")
def patch_study(changes: dict):
    if not settings()["participant"]:
        raise HTTPException(409, "No study session")
    study = {**json.loads(study_path().read_text()), **changes}
    write_json(study_path(), study)
    return get_study()


@app.post("/api/study/phase")
def start_phase(p: PhaseIn):
    """Load the right memories and version: example memories for practice, the participant's facts for tasks."""
    study = get_study()
    if not study.get("participant") or p.phase not in ("practice", "tasks") or p.version not in (0, 1):
        raise HTTPException(400, "Bad phase")
    if p.phase == "practice":
        persona = next(x for x in json.loads((HERE.parent / "personas.json").read_text())["personas"]
                       if x["id"] == PRACTICE_PERSONA)
        update_settings(memory_set="practice", mode=study["order"][p.version])
        save(as_memories(m["text"] for m in persona["memories"]))
    else:
        # Every version starts from the same memories, the participant's facts, with no rules (fairness).
        update_settings(memory_set="own", mode=study["order"][p.version])
        save(as_memories(study.get("facts", [])))
    reset_turns()
    log("phase_started", phase=p.phase, version=p.version + 1)
    return {**settings(), "models": MODELS}


@app.get("/api/export")
def export():
    """Everything for the current participant, as one JSON file."""
    d = pdir()
    read = lambda name: json.loads((d / name).read_text()) if (d / name).exists() else None
    log_path = d / "log.jsonl"
    data = {"participant": settings()["participant"] or PARTICIPANT, "exported": datetime.now(timezone.utc).isoformat(),
            "study": read("study.json"), "memories": read("memories.json"),
            "log": [json.loads(l) for l in log_path.read_text().splitlines()] if log_path.exists() else []}
    name = f"scoped-memory-{data['participant']}.json"
    return Response(json.dumps(data, indent=2), media_type="application/json",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@app.get("/study.js")
def study_js():
    return FileResponse(HERE / "study.js", media_type="text/javascript", headers={"Cache-Control": "no-cache"})


@app.post("/api/log")
def client_log(e: dict):
    """Client-side events (switch_changed, fix_opened, fix_chosen, error_shown with recovery used)."""
    log(e.pop("event", "client_event"), **e)
    return {"ok": True}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ.get("PORT", 8000)))
