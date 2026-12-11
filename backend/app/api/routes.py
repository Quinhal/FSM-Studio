"""Authenticated model lifecycle and backend-authoritative simulation routes."""

import asyncio
import secrets
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from starlette.concurrency import run_in_threadpool
from starlette.responses import RedirectResponse

from backend.app.api.contracts import (
    ClarificationRequest,
    ConfirmRequest,
    DeleteModelRequest,
    EmptyRequest,
    GenerateRequest,
    LoginRequest,
    RestoreModelRequest,
    SimulationRequest,
    StepRequest,
    VersionRequest,
)
from backend.app.core.errors import AppError
from backend.app.core.security import (
    COOKIE_NAME,
    password_matches,
    require_auth_config,
    token_hash,
)


async def require_session(request: Request) -> None:
    settings = request.app.state.settings
    require_auth_config(settings)
    token = request.cookies.get(COOKIE_NAME, "")
    if len(token) != 43 or not await run_in_threadpool(
        request.app.state.repository.get_session, token_hash(token, settings)
    ):
        raise AppError(401, "unauthenticated", "请先登录，或重新登录已过期的会话。")


router = APIRouter(prefix="/api")
entry_router = APIRouter()
protected = APIRouter(dependencies=[Depends(require_session)])


async def establish_session(request: Request, response: Response) -> None:
    settings = request.app.state.settings
    repository = request.app.state.repository
    previous = request.cookies.get(COOKIE_NAME)
    if previous:
        await run_in_threadpool(repository.delete_session, token_hash(previous, settings))
    token = secrets.token_urlsafe(32)
    await run_in_threadpool(
        repository.create_session,
        token_hash(token, settings),
        time.time() + settings.session_ttl_seconds,
    )
    response.set_cookie(
        COOKIE_NAME,
        token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.session_ttl_seconds,
        path="/api",
    )


@router.post("/auth/login", tags=["auth"])
async def login(body: LoginRequest, request: Request, response: Response) -> dict:
    settings = request.app.state.settings
    require_auth_config(settings)
    request.app.state.login_limiter.check()
    if not password_matches(body.password, settings):
        raise AppError(401, "invalid_password", "共享口令不正确。")
    await establish_session(request, response)
    return {"authenticated": True}


@entry_router.get("/fsm2026", include_in_schema=False)
async def demo_entry(request: Request) -> Response:
    require_demo_entry(request)
    # The API-scoped cookie is sent on this second hop, allowing the existing
    # login rotation to revoke it before issuing the replacement session.
    return RedirectResponse(
        "/api/auth/demo-entry", status_code=303, headers={"Referrer-Policy": "no-referrer"}
    )


def require_demo_entry(request: Request) -> None:
    if not request.app.state.settings.demo_entry_enabled:
        raise AppError(404, "not_found", "页面不存在。")
    require_auth_config(request.app.state.settings)


@router.get("/auth/demo-entry", include_in_schema=False)
async def demo_login(request: Request) -> Response:
    require_demo_entry(request)
    request.app.state.login_limiter.check()
    response = RedirectResponse("/", status_code=303, headers={"Referrer-Policy": "no-referrer"})
    await establish_session(request, response)
    return response


@router.post("/auth/logout", tags=["auth"])
async def logout(body: EmptyRequest, request: Request, response: Response) -> dict:
    settings = request.app.state.settings
    token = request.cookies.get(COOKIE_NAME)
    if token and settings.session_secret:
        await run_in_threadpool(
            request.app.state.repository.delete_session, token_hash(token, settings)
        )
    response.delete_cookie(
        COOKIE_NAME, path="/api", secure=settings.cookie_secure, httponly=True, samesite="lax"
    )
    return {"authenticated": False}


@protected.get("/auth/me", tags=["auth"])
async def me() -> dict:
    return {"authenticated": True}


@asynccontextmanager
async def total_deadline(
    request: Request, seconds: float
) -> AsyncIterator[tuple[float, asyncio.Timeout]]:
    deadline = request.state.started_at + seconds
    if deadline <= time.monotonic():
        raise AppError(504, "request_timeout", "处理超过总时限，请稍后重试。")
    try:
        async with asyncio.timeout(max(0, deadline - time.monotonic())) as timer:
            yield deadline, timer
    except TimeoutError as exc:
        raise AppError(504, "request_timeout", "处理超过总时限，请稍后重试。") from exc


async def persist_before_deadline(
    timer: asyncio.Timeout, operation, *args, deadline: float
) -> dict:
    """Resolve the commit outcome before replying, even at the timeout boundary.

    Repository checks deadline before commit. Once SQLite commit has started it
    cannot be safely cancelled; report its actual outcome rather than a false 504.
    External cancellation still propagates after the short write is collected.
    """
    task = asyncio.create_task(asyncio.to_thread(operation, *args, deadline=deadline))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        if timer.expired():
            return await task
        try:
            await task
        except Exception:
            pass
        raise


@protected.get("/fsm/models", tags=["models"])
async def list_models(
    request: Request,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
) -> dict:
    return await run_in_threadpool(request.app.state.repository.list_models, limit, offset)


@protected.get("/fsm/models/{model_id}", tags=["models"])
async def get_model(
    model_id: str,
    request: Request,
    version_limit: Annotated[int, Query(ge=1, le=100)] = 20,
    version_offset: Annotated[int, Query(ge=0, le=2**63 - 1)] = 0,
) -> dict:
    return await run_in_threadpool(
        request.app.state.repository.get_model, model_id, version_limit, version_offset
    )


@protected.post("/fsm/models", status_code=201, tags=["models"])
async def generate(body: GenerateRequest, request: Request) -> dict:
    async with total_deadline(request, request.app.state.settings.agent1_total_timeout) as budget:
        deadline, timer = budget
        result = await request.app.state.agents.generate(body.user_input, body.input_type)
        if not result.can_confirm:
            raise AppError(
                422,
                "input_rejected",
                result.model.rejection_reason if result.model else "输入不能形成有效状态机。",
            )
        return await persist_before_deadline(
            timer, request.app.state.repository.create_model, result.model, deadline=deadline
        )


@protected.post("/fsm/models/{model_id}/clarifications", tags=["models"])
async def clarify(model_id: str, body: ClarificationRequest, request: Request) -> dict:
    async with total_deadline(request, request.app.state.settings.agent2_total_timeout) as budget:
        deadline, timer = budget
        repository = request.app.state.repository
        model = await run_in_threadpool(repository.get_model, model_id)
        if model["latest_version_id"] != body.model_version_id:
            raise AppError(409, "model_version_conflict", "模型已更新，请重新读取后再修订。")
        version = await run_in_threadpool(repository.get_version, body.model_version_id)
        result = await request.app.state.agents.revise(version["document"], body.clarifications)
        if not result.can_confirm:
            raise AppError(422, "input_rejected", "此次修订未形成有效状态机，原版本保留。")
        return await persist_before_deadline(
            timer,
            repository.revise_model,
            model_id,
            body.model_version_id,
            result.model,
            deadline=deadline,
        )


@protected.post("/fsm/models/{model_id}/confirm", tags=["models"])
async def confirm(model_id: str, body: ConfirmRequest, request: Request) -> dict:
    return await run_in_threadpool(
        request.app.state.repository.confirm_model,
        model_id,
        body.model_version_id,
        body.accept_defaults,
    )


@protected.post("/fsm/models/{model_id}/restore", tags=["models"])
async def restore_model(model_id: str, body: RestoreModelRequest, request: Request) -> dict:
    return await run_in_threadpool(
        request.app.state.repository.restore_model,
        model_id,
        body.model_version_id,
        body.source_version_id,
    )


@protected.delete("/fsm/models/{model_id}", tags=["models"])
async def delete_model(model_id: str, body: DeleteModelRequest, request: Request) -> dict:
    await run_in_threadpool(
        request.app.state.repository.delete_model, model_id, body.model_version_id
    )
    return {"deleted": True}


@protected.post("/simulations", status_code=201, tags=["simulations"])
async def create_simulation(body: SimulationRequest, request: Request) -> dict:
    return await run_in_threadpool(
        request.app.state.repository.create_simulation, body.model_version_id
    )


@protected.post("/simulations/{trace_id}/steps", tags=["simulations"])
async def step(trace_id: str, body: StepRequest, request: Request) -> dict:
    return await run_in_threadpool(
        request.app.state.repository.step, trace_id, body.event_id, body.expected_version
    )


@protected.post("/simulations/{trace_id}/undo", tags=["simulations"])
async def undo(trace_id: str, body: VersionRequest, request: Request) -> dict:
    return await run_in_threadpool(
        request.app.state.repository.undo, trace_id, body.expected_version
    )


@protected.get("/traces/{trace_id}", tags=["simulations"])
async def get_trace(trace_id: str, request: Request) -> dict:
    return await run_in_threadpool(request.app.state.repository.get_trace, trace_id)


@protected.post("/traces/{trace_id}/review", tags=["agents"])
async def review(trace_id: str, body: VersionRequest, request: Request) -> dict:
    async with total_deadline(request, request.app.state.settings.agent3_total_timeout):
        repository = request.app.state.repository
        trace = await run_in_threadpool(repository.get_trace, trace_id)
        if trace["version"] != body.expected_version:
            raise AppError(409, "trace_version_conflict", "轨迹已变化，请重新读取后复盘。")
        version = await run_in_threadpool(repository.get_version, trace["model_version_id"])
        result = await request.app.state.agents.review(version["document"], trace)
        return {
            "trace_id": trace_id,
            "model_version_id": trace["model_version_id"],
            "trace_version": trace["version"],
            **result,
        }


router.include_router(protected)
