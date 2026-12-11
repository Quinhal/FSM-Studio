"""Application factory with explicit storage/client lifecycle and injectable settings."""

import sqlite3
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from backend.app.api.routes import entry_router, router
from backend.app.core.config import Settings
from backend.app.core.errors import AppError
from backend.app.core.middleware import RequestGuard
from backend.app.core.security import LoginLimiter
from backend.app.db.repository import Repository
from backend.app.services.agents import AgentService


class HealthResponse(BaseModel):
    """Liveness only: does not claim database or LLM readiness."""

    status: Literal["ok"] = "ok"
    service: Literal["fsm-api"] = "fsm-api"


def create_app(settings: Settings | None = None, *, agents: AgentService | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    repository = Repository(settings.database_path, max_trace_steps=settings.max_trace_steps)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await run_in_threadpool(repository.initialize)
        app.state.agents = agents if agents is not None else AgentService(settings)
        try:
            yield
        finally:
            if agents is None:
                await app.state.agents.aclose()

    app = FastAPI(title="FSM Agent API", version="0.3.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.repository = repository
    app.state.login_limiter = LoginLimiter()
    app.add_middleware(RequestGuard, settings=settings)

    @app.exception_handler(AppError)
    async def app_error(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            {"error": {"code": exc.code, "message": exc.message, "details": exc.details}},
            status_code=exc.status,
        )

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
        # FastAPI's default includes input, which can expose login passwords in responses.
        details = [{"path": list(e["loc"]), "message": e["msg"]} for e in exc.errors()]
        return JSONResponse(
            {"error": {"code": "invalid_request", "message": "请求格式无效。", "details": details}},
            status_code=422,
        )

    @app.exception_handler(sqlite3.OperationalError)
    async def storage_error(request: Request, exc: sqlite3.OperationalError) -> JSONResponse:
        return JSONResponse(
            {"error": {"code": "storage_unavailable", "message": "数据存储暂不可用，请稍后重试。"}},
            status_code=503,
        )

    app.include_router(router)
    app.include_router(entry_router)

    @app.get("/api/health", response_model=HealthResponse, tags=["health"])
    async def health() -> HealthResponse:
        return HealthResponse()

    return app


app = create_app()
