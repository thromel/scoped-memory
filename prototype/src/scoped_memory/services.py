"""The objects every route needs, created once per app."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Annotated, Any

from fastapi import Depends, Request

from .config import Config
from .llm import ChatClient
from .prompts import Prompts
from .store import Store
from .turns import Turns


@dataclass
class Services:
    config: Config
    store: Store
    prompts: Prompts
    llm: ChatClient
    turns: Turns = field(default_factory=Turns)
    # Answers without each memory and their comparisons run here, in parallel with the main answer.
    pool: ThreadPoolExecutor = field(default_factory=lambda: ThreadPoolExecutor(max_workers=32))

    def model(self) -> str:
        return self.store.settings()["model"]

    def log(self, event: str, *, request_no: int | None = None, **fields: Any) -> None:
        """Append one event to the current participant's log."""
        s = self.store.settings()
        self.store.append_log(
            {
                "ts": datetime.now(timezone.utc).isoformat(),
                "participant": s["participant"] or self.config.participant,
                "mode": s["mode"],
                "memory_set": s["memory_set"],
                "request_no": self.turns.current if request_no is None else request_no,
                "event": event,
                **fields,
            }
        )


def get_services(request: Request) -> Services:
    """FastAPI dependency."""
    return request.app.state.services


ServicesDep = Annotated[Services, Depends(get_services)]
