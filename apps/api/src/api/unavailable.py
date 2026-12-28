"""What people and agents get while the database is stopped or restarting."""

from __future__ import annotations

import logging
from collections.abc import Callable

from fastapi.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from engine.db import is_database_unavailable

log = logging.getLogger(__name__)

# The web app looks for this code. `/login` then shows the page for it.
CODE = "tride_unavailable"
DETAIL = "Tride is temporarily unavailable. Try again later."


class StartupCheck:
    """Runs a check at the start. Without a database it runs before the first request instead,
    so the service can start and nothing is served unchecked."""

    def __init__(self, check: Callable[[], None]) -> None:
        self._check = check
        self.is_open = False

    def run(self) -> None:
        self._check()
        self.is_open = False

    def run_or_postpone(self) -> None:
        try:
            self.run()
        except Exception as error:
            if not is_database_unavailable(error):
                raise
            log.warning("started without a database: %s", error)
            self.is_open = True


class DatabaseUnavailableMiddleware:
    """Answers 503 when there is no database.

    Not 401 for an agent, which would throw away a good login. Every other error goes on.
    """

    def __init__(self, app: ASGIApp, check: StartupCheck | None = None) -> None:
        self._app = app
        self._check = check

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        started = False

        async def remember_start(message: Message) -> None:
            nonlocal started
            started = started or message["type"] == "http.response.start"
            await send(message)

        try:
            if self._check and self._check.is_open and scope["path"] != "/healthz":
                await run_in_threadpool(self._check.run)
            await self._app(scope, receive, remember_start)
        except Exception as error:
            if started or not is_database_unavailable(error):
                raise
            log.warning("no database: %s", error)
            await _answer(Request(scope))(scope, receive, send)


def _answer(request: Request) -> Response:
    # A sign-in opens in the browser itself, where JSON would be the whole page.
    if request.method == "GET" and "text/html" in request.headers.get("accept", ""):
        return RedirectResponse("/login?error=unavailable", status_code=302)
    return JSONResponse(
        {"code": CODE, "detail": DETAIL}, status_code=503, headers={"Retry-After": "30"}
    )
