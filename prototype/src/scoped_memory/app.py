"""The FastAPI app: API routes plus the static chat interface."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib import resources

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from . import __version__
from .config import Config
from .llm import AlephClient, ChatClient, MockClient
from .prompts import Prompts
from .routes import ROUTERS
from .services import Services
from .store import Store

STATIC = resources.files("scoped_memory") / "static"


def create_app(config: Config | None = None, llm: ChatClient | None = None) -> FastAPI:
    """Build the app. Tests pass their own config and model client."""
    config = config or Config.from_env()
    config.validate()
    store = Store(config.data_dir, config.default_model)
    if llm is None:
        llm = MockClient() if config.mock else AlephClient(config.base_url, config.api_key)
    services = Services(config=config, store=store, prompts=Prompts(store), llm=llm)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        services.pool.shutdown(wait=False, cancel_futures=True)

    app = FastAPI(title="Scoped Memory", version=__version__, lifespan=lifespan)
    app.state.services = services
    for router in ROUTERS:
        app.include_router(router)

    @app.middleware("http")
    async def no_cache(request: Request, call_next):
        response = await call_next(request)
        if not request.url.path.startswith("/api"):
            response.headers["Cache-Control"] = "no-cache"  # browsers pick up updates during a study
        return response

    app.mount("/static", StaticFiles(directory=str(STATIC)), name="static")

    @app.get("/", include_in_schema=False)
    def index() -> FileResponse:
        return FileResponse(str(STATIC / "index.html"))

    return app
