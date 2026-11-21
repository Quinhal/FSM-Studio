"""Bound incoming JSON before parsing; reject cross-origin cookie mutations."""

import asyncio
import time

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from backend.app.core.config import Settings

MAX_REQUEST_BYTES = 65536
BODY_TIMEOUT_SECONDS = 10.0


class RequestGuard:
    def __init__(self, app: ASGIApp, settings: Settings):
        self.app = app
        self.settings = settings

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        scope.setdefault("state", {})["started_at"] = time.monotonic()
        request = Request(scope)

        async def reject(status: int, code: str, message: str) -> None:
            await JSONResponse({"error": {"code": code, "message": message}}, status_code=status)(
                scope, receive, send
            )

        if request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            origin = request.headers.get("origin")
            same_origin = f"{request.url.scheme}://{request.url.netloc}"
            if origin and origin not in {*self.settings.allowed_origins, same_origin}:
                await reject(403, "origin_forbidden", "不允许跨站修改请求。")
                return
            media_type = request.headers.get("content-type", "").split(";", 1)[0].lower()
            if media_type != "application/json":
                await reject(415, "json_required", "请求必须使用 application/json。")
                return

        body = bytearray()
        try:
            async with asyncio.timeout(BODY_TIMEOUT_SECONDS):
                while True:
                    message = await receive()
                    if message["type"] == "http.disconnect":
                        return
                    body.extend(message.get("body", b""))
                    if len(body) > MAX_REQUEST_BYTES:
                        await reject(413, "request_too_large", "请求体不能超过 64 KiB。")
                        return
                    if not message.get("more_body", False):
                        break
        except TimeoutError:
            await reject(408, "body_timeout", "请求体接收超时。")
            return

        delivered = False

        async def replay() -> Message:
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            return {"type": "http.request", "body": bytes(body), "more_body": False}

        async def no_cache(message: Message) -> None:
            if message["type"] == "http.response.start":
                message.setdefault("headers", []).append((b"cache-control", b"no-store"))
            await send(message)

        await self.app(scope, replay, no_cache)
