"""Runtime configuration, read from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

# How memory shows under each answer: nothing, memory names, or effect lines with switches and rules.
MODES = ("hidden", "used", "changed")

# Study 2 compares two interfaces; researcher-facing names, and the mode each one shows.
# Participants only ever see "Assistant A" (the first in their session) and "Assistant B".
INTERFACES = {"memory_list": "used", "scoped_memory": "changed"}

# Answers, and the answers written without each memory, use the same temperature so that effect lines
# compare like with like. 0 keeps the comparison from picking up random variation (Study 2 protocol, section 8).
ANSWER_TEMPERATURE = 0.0

# Always-on Aleph chat models that fit the prototype (benchmarked Nov 2026). The Gemma 4 models are left out:
# their reasoning used the whole output budget and returned empty answers.
MODELS = {
    "gpt-oss-120b": "GPT-OSS 120B",
    "qwen35-122b": "Qwen 3.5 122B",
    "gpt-oss-20b": "GPT-OSS 20B",
    "qwen38-27b": "Qwen 3.8 27B",
}

ALEPH_URL = "https://inference.vulcan.alliancecan.ca/v1"


class ConfigError(RuntimeError):
    """The configuration cannot start the app."""


@dataclass(frozen=True)
class Config:
    api_key: str = ""
    base_url: str = ALEPH_URL
    default_model: str = "qwen35-122b"  # the model the task sets were pre-tested on
    # The outcome judge (score.py, pretest.py). On 60 fresh pre-test answers it agreed with Claude's blind verdicts
    # best with the APPLIED rules as they are (kappa 0.83; "applied" for 2 of 30 answers written without the memory).
    # A stricter "typical answer" rule, and GPT-OSS 120B with it, did worse (kappa 0.56 to 0.70; Nov 26).
    judge_model: str = "qwen35-122b"
    data_dir: Path = Path("data")
    study_dir: Path = Path("study")  # researcher-edited study content: the consent text
    mock: bool = False
    participant: str = "P00"  # code written to the log outside study sessions
    host: str = "127.0.0.1"
    port: int = 8000
    researcher_password: str = ""  # set when participants reach the server from other devices
    model_calls: int = 14  # model calls running at once, across all participants
    model_rate: float = 4  # model calls started per second, across all participants

    @classmethod
    def from_env(cls) -> Config:
        """Build the config from environment variables. The API key is never read from anywhere else."""
        env = os.environ
        return cls(
            api_key=env.get("TYK_KEY", "").strip(),
            base_url=env.get("BASE_URL", ALEPH_URL),
            default_model=env.get("MODEL", "qwen35-122b"),
            judge_model=env.get("JUDGE_MODEL", "qwen35-122b"),
            data_dir=Path(env.get("SCOPED_MEMORY_DATA_DIR", "data")),
            study_dir=Path(env.get("SCOPED_MEMORY_STUDY_DIR", "study")),
            mock=env.get("MOCK") == "1",
            participant=env.get("PARTICIPANT", "P00"),
            host=env.get("HOST", "127.0.0.1"),
            port=int(env.get("PORT", "8000")),
            researcher_password=env.get("RESEARCHER_PASSWORD", ""),
            model_calls=int(env.get("MODEL_CALLS", "14")),
            model_rate=float(env.get("MODEL_RATE", "4")),
        )

    def validate(self) -> None:
        if not self.mock and not self.api_key:
            raise ConfigError(
                "TYK_KEY is not set. Start with: TYK_KEY=$(security find-generic-password -a TYK_KEY -w) "
                "uv run scoped-memory  (or MOCK=1 for fake answers)"
            )
        if self.host not in ("127.0.0.1", "localhost", "::1") and not self.researcher_password:
            raise ConfigError(f"HOST={self.host} lets other devices in: set RESEARCHER_PASSWORD, or every device can "
                              "export all participants' data")  # fmt: skip
        if self.default_model not in MODELS:
            raise ConfigError(f"MODEL must be one of: {', '.join(MODELS)}")
