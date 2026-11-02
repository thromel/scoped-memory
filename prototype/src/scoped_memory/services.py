"""The objects every route needs, created once per app."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Annotated, Any

from fastapi import Depends, Request

from .config import INTERFACES, Config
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
        """Append one event to the current participant's log, tagged with the interface and the study request
        (from the request number) it belongs to."""
        s = self.store.settings()
        number = self.turns.current if request_no is None else request_no
        turn = self.turns.get(number)
        self.store.append_log(
            {
                "ts": datetime.now(timezone.utc).isoformat(),
                "participant": s["participant"] or self.config.participant,
                "mode": s["mode"],
                "memory_set": s["memory_set"],
                "interface": s["memory_set"] if s["memory_set"] in INTERFACES else None,
                "request_no": number,
                "request_id": turn.request_id if turn else None,
                "event": event,
                **fields,
            }
        )


def get_services(request: Request) -> Services:
    """FastAPI dependency."""
    return request.app.state.services


ServicesDep = Annotated[Services, Depends(get_services)]
