"""JSON files on disk: prompt edits, and per-participant settings, memories, study state and event log.

Layout of the data folder:
    prompts.json                                 shared
    settings.json, memories.json, ...            free use outside study sessions (the researcher)
    participants/<code>/                         one folder per study participant, with its own Store:
        settings.json                            this participant's interface (memory set and mode)
        study.json, log.jsonl                    progress, answers and the event log
        memories_<interface>.json                each interface's own copy of the original memories
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from .config import INTERFACES, MODELS, MODES

Memory = dict[str, Any]


class Store:
    def __init__(self, data_dir: Path, default_model: str, code: str = "") -> None:
        """One participant's files when code is given; free use (no participant) otherwise."""
        self.data_dir = data_dir
        self.default_model = default_model
        self.code = code
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()  # requests and background work share these files

    # ---------- File helpers ----------
    @staticmethod
    def read_json(path: Path, default: Any = None) -> Any:
        return json.loads(path.read_text()) if path.exists() else default

    def write_json(self, path: Path, data: Any) -> None:
        with self.lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=2))
            tmp.replace(path)  # atomic, so a crash never leaves half a file

    # ---------- Settings ----------
    @property
    def settings_path(self) -> Path:
        return self.participant_dir() / "settings.json"

    def settings(self) -> dict[str, Any]:
        """Current settings, with defaults for anything missing or invalid."""
        s = self.read_json(self.settings_path, {})
        return {
            "mode": s.get("mode") if s.get("mode") in MODES else "changed",
            "model": s.get("model") if s.get("model") in MODELS else self.default_model,
            "model_picker": bool(s.get("model_picker", True)),
            "participant": self.code,  # "" = free use outside a study session
            # practice, own (free use), or an interface name: each interface has its own memory store
            "memory_set": s.get("memory_set") if s.get("memory_set") in ("practice", *INTERFACES) else "own",
            "effect_sample_n": int(s.get("effect_sample_n") or 40),
        }

    def update_settings(self, **changes: Any) -> dict[str, Any]:
        with self.lock:
            new = {**self.settings(), **changes}
            self.write_json(self.settings_path, new)
            return new

    # ---------- Participant files ----------
    def participant_dir(self) -> Path:
        """This participant's folder; the data folder itself outside study sessions."""
        folder = self.data_dir / "participants" / self.code if self.code else self.data_dir
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def _memories_path(self) -> Path:
        name = {"own": "memories.json", "practice": "practice_memories.json"}
        memory_set = self.settings()["memory_set"]
        return self.participant_dir() / name.get(memory_set, f"memories_{memory_set}.json")

    def memories(self) -> list[Memory]:
        return self.read_json(self._memories_path(), [])

    def save_memories(self, memories: list[Memory], *, fresh: bool = False) -> None:
        """Save the memory list. fresh: a new copy, so the removed list (for Restore) starts empty too."""
        self.write_json(self._memories_path(), memories)
        if fresh:
            self.save_removed([])

    def _removed_path(self) -> Path:
        path = self._memories_path()
        return path.with_name(f"{path.stem}_removed.json")

    def removed(self) -> list[Memory]:
        """Memories removed from this memory list, newest last, for the sidebar's Restore."""
        return self.read_json(self._removed_path(), [])

    def save_removed(self, removed: list[Memory]) -> None:
        self.write_json(self._removed_path(), removed)

    def study(self) -> dict[str, Any] | None:
        if not self.code:
            return None
        return self.read_json(self.participant_dir() / "study.json")

    def save_study(self, study: dict[str, Any]) -> None:
        self.write_json(self.participant_dir() / "study.json", study)

    def participant_codes(self) -> list[str]:
        folder = self.data_dir / "participants"
        return sorted(p.name for p in folder.iterdir() if (p / "study.json").exists()) if folder.exists() else []

    # ---------- Event log ----------
    def append_log(self, record: dict[str, Any]) -> None:
        with self.lock, (self.participant_dir() / "log.jsonl").open("a") as f:
            f.write(json.dumps(record) + "\n")

    def read_log(self, folder: Path | None = None) -> list[dict[str, Any]]:
        """Every complete event. A line still being appended (by another participant's request or a background
        check: an export reads while sessions run, and appends are not atomic) waits for the next read."""
        path = (folder or self.participant_dir()) / "log.jsonl"
        if not path.exists():
            return []
        complete = path.read_text().rpartition("\n")[0]
        return [json.loads(line) for line in complete.splitlines() if line]
