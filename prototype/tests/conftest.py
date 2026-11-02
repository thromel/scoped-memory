from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from scoped_memory.app import create_app
from scoped_memory.config import Config
from scoped_memory.llm import ChatClient, MockClient

STUDY_DIR = Path(__file__).parents[1] / "study"  # the real identification items and consent text


def make_client(tmp_path, llm: ChatClient | None = None) -> TestClient:
    config = Config(mock=True, data_dir=tmp_path, study_dir=STUDY_DIR)
    app = create_app(config, llm=llm or MockClient(delay=0))
    return TestClient(app)


@pytest.fixture
def client(tmp_path) -> Iterator[TestClient]:
    with make_client(tmp_path) as c:
        yield c


def add_memories(client: TestClient, *texts: str) -> list[dict]:
    return [client.post("/api/memories", json={"text": t}).json() for t in texts]


def chat(client: TestClient, text: str) -> tuple[int, str]:
    """Send a request; returns the request number and the full answer."""
    response = client.post("/api/chat", json={"text": text})
    assert response.status_code == 200
    return int(response.headers["X-Request-No"]), response.text


def log_events(tmp_path, participant: str | None = None) -> list[dict]:
    import json

    folder = tmp_path / "participants" / participant if participant else tmp_path
    return [json.loads(line) for line in (folder / "log.jsonl").read_text().splitlines()]
