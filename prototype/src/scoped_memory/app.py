"""The FastAPI app: API routes plus the static chat interface."""

from __future__ import annotations

import hmac
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib import resources

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles

from . import __version__
from .config import Config
from .llm import AlephClient, ChatClient, MockClient
from .prompts import Prompts
from .routes import ROUTERS
from .routes.admin import Live
from .schemas import LoginIn
from .services import (
    PARTICIPANT_COOKIE,
    RESEARCHER_COOKIE,
    Services,
    Sessions,
    is_researcher,
    researcher_cookie,
)
from .store import Store

STATIC = resources.files("scoped_memory") / "static"

# Participants never see this page: their join link takes them straight to their session.
LOGIN_PAGE = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Researcher sign-in</title>
<form style="font: 16px system-ui; max-width: 320px; margin: 20vh auto; display: grid; gap: 8px">
<p>Participants: please open the link the researcher gave you.</p>
<label>Researcher password <input type="password" name="password" autofocus style="width: 100%"></label>
<button>Sign in</button><p id="error" role="alert"></p></form>
<script>
document.querySelector("form").onsubmit = async e => {
  e.preventDefault();
  const r = await fetch("/api/login", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ password: e.target.password.value }) });
  const next = new URLSearchParams(location.search).get("next");
  if (r.ok) location.href = next === "/admin" ? next : "/";  // only this page: no redirect to anywhere else
  else document.getElementById("error").textContent = "Wrong password.";
};
</script>"""


def create_app(config: Config | None = None, llm: ChatClient | None = None) -> FastAPI:
    """Build the app. Tests pass their own config and model client."""
    config = config or Config.from_env()
    config.validate()
    store = Store(config.data_dir, config.default_model)
    if llm is None:
        llm = (
            MockClient()
            if config.mock
            else AlephClient(
                config.base_url, config.api_key, max_calls=config.model_calls, per_second=config.model_rate
            )
        )
    services = Services(config=config, store=store, prompts=Prompts(store), llm=llm)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        yield
        services.pool.shutdown(wait=True)  # let pending checks finish and log their effects

    app = FastAPI(title="Scoped Memory", version=__version__, lifespan=lifespan)
    app.state.services = services
    app.state.sessions = Sessions(services)
    app.state.live = Live()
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
    def index(request: Request) -> Response:
        token = request.cookies.get(PARTICIPANT_COOKIE)
        if not (token and app.state.sessions.by_token(token)) and not is_researcher(request):
            return RedirectResponse("/login")
        return FileResponse(str(STATIC / "index.html"))

    @app.get("/admin", include_in_schema=False)
    def admin(request: Request) -> Response:
        """The researcher's live view of every session."""
        if not is_researcher(request):
            return RedirectResponse("/login?next=/admin")
        return FileResponse(str(STATIC / "admin.html"))

    @app.get("/join/{token}", include_in_schema=False)
    def join(token: str, request: Request) -> Response:
        """A participant's link: this browser now shows that participant's session."""
        if app.state.sessions.by_token(token) is None:
            raise HTTPException(404, "This link is not valid. Please ask the researcher.")
        response = RedirectResponse("/")
        response.set_cookie(PARTICIPANT_COOKIE, token, httponly=True, samesite="lax",
                            secure=request.url.scheme == "https")  # fmt: skip
        return response

    @app.get("/login", include_in_schema=False)
    def login_page() -> HTMLResponse:
        return HTMLResponse(LOGIN_PAGE)

    @app.post("/api/login", include_in_schema=False)
    def login(body: LoginIn, request: Request) -> Response:
        password = config.researcher_password
        if password and not hmac.compare_digest(body.password, password):
            raise HTTPException(401, "Wrong password")
        response = Response(status_code=204)
        if password:
            response.set_cookie(RESEARCHER_COOKIE, researcher_cookie(password), httponly=True, samesite="lax",
                                secure=request.url.scheme == "https")  # fmt: skip
        return response

    return app
