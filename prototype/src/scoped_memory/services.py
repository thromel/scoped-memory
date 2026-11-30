"""The objects every route needs, created once per app."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Annotated, Any

from fastapi import Depends, HTTPException, Request

from .config import INTERFACES, Config
from .llm import ChatClient, mark_background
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
    pool: ThreadPoolExecutor = field(
        default_factory=lambda: ThreadPoolExecutor(max_workers=32, initializer=mark_background)
    )

    def model(self) -> str:
        return self.store.settings()["model"]

    def log(self, event: str, *, request_no: int | None = None, **fields: Any) -> None:
        """Append one event to the current participant's log, tagged with the interface and the study request
        (from the request number) it belongs to."""
        number = self.turns.current if request_no is None else request_no
        if request_no is None:
            # An event of now (a phase start, a memory change): the current settings, and the latest message only if it
            # is from this phase. A message from before a reset would give the old interface and task (chaos run).
            turn, s = self.turns.latest(), self.store.settings()
        else:
            turn = self.turns.get(number)
            s = (turn.tags if turn and turn.tags else None) or self.store.settings()  # as when sent: checks end later
        self.store.append_log(
            {
                "ts": datetime.now(timezone.utc).isoformat(),
                "participant": s["participant"] or self.config.participant,
                "mode": s["mode"],
                "memory_set": s["memory_set"],
                "interface": s["memory_set"] if s["memory_set"] in INTERFACES else None,
                "request_no": number,
                **fields,  # first: a browser event must not overwrite the fields below
                "task_id": fields.get("task_id") or (turn.task_id if turn else None),
                "event": event,
            }
        )


class Sessions:
    """Every participant's own Services (their files, their conversation), found by the token in their join link.
    The model client, prompts and thread pool are shared."""

    def __init__(self, root: Services) -> None:
        self.root = root
        self._lock = threading.Lock()
        self._by_code: dict[str, Services] = {}
        self._codes: dict[str, str] = {}  # token -> participant code

    def get(self, code: str) -> Services:
        with self._lock:
            if code not in self._by_code:
                store = Store(self.root.store.data_dir, self.root.store.default_model, code=code)
                self._by_code[code] = replace(self.root, store=store, turns=Turns())
            return self._by_code[code]

    def loaded(self, code: str) -> Services | None:
        """This participant's session if it is in memory, without creating one (the live view only looks)."""
        with self._lock:
            return self._by_code.get(code)

    def token(self, code: str) -> str:
        """The participant's join token, made on first use and kept in their study.json."""
        s = self.get(code)
        study = s.store.study() or {}
        if not study.get("token"):
            study["token"] = secrets.token_urlsafe(16)
            s.store.save_study(study)
        self._codes[study["token"]] = code
        return study["token"]

    def by_token(self, token: str) -> Services | None:
        if token not in self._codes:  # after a restart: look through the participant folders once
            for code in self.root.store.participant_codes():
                study = self.root.store.read_json(self.root.store.data_dir / "participants" / code / "study.json")
                if study.get("token"):
                    self._codes[study["token"]] = code
        code = self._codes.get(token)
        return self.get(code) if code else None


PARTICIPANT_COOKIE = "participant"
RESEARCHER_COOKIE = "researcher"


def researcher_cookie(password: str) -> str:
    return hmac.new(password.encode(), b"scoped-memory researcher", hashlib.sha256).hexdigest()


def is_researcher(request: Request) -> bool:
    """Always true when no RESEARCHER_PASSWORD is set (one machine, as in the pilot)."""
    password = request.app.state.services.config.researcher_password
    cookie = request.cookies.get(RESEARCHER_COOKIE, "")
    return not password or hmac.compare_digest(cookie, researcher_cookie(password))


def require_researcher(request: Request) -> None:
    if not is_researcher(request):
        raise HTTPException(401, "Researcher sign-in needed")


def get_services(request: Request) -> Services:
    """The participant whose join link this browser opened; otherwise free use, for the researcher only."""
    token = request.cookies.get(PARTICIPANT_COOKIE)
    s = request.app.state.sessions.by_token(token) if token else None
    if s is not None:
        return s
    require_researcher(request)
    return request.app.state.services


def get_root(request: Request) -> Services:
    """Researcher pages: the whole data folder, whatever participant this browser is showing."""
    require_researcher(request)
    return request.app.state.services


ServicesDep = Annotated[Services, Depends(get_services)]
RootDep = Annotated[Services, Depends(get_root)]
