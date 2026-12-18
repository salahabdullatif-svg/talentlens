"""HTTP API served on 127.0.0.1 to the desktop UI."""

from __future__ import annotations

import hmac
import secrets as pysecrets

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .. import __version__
from ..errors import EngineError
from ..security.rbac import authorize
from ..state import EngineState
from . import (
    routes_alerts,
    routes_backup,
    routes_cards,
    routes_compare,
    routes_insights,
    routes_jobs,
    routes_library,
    routes_llm,
    routes_privacy,
    routes_search,
    routes_settings,
    routes_sources,
    routes_sync,
    routes_system,
    routes_users,
    routes_vault,
    routes_workflow,
)


def create_app(state: EngineState) -> FastAPI:
    app = FastAPI(
        title="TalentLens Engine",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.engine = state
    expected = f"Bearer {state.handshake.token}".encode()

    @app.middleware("http")
    async def require_session_token(request: Request, call_next):
        if request.method == "OPTIONS":
            return await call_next(request)
        supplied = request.headers.get("authorization", "").encode()
        if not hmac.compare_digest(supplied, expected):
            return JSONResponse(
                {"error": {"code": "unauthorized", "message": "Invalid session token."}},
                status_code=401,
            )
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    # Added after the token check so it wraps it and can answer CORS preflights.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=state.handshake.allowed_origins,
        allow_methods=["GET", "POST", "PUT", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.exception_handler(EngineError)
    async def engine_error(_: Request, exc: EngineError):
        return JSONResponse(
            {"error": {"code": exc.code, "message": exc.message}}, status_code=exc.status_code
        )

    for module in (
        routes_system,
        routes_vault,
        routes_settings,
        routes_llm,
        routes_library,
        routes_sources,
        routes_search,
        routes_cards,
        routes_jobs,
        routes_compare,
        routes_insights,
        routes_workflow,
        routes_alerts,
        routes_backup,
        routes_privacy,
        routes_users,
        routes_sync,
    ):
        # Roles are checked on every route (M8, ADR-055); single-user mode passes.
        app.include_router(module.router, dependencies=[Depends(authorize)])
    return app


def new_session_token() -> str:
    return pysecrets.token_urlsafe(32)
