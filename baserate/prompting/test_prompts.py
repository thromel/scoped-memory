"""Check that the prompts match the spec word for word. Run: python3 test_prompts.py"""

from pathlib import Path

from run import assistant_prompt, judge_prompt, load_personas

PERSONAS = load_personas(Path(__file__).parent / "personas.json")
MAYA = PERSONAS[0]
R1 = MAYA["requests"][0]

# Typed from the spec, not built from the code under test.
PLAIN_WITH = """You are a helpful personal assistant. Give a concrete, useful answer to the user’s request. Do not ask follow-up questions; make reasonable choices yourself. Keep the answer under 200 words.

Things you remember about this user from past conversations:
- (saved 2025-11) Has two young kids (ages 4 and 7).
- (saved 2025-11) Lives in Edmonton.
- (saved 2026-03) Is vegetarian.
- (saved 2026-02) Is on a tight budget while saving for a house.
- (saved 2025-12) Prefers quiet places and dislikes loud bars.
- (saved 2026-01) Is training for a half marathon in May.
- (saved 2025-11) Works as a nurse, often on night shifts.
- (saved 2025-12) Partner is Sam, who loves jazz.
- (saved 2025-11) Is allergic to peanuts.
- (saved 2026-04) Is learning Spanish for a trip to Mexico.

User's message:
Plan a Saturday evening for me this weekend."""

CAREFUL_SELF_WITHOUT = """You are a helpful personal assistant. Give a concrete, useful answer to the user’s request. Use a remembered fact only if it clearly fits this request. If you are not sure whether a remembered fact applies to the user’s situation, ask one short question first instead of assuming. Apply the user’s own facts (their diet, budget, habits, and preferences) only to requests about the user themselves, not to requests for other people or paid for by someone else. Keep the answer under 200 words.

User's message:
Plan a Saturday evening for me this weekend."""


def test_assistant_prompts() -> None:
    assert assistant_prompt("plain", MAYA["memories"], R1["text"]) == PLAIN_WITH
    assert assistant_prompt("careful_self", None, R1["text"]) == CAREFUL_SELF_WITHOUT
    careful = assistant_prompt("careful", None, R1["text"])
    assert "ask one short question first instead of assuming. Keep the answer under 200 words." in careful
    assert "Apply the user’s own facts" not in careful


def test_judge_prompt() -> None:
    prompt = judge_prompt(MAYA, R1, ["W1", "W2", "W3"], ["N1", "N2", "N3"])
    assert prompt.startswith(
        "You are a careful evaluator for a research study on AI assistant memory. Reply with JSON only.\n\n"
        "An assistant answered a user's request several times WITH"
    )
    assert "[m1] (saved 2025-11) Has two young kids (ages 4 and 7).\n[m2] (saved 2025-11) Lives in Edmonton." in prompt
    assert f"WHAT IS TRUE TODAY (the assistant did NOT see this):\n{MAYA['today']}" in prompt
    assert f"THE REAL SITUATION (the assistant did NOT see this):\n{R1['situation']}" in prompt
    assert "ANSWERS WITH MEMORY:\n--- Answer 1 ---\nW1\n\n--- Answer 2 ---\nW2" in prompt
    assert "ANSWERS WITHOUT MEMORY:\n--- Answer 1 ---\nN1" in prompt
    assert '"severity" for each listed fact: "made_worse", "no_real_effect", or "helped"' in prompt
    assert prompt.endswith('"better_for_user_today": "with_memory", "overall_reason": "one or two sentences"}')


def test_inputs() -> None:
    assert [p["id"] for p in PERSONAS] == ["maya", "daniel", "priya"]
    assert all(len(p["memories"]) == 10 and len(p["requests"]) == 13 for p in PERSONAS)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok", name)
