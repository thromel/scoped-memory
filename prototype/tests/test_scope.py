"""Boundary Cards helpers: the similarity test, card picking, hypothesis consistency and the matcher rule."""

from scoped_memory.llm import MockClient
from scoped_memory.scope import Cards, jaccard, too_similar, with_cards


def test_similarity() -> None:
    assert jaccard("Book a hotel for my conference.", "book a hotel for my CONFERENCE") == 1.0
    assert too_similar("Plan my Sunday for me!", ["Plan my Sunday for me."])
    assert not too_similar("Plan a road trip with friends.", ["Plan my Sunday for me."])


def cards() -> Cards:
    c = Cards(MockClient(delay=0), None, "m", "Keeps costs low", "Book a hotel; my company pays.")  # type: ignore[arg-type]
    c.hypotheses = ["narrow", "broad", "other"]
    c.pool = [
        {"text": "all3", "votes": [0, 1, 2]},
        {"text": "one", "votes": [1]},
        {"text": "none1", "votes": []},
        {"text": "two", "votes": [0, 1]},
        {"text": "none2", "votes": []},
    ]
    return c


def test_pick_prefers_disagreement_and_one_kept_by_all() -> None:
    c = cards()
    assert [x["text"] for x in c.pick(4)] == ["none1", "one", "two", "none2"]
    assert [x["text"] for x in c.pool] == ["all3"]


def test_consistent_hypotheses() -> None:
    c = cards()
    labelled = [
        {"votes": [1], "label": "dont_use"},
        {"votes": [], "label": "use"},
        {"votes": [0, 1], "label": "dont_use"},
    ]
    assert c.consistent(labelled) == [1]


def test_matcher_rule_carries_the_cards() -> None:
    rule = with_cards("Work trips", [{"text": "a", "label": "dont_use"}, {"text": "b", "label": "use"}])
    assert rule == 'Work trips (It covers requests like "a". It does not cover requests like "b")'
    assert with_cards("Work trips", []) == "Work trips"


def test_pick_for_the_missing_label() -> None:
    assert [x["text"] for x in cards().pick(2, "dont_use")] == ["all3", "two"]
    assert [x["text"] for x in cards().pick(2, "use")] == ["none1", "none2"]
