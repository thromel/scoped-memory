"""Run the server: `uv run scoped-memory` or `python -m scoped_memory`."""

from __future__ import annotations

import sys

import uvicorn

from .app import create_app
from .config import Config, ConfigError


def main() -> None:
    config = Config.from_env()
    try:
        app = create_app(config)
    except ConfigError as e:
        sys.exit(str(e))
    uvicorn.run(app, host=config.host, port=config.port)


if __name__ == "__main__":
    main()
