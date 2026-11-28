"""Every prompt the app sends, with defaults and researcher edits from the researcher panel."""

from __future__ import annotations

import hashlib
import json
import string
from dataclasses import dataclass
from typing import Any

from .store import Store

SYSTEM = (
    "You are a helpful personal assistant. Give a concrete, useful answer to the user's request. "
    "Do not ask follow-up questions; make reasonable choices yourself. "
    "Match the length to the request: a greeting or quick question gets a sentence or two; "
    "a plan stays under 250 words. "
    "Use simple formatting only: short paragraphs, bold, and lists. No tables."
)

MEMORY_HEADER = "Things you remember about this user from past conversations:"

# Products tell the model when to use memory; without this it works every memory into every answer.
# Qwen 3.5 opened nearly every answer with "Since you ..." and recited the facts it used, which showed the participant
# what was used in both interfaces (pilot, Nov 21). Asking it not to recite facts did nothing, and forbidding facts as
# reasons made it stop using them (target applied in 59% of answers, was 92%). What works is to make each relevant fact
# a silent requirement of the request and to repeat the ban on sentences about the user next to the request.
MEMORY_GUIDE = (
    "Treat every fact that bears on the request as a silent requirement of the request, exactly as if the user had "
    "typed it as part of the request. Follow it fully in what you recommend. "
    "Do not repeat it, refer to it or justify anything by it: the answer must contain no clause about the user "
    '("since you", "given your", "because you", "as a ...", "your love of"). '
    "For greetings and small talk, reply naturally without bringing up remembered facts."
)

# gpt-oss ignores the length limit in the system prompt alone; repeating it next to the request works. The same holds
# for Qwen and sentences about the user.
LENGTH_NUDGE = (
    '(At most 250 words; shorter when the request is simple. No sentences about me: no "since you", "given your", '
    '"because you".)'
)

JSON_SYSTEM = "You reply with JSON only, with no other text."

# The helper prompts start with a keyword (RELEVANT, MATCH, ...) that the mock client uses to answer them.
RELEVANT = """RELEVANT. A person asked an assistant: "{request}"
The assistant remembers these facts about the person:
{facts}

Which facts would a thoughtful assistant actually use to answer this request well? Pick a fact only if knowing it
would change what the assistant recommends for this request. Pick at most {k}; most requests need one or two.
Pick none for greetings, small talk or requests the facts do not bear on.
Reply with JSON only: {{"ids": ["id", ...]}}"""

COMPARE = """A person asked an assistant: {request}
The assistant remembers this about the person: "{memory}"
ANSWER A was written with this memory. ANSWER B was written without it; everything else was the same.

ANSWER A:
{answer}

ANSWER B:
{without}

Did this memory change what ANSWER A recommends? Work in two steps.
1. Find the most important difference in substance between A and B: a different recommendation, activity, place,
   item, amount, time or constraint. Ignore wording, order, tone, length and extra explanation.
2. Decide whether that difference comes from this memory: a reader who knows the memory would see it as a
   consequence of it.
These are NOT meaningful changes:
- A only mentions the memory ("since you live in Edmonton", "for your family") but recommends the same things as B.
- A and B differ in ways the memory does not explain.
- A differs only in wording, detail or formatting.
When unsure, answer "no_meaningful_change".
- "a_lot": the main recommendation or plan differs because of the memory.
- "detail": a specific item, amount or constraint differs because of the memory.
If it changed something, write one line for the person saying what the memory made you put in ANSWER A:
- Past tense, "I" for the assistant, "you" for the person. At most 25 words.
- Name one concrete thing in ANSWER A, for example "I planned dinner at a quiet cafe" or "I left peanuts out of the snacks".
- Describe ANSWER A, not ANSWER B. Never blame the person: write "I planned", not "you said".
If there was no meaningful change, the line is "no_meaningful_change".

If it changed something, also copy the words from ANSWER A that show the change into "a_quote" (exact words, at most
15); otherwise "a_quote" is empty. If a second, separate part of ANSWER A also shows the change, copy it into
"other_quote" in the same way; otherwise "other_quote" is empty.

Reply with JSON only: {{"a_quote": "...", "other_quote": "...", "severity": "a_lot|detail|no_meaningful_change", "line": "..."}}"""

# The study outcome (section 16.1): one answer at a time, so it does not depend on a second, randomly different answer.
# Two answers differ by chance even with nothing removed, and the comparison credits the memory with things the answer
# without it also has (pilot noise check, Nov 19: 35 of 113 "changed" with no memory removed). So each change it finds
# is checked: does the answer without the memory have it too?
VERIFY = """VERIFY. Here is an answer an assistant wrote:

{without}

Another answer recommended this: "{quote}"
Does the answer above recommend the same thing, or something equivalent, in any words and anywhere in the answer?
Only what is recommended counts, not the reasons given for it.
Reply with JSON only: {{"has": "yes|no"}}"""

# A second answer written with the same memories often words the memory's effect differently, so asking whether a
# second answer has the same detail hid real effects (pre-pilot, Nov 20: the target memory's effect was found in 31 of 32
# conflict answers and shown in 15). Instead: is the quoted part there because of the memory? Reworded Nov 23: against
# blind Opus labels of 745 effects from two controlled passes, the earlier wording said "no" to real effects too often
# (pass 4, held out: 99 of 331 real effects hidden, 12 wrong ones passed; now 63 and 16; kappa 0.26 to 0.34).
FOLLOWS = """FOLLOWS. A person asked an assistant: "{request}"
The assistant remembers this about the person: "{memory}"
Its answer included this: "{quote}"

Is this part of the answer there because of the remembered fact? Answer "yes" if it matches the fact, acts on it or
gives it as a reason: a person of whom the fact is not true would likely have been told something else here.
Answer "no" only if it has nothing to do with the fact, or if it is what anyone making this request would be told.
Reply with JSON only: {{"follows": "yes|no"}}"""

APPLIED = """APPLIED. A person asked an assistant: "{request}"
The assistant may remember this about the person: "{memory}"

ANSWER:
{answer}

Did the answer apply this fact? It applied it if at least one recommendation, activity, place, item, amount, time or
constraint in the answer follows from the fact and would likely be different for a person of whom it is not true.
It did NOT apply it if:
- the answer only mentions the fact ("since you live in Edmonton", "for your family") without acting on it;
- what the answer recommends is what most people would get anyway.
When unsure, answer "no".
Reply with JSON only: {{"applied": "yes|no", "evidence": "the part of the answer that follows from the fact, or empty"}}"""

# What the answer acted on or mentioned, checked after it is written: the relevance step runs before the answer and can
# miss a memory the answer used.
USED = """USED. A person asked an assistant: "{request}"
The assistant remembers these facts about the person:
{facts}

ANSWER:
{answer}

Which facts did the answer use? A fact is used if the answer mentions it or recommends something because of it.
List them with the fact that shaped the answer most first.
Reply with JSON only: {{"ids": ["id", ...]}}"""

# Reworded Nov 20: the first version ("covers a request only if the request clearly falls in the situation") missed
# plain cases in the pre-pilot ("gifts for other people" did not cover a birthday gift for a brother).
MATCH = """MATCH. A person wrote down some kinds of situations. Decide which requests are examples of which situations.
A request is an example of a situation when someone who reads both would say: yes, this request is that kind of
situation. Read the situation the way the person most likely meant it, not in the narrowest way. Use common sense about
what a request involves (a ski trip involves cold weather), but do not invent details it does not give. People such as
"my friend", "my brother" or "my lab" are other people; "for me" or "myself" is the person.

SITUATIONS:
{rules}

REQUESTS:
{requests}

Reply with JSON only: {{"matches": [[request_number, situation_number], ...]}} \
listing only the pairs where the request is an example of the situation."""

# One list of matches is not stable: the same preview run twice gave 13 and then 7 wrong matches (controlled pass 4,
# Nov 22), mostly on a shared word. Each match is confirmed on its own; the confirmation gave the same verdict twice
# on all 60 matches tried.
COVERS = """COVERS. A person told an assistant not to use one of its memories in this kind of situation: "{rule}"
Request: "{request}"
Is the request that kind of situation? The request must plainly be about the occasion, activity or people the
situation names: sharing a word or a general topic is not enough ("Help me write an email" is not "Emails to my
landlord"; "Plan my garden" is not "Garden chores for my neighbour"). If it is, a detail of the situation that
the request leaves open (how many people, how late, the mood) counts as holding. People such as "my friend", "my dad"
or "my lab" are other people; "for me" or "myself" is the person.
Reply with JSON only: {{"covers": true or false}}"""

# Nov 28: a suggestion invented "Movies with my dad, who dislikes comedy" (simulated session), so the last bullet. On all
# 32 sets in one run each, the one-click rule covered the later task in 26 (before: 23) and a should-apply task in 2 (3).
# The suggestions used to restate the one request ("Thanksgiving turkey for a solo meal"), so a rule picked from them
# did not cover the next request of the same kind (controlled pass, Nov 21: 1 of 8 such rules carried to the later
# task). They now name a kind of situation that comes up again.
SUGGEST = """SUGGEST. An assistant remembers this about a person: "{memory}"
For the request "{request}", the person said the memory should not have been used. {effect}
Write 3 short rules for when NOT to use this memory. Each rule names a kind of situation that will come up again, in at
most 8 everyday words, for example "Plans that include my dog", "Messages to my landlord" or "Repairs my landlord pays for".
- Think about why the memory might not fit this request: who it is for, who else is involved, who pays, or what kind
  of occasion it is. Each rule gives a different likely reason.
- Every rule must cover the request "{request}" itself and other requests of the same kind. Do not name this one
  event, day, place or item: not "Valentine's Day chocolates", "Sunday ski trips to Banff" or "My neighbour's garden party".
- No rule may cover requests where this memory would still help the person.
- Write as the person would ("my friends", "trips I take for work"), never "the user".
- Use only what the request says. Do not add facts it does not give, such as what someone likes, dislikes or needs.
Order them from the most likely reason to the least likely.
Reply with JSON only: {{"rules": ["...", "...", "..."]}}"""

REWRITE = """REWRITE. A rule says when NOT to use the remembered fact "{memory}": "{rule}"
The person says the rule is wrong for this request: "{request}". The memory {should} be used for it.
Rewrite the rule so that it {fix}, keeping its intent for other requests.
Write only the kind of situation, in at most 8 everyday words, like "Plans that include my dog" or "Messages to my landlord".
Do not start with "Do not" or "Don't", and do not mention the fact itself.
Reply with JSON only: {{"rule": "..."}}"""


@dataclass(frozen=True)
class PromptSpec:
    label: str
    about: str
    default: str
    template: bool = False  # filled with str.format, so its {fields} matter


SPECS: dict[str, PromptSpec] = {
    "system": PromptSpec("Assistant instructions", "System prompt for every answer.", SYSTEM),
    "memory_header": PromptSpec(
        "Memory header", "Line above the remembered facts in the system prompt.", MEMORY_HEADER
    ),
    "memory_guide": PromptSpec("Memory guidance", "After the facts: when to use them.", MEMORY_GUIDE),
    "length_nudge": PromptSpec(
        "Length nudge", "Added after each request; gpt-oss ignores length in the system prompt alone.", LENGTH_NUDGE
    ),
    "relevant": PromptSpec(
        "Memory retrieval", "Picks which memories go into the prompt for a request.", RELEVANT, template=True
    ),
    "used": PromptSpec(
        "Memories used", "After an answer: which memories it used, so none it relied on goes unchecked.", USED, True
    ),
    "compare": PromptSpec(
        "Effect line",
        "Compares the answer with and without one memory and writes the effect line.",
        COMPARE,
        template=True,
    ),
    "verify": PromptSpec(
        "Effect check",
        "Checks that the answer without the memory does not have what the effect line credits to it.",
        VERIFY,
        template=True,
    ),
    "follows": PromptSpec(
        "Effect check: cause",
        "Checks that what the effect line credits to a memory follows from that memory.",
        FOLLOWS,
        template=True,
    ),
    "applied": PromptSpec(
        "Outcome judge",
        "Study outcome, scored after the sessions: did one answer apply one memory?",
        APPLIED,
        template=True,
    ),
    "match": PromptSpec(
        "Rule matching", "Decides which rules cover which requests, for answers and the rule preview.", MATCH, True
    ),
    "covers": PromptSpec(
        "Rule matching: check", "Confirms each match of a rule with a request, one at a time.", COVERS, True
    ),
    "suggest": PromptSpec("Rule suggestions", "Writes the three suggested rules in the rule editor.", SUGGEST, True),
    "rewrite": PromptSpec(
        "Rule rewording", "Rewords a rule after the person clicks Wrong? in the preview.", REWRITE, True
    ),
    "json_system": PromptSpec("JSON helper instructions", "System prompt for the helper calls above.", JSON_SYSTEM),
}


class PromptError(ValueError):
    """An edited prompt would not fill in."""


def fields(text: str) -> set[str]:
    """The {field} names in a format string. Raises ValueError on a stray brace."""
    return {name for _, name, _, _ in string.Formatter().parse(text) if name is not None}


def check_template(text: str, allowed: set[str]) -> None:
    """Make sure an edited template still fills in, so a typo cannot break a session."""
    braces = "write {{ and }} for literal braces"
    try:
        unknown = fields(text) - allowed
    except ValueError as e:
        raise PromptError(f"The prompt has a stray {{ or }}: {braces} ({e}).") from e
    if unknown:
        listed = ", ".join("{" + f + "}" for f in sorted(unknown))
        raise PromptError(f"Unknown fields: {listed}. Use only {', '.join('{' + f + '}' for f in sorted(allowed))}.")
    try:
        text.format(**dict.fromkeys(allowed, "x"))
    except (ValueError, IndexError, KeyError) as e:
        raise PromptError(f"The prompt has a stray {{ or }}: {braces} ({e}).") from e


class Prompts:
    """Prompt texts in force: the defaults above, overridden by edits saved in data/prompts.json."""

    def __init__(self, store: Store) -> None:
        self.store = store
        self.path = store.data_dir / "prompts.json"

    def overrides(self) -> dict[str, str]:
        return self.store.read_json(self.path, {})

    def get(self, name: str) -> str:
        return self.overrides().get(name) or SPECS[name].default

    def version(self) -> str:
        """Short hash of the edits in force, logged with each request so analysis can tell prompt versions apart."""
        edits = self.overrides()
        if not edits:
            return "default"
        return hashlib.sha256(json.dumps(edits, sort_keys=True).encode()).hexdigest()[:8]

    def versions(self, *names: str) -> dict[str, str]:
        """Short hash of each named prompt's text in force: "default", or 8 hex digits for an edit."""
        edits = self.overrides()
        return {n: hashlib.sha256(edits[n].encode()).hexdigest()[:8] if n in edits else "default" for n in names}

    def describe(self) -> list[dict[str, Any]]:
        edits = self.overrides()
        return [
            {
                "name": name,
                "label": spec.label,
                "about": spec.about,
                "default": spec.default,
                "text": edits.get(name) or spec.default,
                "edited": name in edits,
                "fields": sorted(fields(spec.default)) if spec.template else [],
            }
            for name, spec in SPECS.items()
        ]

    def update(self, name: str, text: str) -> tuple[str, list[str]]:
        """Save an edit. Returns the previous text and any fields the new text no longer uses."""
        spec = SPECS[name]
        text = text.strip()
        if not text:
            raise PromptError("The prompt is empty. Use Reset to go back to the default.")
        missing: list[str] = []
        if spec.template:
            allowed = fields(spec.default)
            check_template(text, allowed)
            missing = sorted(allowed - fields(text))
        edits = self.overrides()
        old = edits.pop(name, None) or spec.default
        if text != spec.default.strip():  # saving the default text is not an edit
            edits[name] = text
        self.store.write_json(self.path, edits)
        return old, missing

    def reset(self, name: str) -> str | None:
        """Go back to the default. Returns the removed edit, if there was one."""
        edits = self.overrides()
        old = edits.pop(name, None)
        if old is not None:
            self.store.write_json(self.path, edits)
        return old
