"""Loopback-only OpenAI-compatible provider used by browser acceptance tests.

This is deliberately outside production modules. AgentService still sends real
HTTP requests and validates every generated document before it reaches the UI.
"""

import asyncio
import json
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Literal

from fastapi import FastAPI, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from backend.app.db.seed import demo_models

Scenario = Literal[
    "valid",
    "repair_once",
    "invalid_twice",
    "timeout",
    "review_delayed",
    "reject_input",
    "warning",
    "partial_revision",
]
REVISION_MARKER = "【当前状态机 JSON】："
CLARIFICATION_MARKER = "【用户的歧义确认与补充意见】："
TRACE_MARKER = "【确定性引擎记录的真实推演轨迹】："
FIXTURE_KEY = "dummy-e2e-provider-key-not-secret"


class ScenarioRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Scenario


@dataclass
class ProviderState:
    scenario: Scenario = "valid"
    calls: list[dict[str, Any]] = field(default_factory=list)
    review_gate: asyncio.Event = field(default_factory=asyncio.Event)


def login_document() -> dict[str, Any]:
    """Fresh canonical fixture; browser tests must not supply precomputed traces."""
    document = demo_models()["login_lock"].model_dump()
    document["scene_name"] = "端到端登录锁定"
    document["ambiguities"].append(
        {
            "id": "amb_2",
            "quote": "密码正确后登录成功",
            "question": "登录成功后是否继续处理密码事件？",
            "options": ["保持登录终态", "增加退出登录事件"],
            "default_assumption": "登录成功为本次流程终态。",
        }
    )
    return document


def json_after_marker(text: str, marker: str) -> dict[str, Any]:
    """Decode one embedded JSON object, ignoring only the trailing prompt text."""
    _, separator, remainder = text.partition(marker)
    if not separator:
        raise ValueError(f"Missing fixture prompt marker: {marker}")
    payload, _ = json.JSONDecoder().raw_decode(remainder.lstrip())
    if not isinstance(payload, dict):
        raise ValueError("Expected a JSON object after the fixture prompt marker")
    return payload


def review_from_messages(messages: list[dict[str, str]]) -> str:
    """Derive the review from the repository snapshot sent by the actual Agent3."""
    prompt = next(
        message["content"]
        for message in messages
        if message["role"] == "user" and TRACE_MARKER in message["content"]
    )
    snapshot = json_after_marker(prompt, TRACE_MARKER)
    logs = snapshot["trace_logs"]
    sentences = [f"当前状态：{snapshot['current_state']}。有效轨迹共{len(logs)}步。"]
    for log in logs:
        prefix = f"第{log['step']}步：事件{log['event']} {log['status']}，"
        if log["status"] == "REJECTED":
            if log["source"] != log["target"]:
                raise ValueError("A rejected backend trace must preserve its state")
            sentences.append(prefix + f"无匹配转移，状态保持{log['source']}。")
        elif log["status"] == "ACCEPTED":
            sentences.append(prefix + f"{log['source']}→{log['target']}。")
        else:
            raise ValueError("Unexpected backend trace status")
    return "".join(sentences)


def model_from_messages(messages: list[dict[str, str]], scenario: Scenario) -> dict[str, Any]:
    revision = next(
        (
            message["content"]
            for message in messages
            if message["role"] == "user" and REVISION_MARKER in message["content"]
        ),
        None,
    )
    if revision is not None:
        document = json_after_marker(revision, REVISION_MARKER)
        clarification = revision.partition(CLARIFICATION_MARKER)[2]
        document["ambiguities"] = [] if "全部解决" in clarification else document["ambiguities"][1:]
        return document
    if scenario == "reject_input":
        return {
            "is_valid_input": False,
            "rejection_reason": "输入未包含可辨认的状态与事件规则。",
            "scene_name": "",
            "summary": "",
            "initial_state": None,
            "states": [],
            "events": [],
            "transitions": [],
            "ambiguities": [],
        }
    document = login_document()
    if scenario == "warning":
        document["states"].append(
            {"id": "island", "label": "孤立循环", "type": "normal", "description": "等待人工核对"}
        )
        document["transitions"].append(
            {"source": "island", "event": "pwd_wrong", "target": "island", "condition_note": ""}
        )
    return document


def completion_payload(text: str) -> dict[str, Any]:
    return {
        "choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 40, "completion_tokens": 20, "total_tokens": 60},
    }


def create_provider() -> FastAPI:
    app = FastAPI(title="Local browser acceptance provider", docs_url=None, redoc_url=None)
    state = ProviderState()
    app.state.provider = state

    @app.get("/health")
    async def health() -> dict:
        return {"status": "ok", "service": "e2e-provider"}

    @app.post("/__e2e/config")
    async def configure(body: ScenarioRequest) -> dict:
        # Release any previous request before rotating its gate. A cancelled or
        # failed browser test must not leave a waiter blocking the next scenario.
        state.review_gate.set()
        state.review_gate = asyncio.Event()
        state.scenario = body.scenario
        state.calls.clear()
        return {"scenario": state.scenario}

    @app.get("/__e2e/calls")
    async def calls() -> dict:
        return {"calls": deepcopy(state.calls)}

    @app.post("/__e2e/release-review")
    async def release_review() -> dict:
        state.review_gate.set()
        return {"released": True}

    @app.post("/v1/chat/completions")
    async def complete(body: dict[str, Any], request: Request) -> dict:
        if request.headers.get("authorization") != f"Bearer {FIXTURE_KEY}":
            raise HTTPException(status_code=401, detail="Invalid local fixture credentials")
        state.calls.append(deepcopy(body))
        scenario = state.scenario
        review_gate = state.review_gate
        if scenario == "timeout":
            await asyncio.sleep(2)
        if "response_format" not in body:
            if scenario == "review_delayed":
                await review_gate.wait()
            return completion_payload(review_from_messages(body["messages"]))
        repair = body["temperature"] == 0
        if scenario == "invalid_twice" or (scenario == "repair_once" and not repair):
            document = login_document()
            document["transitions"][0]["target"] = "missing_state"
        else:
            document = model_from_messages(body["messages"], scenario)
        return completion_payload(json.dumps(document, ensure_ascii=False))

    return app
