"""The researcher's live view (/admin): every participant's progress, their events as they are logged, and the load on
the model server. The page polls every few seconds; each poll reads only the lines the logs gained since the last one,
so a long session costs no more to watch than a short one."""

from __future__ import annotations

import json
import threading
from collections import deque
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Request

from ..services import RootDep
from ..study import interface_of, interface_tasks

router = APIRouter(prefix="/api/admin", tags=["admin"])

KEEP = 3000  # events kept in memory for the feed; counts below cover the whole log
SENT = 500  # events sent at most per poll (the first poll gets the latest ones)
HEAVY = {"system_prompt", "prompt_versions"}  # long and the same for every message: left out of the feed
LONGEST = 1500  # characters kept of any text field in the feed
MEMORY_EVENTS = {"memory_added", "memory_edited", "memory_removed", "memory_restored", "rule_saved", "rule_removed"}


class Live:
    """Where each participant's log was read up to, their running counts, and the latest events of everyone."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.offsets: dict[str, int] = {}
        self.counts: dict[str, dict[str, Any]] = {}
        self.events: deque[dict[str, Any]] = deque(maxlen=KEEP)
        self.seq = 0

    def read(self, root: Any) -> None:
        with self.lock:
            for code in root.store.participant_codes():
                path = root.store.data_dir / "participants" / code / "log.jsonl"
                if not path.exists():
                    continue
                start = self.offsets.get(code, 0)
                with path.open("rb") as f:
                    f.seek(start)
                    data = f.read()
                end = data.rfind(b"\n") + 1  # a line still being written waits for the next poll
                self.offsets[code] = start + end
                for line in data[:end].splitlines():
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    self.seq += 1
                    self._add(code, {**event, "participant": code, "seq": self.seq})

    def _add(self, code: str, e: dict[str, Any]) -> None:
        c = self.counts.setdefault(code, {"messages": 0, "errors": 0, "memory_changes": 0, "tasks_done": 0})
        c["messages"] += e["event"] == "request_sent"
        c["errors"] += e["event"] == "error_shown"
        c["memory_changes"] += e["event"] in MEMORY_EVENTS
        c["tasks_done"] += e["event"] == "task_done"
        c["last_ts"], c["last_event"] = e.get("ts"), e["event"]
        if e.get("interface"):
            c["interface"] = e["interface"]
        self.events.append({k: _short(v) for k, v in e.items() if k not in HEAVY})


def _short(value: Any) -> Any:
    if isinstance(value, str) and len(value) > LONGEST:
        return value[:LONGEST] + "…"
    return value


def _participant(request: Request, root: Any, code: str, counts: dict[str, Any]) -> dict[str, Any]:
    study = root.store.read_json(root.store.data_dir / "participants" / code / "study.json", {}) or {}
    order = [interface_of(study, v) for v in (0, 1)] if study.get("first_interface") else []
    tasks = [len(interface_tasks(study, v)) for v in (0, 1)] if (study.get("assignment") or {}).get("ok") else []
    loaded = request.app.state.sessions.loaded(code)  # never creates a session just to look at it
    checking = 0
    if loaded:  # answers whose memory checks are still running (in memory only, so 0 after a restart)
        # task messages only: their checks are recorded when they finish (routes/chat.py record_effects)
        turns = loaded.turns.current_turns()
        checking = sum(1 for t in turns if t.task_id and t.answer is not None and t.effects is None)
    return {
        "participant": code,
        "cell": study.get("cell"),
        "block": study.get("block"),
        "order": order,
        "step": study.get("step", 0),
        "phase": study.get("phase"),
        "task_i": study.get("task_i", 0),
        "tasks": tasks,
        "created": study.get("created"),
        "completed": study.get("completed"),
        "ui_version": study.get("ui_version"),
        "sets_per_interface": study.get("sets_per_interface"),
        "checking": checking,
        **counts,
    }


@router.get("/live")
def live(request: Request, root: RootDep, since: int = 0) -> dict[str, Any]:
    """Everything since event number `since`. A `seq` lower than `since` means the server restarted: start again."""
    state: Live = request.app.state.live
    state.read(root)
    now = datetime.now(timezone.utc)
    recent = (now - timedelta(minutes=5)).isoformat()
    with state.lock:
        events = [e for e in state.events if e["seq"] > since][-SENT:]
        errors_5_min = sum(1 for e in state.events if e["event"] == "error_shown" and (e.get("ts") or "") >= recent)
        counts = {code: dict(c) for code, c in state.counts.items()}
        seq = state.seq
    pool = root.pool
    running = getattr(root.llm, "running", None)
    return {
        "now": now.isoformat(),
        "seq": seq,
        "events": events,
        "participants": [_participant(request, root, c, counts.get(c, {})) for c in root.store.participant_codes()],
        "health": {
            # ponytail: reads the executor's private queue; enough for a glance, not an API
            "checks_queued": pool._work_queue.qsize(),
            "model_calls_running": running() if running else None,
            "model_calls_max": getattr(root.llm, "max_calls", None),
            "errors_last_5_min": errors_5_min,
            "mock": root.config.mock,
            "model": root.store.settings()["model"],
        },
    }
