"""OpenAI-compatible, non-streaming Agent calls with bounded self correction."""

import asyncio
import json
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Protocol

import httpx

from backend.app.core.errors import AppError
from backend.app.domain.fsm import validate_fsm
from backend.app.prompts import MODEL_RULES, REVIEW_RULES, load_prompt, render_prompt
from backend.app.schemas.fsm import FSMValidationResult
from backend.app.services.codex_cli import CodexCli

MAX_RESPONSE_BYTES = 256 * 1024


class AgentSettings(Protocol):
    llm_base_url: str
    llm_api_key: str
    llm_model: str
    llm_concurrency: int
    review_concurrency: int
    llm_queue_timeout: float
    agent1_timeout: float
    agent2_timeout: float
    agent3_timeout: float
    agent1_total_timeout: float
    agent2_total_timeout: float
    agent3_total_timeout: float


@dataclass(frozen=True)
class Completion:
    text: str
    complete: bool
    usage: dict[str, int]


class AgentService:
    """One instance per app/event loop; A1/A2 share slots through their repair.

    The API owns persistence and wraps this service in the same overall deadline.
    Token counters include successful upstream responses, including repair calls;
    absent provider usage is not guessed. No user content or keys are logged.
    """

    def __init__(self, settings: AgentSettings, client: httpx.AsyncClient | None = None):
        self.settings = settings
        self._own_client = client is None
        self._client = client or httpx.AsyncClient(
            transport=httpx.AsyncHTTPTransport(retries=0),
            follow_redirects=False,
            trust_env=False,
        )
        self._model_slots = asyncio.Semaphore(settings.llm_concurrency)
        self._review_slots = asyncio.Semaphore(settings.review_concurrency)
        self._codex = None
        self._waiting = 0
        if getattr(settings, "llm_api_style", "") == "codex_cli":
            self._codex = CodexCli(settings)
            self._model_slots = self._review_slots = asyncio.Semaphore(1)
        self.usage_totals: dict[str, int] = {}

    async def aclose(self) -> None:
        if self._codex is not None:
            await self._codex.aclose()
        if self._own_client:
            await self._client.aclose()

    def _require_configuration(self) -> None:
        if not self.settings.llm_api_key or not self.settings.llm_model:
            raise AppError(503, "llm_not_configured", "尚未配置大模型服务。")

    @asynccontextmanager
    async def _slot(self, pool: asyncio.Semaphore) -> AsyncIterator[None]:
        if (
            self._codex is not None
            and pool.locked()
            and self._waiting >= self.settings.codex_queue_limit
        ):
            raise AppError(503, "llm_busy", "Codex 请求队列已满，请稍后重试。")
        self._waiting += 1
        try:
            async with asyncio.timeout(self.settings.llm_queue_timeout):
                await pool.acquire()
        except TimeoutError:
            raise AppError(503, "llm_busy", "大模型服务繁忙，请稍后重试。") from None
        finally:
            self._waiting -= 1
        try:
            yield
        finally:
            pool.release()

    async def _completion(
        self,
        messages: list[dict[str, str]],
        *,
        timeout: float,
        temperature: float,
        max_tokens: int,
        json_output: bool,
    ) -> Completion:
        if self._codex is not None:
            text, usage = await self._codex.complete(
                messages, timeout=timeout, json_output=json_output
            )
            for key, count in usage.items():
                self.usage_totals[key] = self.usage_totals.get(key, 0) + count
            return Completion(text, True, usage)
        responses_api = getattr(self.settings, "llm_api_style", "chat_completions") == "responses"
        body = {
            "model": self.settings.llm_model,
            "temperature": temperature,
            "stream": False,
        }
        body["input" if responses_api else "messages"] = messages
        body["max_output_tokens" if responses_api else "max_tokens"] = max_tokens
        if responses_api:
            body["store"] = False
        if json_output:
            if responses_api:
                body["text"] = {"format": {"type": "json_object"}}
            else:
                body["response_format"] = {"type": "json_object"}
        try:
            async with asyncio.timeout(timeout):
                async with self._client.stream(
                    "POST",
                    self.settings.llm_base_url.rstrip("/")
                    + ("/responses" if responses_api else "/chat/completions"),
                    headers={"Authorization": f"Bearer {self.settings.llm_api_key}"},
                    json=body,
                    timeout=timeout,
                ) as response:
                    if not response.is_success:
                        raise AppError(502, "llm_upstream_error", "大模型服务返回错误。")
                    content = bytearray()
                    async for chunk in response.aiter_bytes():
                        content.extend(chunk)
                        if len(content) > MAX_RESPONSE_BYTES:
                            raise AppError(
                                502, "llm_response_too_large", "大模型响应超过大小限制。"
                            )
        except (TimeoutError, httpx.TimeoutException):
            raise AppError(504, "llm_timeout", "大模型服务响应超时。") from None
        except (httpx.HTTPError, httpx.InvalidURL):
            raise AppError(502, "llm_connection_error", "无法连接大模型服务。") from None

        try:
            payload = json.loads(content)
            if responses_api:
                text = "".join(
                    part["text"]
                    for item in payload["output"]
                    if item.get("type") == "message" and item.get("role") == "assistant"
                    for part in item["content"]
                    if part.get("type") == "output_text"
                )
                complete = payload["status"] == "completed"
            else:
                choice = payload["choices"][0]
                text = choice["message"]["content"]
                complete = choice.get("finish_reason") == "stop"
            if not isinstance(text, str) or not text.strip():
                raise ValueError("missing assistant content")
            usage = payload.get("usage", {})
            if responses_api and isinstance(usage, dict):
                usage = {
                    "prompt_tokens": usage.get("input_tokens"),
                    "completion_tokens": usage.get("output_tokens"),
                    "total_tokens": usage.get("total_tokens"),
                }
            usage = {
                key: usage[key]
                for key in ("prompt_tokens", "completion_tokens", "total_tokens")
                if isinstance(usage, dict) and type(usage.get(key)) is int and usage[key] >= 0
            }
            for key, count in usage.items():
                self.usage_totals[key] = self.usage_totals.get(key, 0) + count
            return Completion(text, complete, usage)
        except (ValueError, TypeError, KeyError, IndexError, AttributeError, RecursionError):
            raise AppError(502, "llm_invalid_response", "大模型响应格式无效。") from None

    async def _model(
        self, messages: list[dict[str, str]], *, timeout: float, total_timeout: float
    ) -> FSMValidationResult:
        self._require_configuration()
        try:
            async with asyncio.timeout(total_timeout):
                async with self._slot(self._model_slots):
                    for attempt in range(2):
                        completion = await self._completion(
                            messages,
                            timeout=timeout,
                            temperature=0.1 if attempt == 0 else 0.0,
                            max_tokens=2500,
                            json_output=True,
                        )
                        errors: list[dict] = []
                        if not completion.complete:
                            errors = [{"code": "incomplete_output", "message": "输出未完整结束。"}]
                        else:
                            try:
                                result = validate_fsm(json.loads(completion.text))
                                errors = [issue.model_dump() for issue in result.errors]
                                if not errors:
                                    return result
                            except (ValueError, TypeError, RecursionError):
                                errors = [
                                    {"code": "invalid_json", "message": "输出必须是纯 JSON。"}
                                ]
                        if attempt == 1:
                            raise AppError(
                                502,
                                "invalid_model",
                                "模型经一次修复后仍未通过校验。",
                                details=errors,
                            )
                        messages = [
                            *messages,
                            {"role": "assistant", "content": completion.text},
                            {
                                "role": "user",
                                "content": render_prompt(
                                    "repair_user.txt",
                                    validation_errors=json.dumps(errors, ensure_ascii=False),
                                ),
                            },
                        ]
        except TimeoutError:
            raise AppError(504, "llm_timeout", "大模型请求超过总时限。") from None
        raise AssertionError("model attempts must return or raise")

    async def generate(self, user_input: str, input_type: str) -> FSMValidationResult:
        return await self._model(
            [
                {
                    "role": "system",
                    "content": load_prompt("model_system.md") + "\n\n" + MODEL_RULES,
                },
                {
                    "role": "user",
                    "content": render_prompt(
                        "model_user.txt", input_type=input_type, user_input=user_input
                    ),
                },
            ],
            timeout=self.settings.agent1_timeout,
            total_timeout=self.settings.agent1_total_timeout,
        )

    async def revise(self, document: dict, clarifications: str) -> FSMValidationResult:
        return await self._model(
            [
                {
                    "role": "system",
                    "content": load_prompt("revision_system.md") + "\n\n" + MODEL_RULES,
                },
                {
                    "role": "user",
                    "content": render_prompt(
                        "revision_user.txt",
                        current_fsm_json=json.dumps(document, ensure_ascii=False),
                        user_clarifications=clarifications,
                    ),
                },
            ],
            timeout=self.settings.agent2_timeout,
            total_timeout=self.settings.agent2_total_timeout,
        )

    async def review(self, document: dict, trace: dict) -> dict:
        """Called only with a repository snapshot, never with client-supplied logs."""
        self._require_configuration()
        snapshot = {
            key: trace[key]
            for key in ("trace_id", "model_version_id", "version", "current_state", "trace_logs")
        }
        try:
            async with asyncio.timeout(self.settings.agent3_total_timeout):
                async with self._slot(self._review_slots):
                    completion = await self._completion(
                        [
                            {
                                "role": "system",
                                "content": load_prompt("review_system.md") + "\n\n" + REVIEW_RULES,
                            },
                            {
                                "role": "user",
                                "content": render_prompt(
                                    "review_user.txt",
                                    scene_name=document["scene_name"],
                                    fsm_rules_json=json.dumps(document, ensure_ascii=False),
                                    trace_logs_json=json.dumps(snapshot, ensure_ascii=False),
                                ),
                            },
                        ],
                        timeout=self.settings.agent3_timeout,
                        temperature=0.4,
                        max_tokens=800,
                        json_output=False,
                    )
                    if not completion.complete:
                        raise AppError(502, "incomplete_review", "复盘输出未完整结束，请重试。")
                    return {"text": completion.text, "usage": completion.usage}
        except TimeoutError:
            raise AppError(504, "llm_timeout", "复盘请求超过总时限。") from None
