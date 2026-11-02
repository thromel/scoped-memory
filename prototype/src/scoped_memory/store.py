"""JSON files on disk: global settings and prompt edits, and per-participant memories, study state and event log.

Layout of the data folder:
    settings.json, prompts.json                  shared
    memories.json, practice_memories.json, ...   free use outside study sessions
    participants/<code>/                         one folder per study participant
"""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any

from .config import MODELS, MODES

Memory = dict[str, Any]


class Store:
    def __init__(self, data_dir: Path, default_model: str) -> None:
        self.data_dir = data_dir
        self.default_model = default_model
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()  # requests and background work share these files

    # ---------- File helpers ----------
    @staticmethod
    def read_json(path: Path, default: Any = None) -> Any:
        return json.loads(path.read_text()) if path.exists() else default

    def write_json(self, path: Path, data: Any) -> None:
        with self._lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=2))
            tmp.replace(path)  # atomic, so a crash never leaves half a file

    # ---------- Settings ----------
    @property
    def settings_path(self) -> Path:
        return self.data_dir / "settings.json"

    def settings(self) -> dict[str, Any]:
        """Current settings, with defaults for anything missing or invalid."""
        s = self.read_json(self.settings_path, {})
        return {
            "mode": s.get("mode") if s.get("mode") in MODES else "changed",
            "model": s.get("model") if s.get("model") in MODELS else self.default_model,
            "model_picker": bool(s.get("model_picker", True)),
            "participant": s.get("participant") or "",  # "" = free use outside a study session
            "memory_set": "practice" if s.get("memory_set") == "practice" else "own",
        }

    def update_settings(self, **changes: Any) -> dict[str, Any]:
        with self._lock:
            new = {**self.settings(), **changes}
            self.write_json(self.settings_path, new)
            return new

    # ---------- Participant files ----------
    def participant_dir(self) -> Path:
        """The current participant's folder; the data folder itself outside study sessions."""
        code = self.settings()["participant"]
        folder = self.data_dir / "participants" / code if code else self.data_dir
        folder.mkdir(parents=True, exist_ok=True)
        return folder

    def _memories_path(self) -> Path:
        practice = self.settings()["memory_set"] == "practice"
        return self.participant_dir() / ("practice_memories.json" if practice else "memories.json")

    def memories(self) -> list[Memory]:
        return self.read_json(self._memories_path(), [])

    def save_memories(self, memories: list[Memory]) -> None:
        self.write_json(self._memories_path(), memories)

    def study(self) -> dict[str, Any] | None:
        if not self.settings()["participant"]:
            return None
        return self.read_json(self.participant_dir() / "study.json")

    def save_study(self, study: dict[str, Any]) -> None:
        self.write_json(self.participant_dir() / "study.json", study)

    def own_memories(self) -> list[Memory] | None:
        return self.read_json(self.participant_dir() / "memories.json")

    # ---------- Event log ----------
    def append_log(self, record: dict[str, Any]) -> None:
        with self._lock, (self.participant_dir() / "log.jsonl").open("a") as f:
            f.write(json.dumps(record) + "\n")

    def read_log(self) -> list[dict[str, Any]]:
        path = self.participant_dir() / "log.jsonl"
        return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
