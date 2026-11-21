"""Application entry point; domain APIs are introduced in later stages."""

from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Liveness only: does not claim database or LLM readiness."""

    status: Literal["ok"] = "ok"
    service: Literal["fsm-api"] = "fsm-api"


def create_app() -> FastAPI:
    app = FastAPI(title="FSM Agent API", version="0.1.0")

    @app.get("/api/health", response_model=HealthResponse, tags=["health"])
    async def health() -> HealthResponse:
        return HealthResponse()

    return app


app = create_app()
