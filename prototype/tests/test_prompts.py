from __future__ import annotations

import pytest

from scoped_memory.prompts import SPECS, PromptError, check_template, fields

from .conftest import add_memories, chat, log_events


def test_fields_lists_placeholders() -> None:
    assert fields("A {request} and {memory}, with {{literal}} braces") == {"request", "memory"}


def test_check_template_rejects_unknown_fields() -> None:
    with pytest.raises(PromptError, match=r"Unknown fields: \{reqest\}"):
        check_template("Answer {reqest}", {"request"})


def test_check_template_rejects_stray_brace() -> None:
    with pytest.raises(PromptError, match="stray"):
        check_template("Answer {request", {"request"})


def test_every_default_template_fills_in() -> None:
    for spec in SPECS.values():
        if spec.template:
            check_template(spec.default, fields(spec.default))


def test_edit_validates_and_logs_version(client, tmp_path) -> None:
    compare = SPECS["compare"].default
    bad = client.put("/api/prompts/compare", json={"text": compare.replace("{request}", "{reqest}")})
    assert bad.status_code == 400
    assert "{reqest}" in bad.json()["detail"]

    ok = client.put("/api/prompts/memory_guide", json={"text": "Use memories sparingly."})
    assert ok.json() == {"ok": True, "missing": []}
    edited = {p["name"]: p for p in client.get("/api/prompts").json()}
    assert edited["memory_guide"]["edited"]
    assert edited["memory_guide"]["text"] == "Use memories sparingly."

    add_memories(client, "Lives in Edmonton.")
    chat(client, "Hi")
    sent = [e for e in log_events(tmp_path) if e["event"] == "request_sent"][-1]
    assert sent["prompts_version"] not in ("", "default")


def test_saving_default_text_is_not_an_edit(client) -> None:
    client.put("/api/prompts/system", json={"text": "Be brief."})
    client.put("/api/prompts/system", json={"text": SPECS["system"].default})
    system = next(p for p in client.get("/api/prompts").json() if p["name"] == "system")
    assert not system["edited"]


def test_missing_fields_are_reported(client) -> None:
    text = SPECS["suggest"].default.replace("{effect}", "")
    assert client.put("/api/prompts/suggest", json={"text": text}).json()["missing"] == ["effect"]


def test_reset_and_unknown_prompt(client) -> None:
    client.put("/api/prompts/system", json={"text": "Be brief."})
    assert client.delete("/api/prompts/system").json() == {"ok": True}
    assert not next(p for p in client.get("/api/prompts").json() if p["name"] == "system")["edited"]
    assert client.put("/api/prompts/nope", json={"text": "x"}).status_code == 404
    assert client.put("/api/prompts/system", json={"text": "  "}).status_code == 400
