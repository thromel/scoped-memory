"""Equal waits before an answer in both interfaces (load test, Dec 1).

Scoped Memory checks the request against every saved rule before answering (a match, then a confirmation, two model
calls in a row), so its answers started about 3 s later than Memory List's, and later still as rules accumulated.
Memory List is therefore yoked to it: before each study answer it waits as long as a Scoped Memory rule check took at
the same task position (its place among the interface's 12 tasks), drawn at random from the checks recorded so far,
including the zero waits before anyone has saved a rule. Both interfaces then wait for the same distribution of times.
The checks are kept in the data folder, so a restart keeps them; the analysis reads the waits from the log
(request_sent: rule_check_ms in Scoped Memory, yoked_delay_ms in Memory List).
"""

from __future__ import annotations

import json
import random
import threading
from pathlib import Path
from typing import Any

from .study import interface_tasks

FILE = "answer_waits.json"
KEEP = 60  # the latest checks per task position
_lock = threading.Lock()  # one file for all participants


def task_position(study: dict[str, Any], task_id: str | None) -> int | None:
    """The task's place (0-11) among its interface's tasks, or None outside a study task."""
    if not task_id or not (study.get("assignment") or {}).get("ok"):
        return None
    for version in (0, 1):
        for i, task in enumerate(interface_tasks(study, version)):
            if task["task_id"] == task_id:
                return i
    return None


def _read(path: Path) -> dict[str, list[int]]:
    try:
        return json.loads(path.read_text()) if path.exists() else {}
    except (OSError, ValueError):
        return {}


def record(store: Any, position: int, ms: int) -> None:
    """A Scoped Memory rule check took ms at this task position."""
    path = store.data_dir / FILE
    with _lock:
        waits = _read(path)
        waits[str(position)] = [*waits.get(str(position), []), ms][-KEEP:]
        store.write_json(path, waits)


def draw(store: Any, position: int, rng: random.Random | None = None) -> int:
    """How long Memory List waits at this task position: one recorded Scoped Memory check there, or at any position
    when none is recorded there yet; 0 before any Scoped Memory check at all."""
    with _lock:
        waits = _read(store.data_dir / FILE)
    pool = waits.get(str(position)) or [ms for v in waits.values() for ms in v]
    return (rng or random).choice(pool) if pool else 0
