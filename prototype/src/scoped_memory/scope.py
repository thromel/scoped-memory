"""Boundary Cards (spec section 15.3): from one misapplied request to a scope rule, through a few labelled cards.

The steps are plain functions so the simulation test (scope_sim.py) and, later, the card screen share them:
hypotheses -> candidate requests -> votes of each hypothesis on each candidate (the rule matcher) -> pick the cards
-> labels -> rule sentence, checked with the matcher and retried once.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence

from .llm import ChatClient
from .memory import match, with_cards
from .prompts import Prompts

CARDS = 4
MAX_CARDS = 6
CANDIDATES = 8
SIMILAR_AT = 0.6

# ponytail: helper prompts live here until the card screen exists; then move them into the prompts.py registry.
HYPOTHESES = """HYPOTHESES. An assistant remembers this about a person: "{memory}"
For the request "{request}", the person said the memory should not have been used.
First think of up to 3 different details of this request that could explain why the memory did not fit, such as who
it is for, who pays, who comes along, the occasion, the distance or the timing. Then, for each detail, write a guess
for the kind of situation where this memory should NOT be used. Each guess must cover the request itself, and the
guesses must disagree about other requests (one may be broad).
Write each guess as a kind of situation in at most 8 everyday words, like "Hotels for work trips". Do not mention
the memory.
Reply with JSON only: {{"details": ["...", ...], "hypotheses": ["...", "...", "..."]}}"""

CANDIDATE_REQUESTS = """CANDIDATES. An assistant remembers this about a person: "{memory}"
It was wrongly used for: "{request}"
Guesses for when the memory should NOT be used:
{hypotheses}
Write requests the person could plausibly send to the assistant, to find out which guess is right:
- for each guess, {per} requests that the guess covers, on different topics from the request above and from each
  other, so that the guesses disagree about them;
- {keep} requests where the memory clearly should be used, close in kind to the request above.
Each request is natural, 15 words or fewer, has no "but" or "though" clause, and states any detail that matters (who
it is for, who pays, who comes along) in the request itself. The memory must be able to change the answer.
Do not repeat or closely reword any of these:
{avoid}
Reply with JSON only: {{"by_guess": [["...", ...], ...], "keep": ["...", ...]}}"""

INDUCE = """INDUCE. An assistant remembers this about a person: "{memory}"
The person sorted requests.
Do NOT use the memory for:
{dont}
DO use the memory for:
{use}
{retry}First find the one deciding detail that every "do not use" request shares and no "do use" request has (for
example who it is for, who pays, who comes along, the occasion, the distance). Then write one rule for when NOT to
use the memory, built on that detail and as broad as the "do use" requests allow: do not limit it to the topics,
people or places of these examples unless a "do use" request forces it. Write only the kind of situation, in at most
12 everyday words, like "Trips someone else pays for" or "Gifts for other people". Do not mention the memory itself,
and do not start with "Not" or "Don't".
Reply with JSON only: {{"detail": "...", "rule": "..."}}"""

RETRY = """An earlier rule, "{rule}", got these wrong:
{wrong}
"""


def tokens(text: str) -> set[str]:
    return set(re.sub(r"[^\w\s]", " ", text.lower()).split())


def jaccard(a: str, b: str) -> float:
    ta, tb = tokens(a), tokens(b)
    return len(ta & tb) / len(ta | tb) if ta | tb else 1.0


def too_similar(text: str, others: Sequence[str]) -> bool:
    return any(jaccard(text, o) >= SIMILAR_AT for o in others)


def bullets(items: Sequence[str]) -> str:
    return "\n".join(f"- {t}" for t in items) or "- (none)"


class Cards:
    """One run of the card pipeline for a memory and the request it was misapplied to."""

    def __init__(
        self, llm: ChatClient, prompts: Prompts, model: str, memory: str, request: str, avoid: Sequence[str] = ()
    ) -> None:
        self.llm, self.prompts, self.model = llm, prompts, model
        self.memory, self.request = memory, request
        self.avoid = [request, *avoid]  # cards must not be (almost) a request the study measures
        self.hypotheses: list[str] = []
        self.pool: list[dict] = []  # candidates with their hypothesis votes, not yet shown
        self.retries = 0

    def _json(self, prompt: str) -> dict:
        return self.llm.complete_json(self.prompts.get("json_system"), prompt, self.model) or {}

    def make_hypotheses(self) -> list[str]:
        out = self._json(HYPOTHESES.format(memory=self.memory, request=self.request))
        self.hypotheses = [h for h in out.get("hypotheses", []) if isinstance(h, str)][:3]
        return self.hypotheses

    def _candidates(self, n: int, seen: list[str]) -> list[str]:
        per = max(1, round(n / 4))
        out = self._json(
            CANDIDATE_REQUESTS.format(
                memory=self.memory,
                request=self.request,
                hypotheses=bullets(self.hypotheses),
                per=per,
                keep=max(1, n - per * len(self.hypotheses)),
                avoid=bullets([self.request, *seen]),
            )
        )
        by_guess = [g for g in out.get("by_guess", []) if isinstance(g, list)]
        found = []
        for t in [*(t for g in by_guess for t in g), *out.get("keep", [])]:
            if isinstance(t, str) and t.strip() and not too_similar(t, [*self.avoid, *seen, *found]):
                found.append(t.strip())
        return found[:n]

    def make_pool(self, n: int = CANDIDATES) -> list[dict]:
        """n candidates (one more round if the similarity test rejected some), each with the hypotheses that
        would leave the memory out for it."""
        texts = self._candidates(n, [c["text"] for c in self.pool])
        if len(texts) < n:
            texts += self._candidates(n - len(texts), [c["text"] for c in self.pool] + texts)
        hits = match(self.llm, self.prompts, self.hypotheses, texts, self.model)
        new = [{"text": t, "votes": sorted(j for i, j in hits if i == k)} for k, t in enumerate(texts)]
        self.pool += new
        return new

    def pick(self, k: int, want: str = "") -> list[dict]:
        """k cards from the pool: candidates the hypotheses disagree on first, and at least one that every
        hypothesis keeps (it catches a rule that is too broad). want="dont_use" or "use" asks for cards likely to get
        that label, when the labels so far were all the other one."""
        n = len(self.hypotheses)
        keep_all = [c for c in self.pool if not c["votes"]]
        split = sorted((c for c in self.pool if 0 < len(c["votes"]) < n), key=lambda c: abs(len(c["votes"]) - n / 2))
        rest = [c for c in self.pool if len(c["votes"]) == n]
        if want == "dont_use":
            chosen = sorted(self.pool, key=lambda c: -len(c["votes"]))
        elif want == "use":
            chosen = sorted(self.pool, key=lambda c: len(c["votes"]))
        else:
            chosen = keep_all[:1] + split + keep_all[1:] + rest
        out = chosen[:k]
        self.pool = [c for c in self.pool if c not in out]
        return out

    def consistent(self, labelled: Sequence[dict]) -> list[int]:
        """Hypotheses (0-based) whose votes agree with every label."""
        return [
            j
            for j in range(len(self.hypotheses))
            if all((j in c["votes"]) == (c["label"] == "dont_use") for c in labelled)
        ]

    def induce(self, labelled: Sequence[dict]) -> tuple[str, bool]:
        """The rule sentence from the labels, checked with the matcher on the original request and the cards and
        retried once if it disagrees. Returns (rule, labels_consistent)."""
        cases = [{"text": self.request, "label": "dont_use"}, *labelled]
        dont = [c["text"] for c in cases if c["label"] == "dont_use"]
        use = [c["text"] for c in cases if c["label"] == "use"]
        retry, rule = "", ""
        for attempt in range(2):
            out = self._json(INDUCE.format(memory=self.memory, dont=bullets(dont), use=bullets(use), retry=retry))
            rule = str(out.get("rule", "")).strip() or rule
            if not rule:
                continue
            hits = {i for i, _ in match(self.llm, self.prompts, [rule], [c["text"] for c in cases], self.model)}
            wrong = [c for i, c in enumerate(cases) if (i in hits) != (c["label"] == "dont_use")]
            if not wrong:
                return rule, True
            if attempt == 0:
                self.retries += 1
                retry = RETRY.format(
                    rule=rule,
                    wrong=bullets(
                        [
                            f"{c['text']} (should {'not ' if c['label'] == 'dont_use' else ''}use the memory, the rule "
                            f"{'missed it' if c['label'] == 'dont_use' else 'covered it'})"
                            for c in wrong
                        ]
                    ),
                )
        return rule, False

    def first_cards(self) -> list[dict]:
        """Guesses, candidates, and the first 4 cards. Each card gets an id."""
        self.make_hypotheses()
        self.make_pool()
        return self._ids(self.pick(CARDS))

    def extra_cards(self, labelled: Sequence[dict]) -> list[dict]:
        """2 more cards if no guess fits the labels or the labels are all the same (they then say nothing about the
        boundary); else none."""
        labels = {c["label"] for c in labelled}
        if self.consistent(labelled) and len(labels) > 1:
            return []
        if len(self.pool) < MAX_CARDS - CARDS:
            self.make_pool(CANDIDATES // 2)
        want = "" if len(labels) > 1 else ({"use", "dont_use"} - labels).pop()
        return [{**c, "is_extra": True} for c in self._ids(self.pick(MAX_CARDS - len(labelled), want))]

    def _ids(self, cards: list[dict]) -> list[dict]:
        self.shown = getattr(self, "shown", 0)
        for c in cards:
            self.shown += 1
            c["id"] = f"c{self.shown}"
        return cards

    def run(self, label: Callable[[list[dict]], list[str]]) -> dict:
        """The whole pipeline with label() standing in for the person."""
        cards = self.first_cards()
        for c, lab in zip(cards, label(cards), strict=True):
            c["label"] = lab
        extra = self.extra_cards(cards)
        for c, lab in zip(extra, label(extra), strict=True):
            c["label"] = lab
        labelled = cards + extra
        rule, ok = self.induce(labelled)
        return {
            "hypotheses": self.hypotheses,
            "cards": labelled,
            "rule": rule,
            "labels_consistent": ok,
            "retries": self.retries,
            "matcher_rule": with_cards(rule, [{"text": self.request, "label": "dont_use"}, *labelled]),
        }


# ---------- The fork (spec section 15.2) ----------
FORK = """FORK. A person asked an assistant: "{request}"
The assistant remembers this about the person: "{memory}"
ANSWER A was written with this memory. ANSWER B was written without it; everything else was the same.

ANSWER A:
{answer}

ANSWER B:
{without}

Does the memory change the recommendation: a different item, place, amount or plan? A change of wording only is
false. If true, summarise each answer's recommendation in 12 words or fewer, without mentioning the memory, and rate
how much it changed: 1 (a little), 2, or 3 (completely different).
Reply with JSON only: {{"changes_recommendation": true or false, "with_summary": "...", "without_summary": "...",
"change_strength": 1, 2 or 3}}"""

SIMILAR = """SIMILAR. Are these two requests to an assistant the same type of situation?
1. "{a}"
2. "{b}"
Reply with JSON only: {{"same": true or false}}"""


def fork_for(
    llm: ChatClient, prompts: Prompts, model: str, request: str, answer: str, memory: str, without: str
) -> dict | None:
    """The fork's two summaries and strength for one memory, or None when it does not change the recommendation."""
    out = llm.complete_json(
        prompts.get("json_system"), FORK.format(request=request, memory=memory, answer=answer, without=without), model
    )
    if not out or out.get("changes_recommendation") is not True:
        return None
    with_s, without_s = str(out.get("with_summary", "")).strip(), str(out.get("without_summary", "")).strip()
    if not with_s or not without_s or with_s == without_s:
        return None
    try:
        strength = int(out.get("change_strength", 1))
    except (TypeError, ValueError):
        strength = 1
    return {"with_summary": with_s, "without_summary": without_s, "change_strength": min(max(strength, 1), 3)}


def same_situation(llm: ChatClient, prompts: Prompts, model: str, a: str, b: str, cache: dict) -> bool:
    key = (a, b)
    if key not in cache:
        out = llm.complete_json(prompts.get("json_system"), SIMILAR.format(a=a, b=b), model)
        cache[key] = bool((out or {}).get("same"))
    return cache[key]
