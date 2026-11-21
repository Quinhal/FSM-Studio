import asyncio
import json

import httpx
import pytest
from pydantic import ValidationError

from backend.app.core.config import Settings
from backend.app.core.errors import AppError
from backend.app.db.seed import demo_models
from backend.app.services.agents import AgentService


def response(text, status="completed"):
    return httpx.Response(
        200,
        json={
            "status": status,
            "output": [
                {"type": "reasoning"},
                {
                    "type": "message",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": text}],
                },
            ],
            "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
        },
    )


def test_responses_generate_revise_review_parameters_and_usage():
    document = demo_models()["traffic_light"].model_dump()
    calls = []

    def handler(request):
        assert request.url.path == "/v1/responses"
        assert request.headers["authorization"] == "Bearer fixture-key"
        body = json.loads(request.content)
        calls.append(body)
        assert body["stream"] is False and body["store"] is False
        assert "messages" not in body and "max_tokens" not in body
        return response(json.dumps(document) if "text" in body else "真实轨迹复盘")

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = AgentService(
                Settings(llm_api_style="responses", llm_api_key="fixture-key", llm_model="fixture"),
                client,
            )
            assert (await service.generate("交通灯", "natural_language")).can_confirm
            assert (await service.revise(document, "保持现有规则")).can_confirm
            review = await service.review(
                document,
                {
                    "trace_id": "t",
                    "model_version_id": "v",
                    "version": 0,
                    "current_state": "red",
                    "trace_logs": [],
                },
            )
            assert review == {
                "text": "真实轨迹复盘",
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            }
            assert service.usage_totals["total_tokens"] == 45

    asyncio.run(run())
    assert [item["max_output_tokens"] for item in calls] == [2500, 2500, 800]
    assert [item["temperature"] for item in calls] == [0.1, 0.1, 0.4]
    assert calls[0]["text"] == {"format": {"type": "json_object"}}
    assert "text" not in calls[2]


def test_responses_incomplete_output_gets_one_repair():
    document = demo_models()["traffic_light"].model_dump()
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        return response(json.dumps(document), "incomplete" if len(calls) == 1 else "completed")

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = AgentService(
                Settings(llm_api_style="responses", llm_api_key="fixture-key", llm_model="fixture"),
                client,
            )
            assert (await service.generate("交通灯", "natural_language")).can_confirm

    asyncio.run(run())
    assert len(calls) == 2 and calls[1]["temperature"] == 0
    assert "incomplete_output" in calls[1]["input"][-1]["content"]


@pytest.mark.parametrize(
    "output", [None, [1], [{"type": "message", "role": "assistant", "content": [None]}], []]
)
def test_responses_invalid_payload_is_a_provider_error(output):
    async def run():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(200, json={"status": "completed", "output": output})
            )
        ) as client:
            service = AgentService(
                Settings(llm_api_style="responses", llm_api_key="fixture-key", llm_model="fixture"),
                client,
            )
            with pytest.raises(AppError) as caught:
                await service.generate("交通灯", "natural_language")
            assert caught.value.code == "llm_invalid_response"

    asyncio.run(run())


def test_unknown_protocol_is_rejected():
    with pytest.raises(ValidationError):
        Settings(llm_api_style="unknown")
