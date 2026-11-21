"""Provider-independent acceptance for bounded, cancellable Agent operations."""

import asyncio
import json
from copy import deepcopy
from types import SimpleNamespace

import httpx
import pytest

from backend.app.core.errors import AppError
from backend.app.prompts import render_prompt
from backend.app.services.agents import MAX_RESPONSE_BYTES, AgentService


def settings(**overrides):
    values = {
        "llm_base_url": "https://provider.test/v1/",
        "llm_api_key": "test-private-key",
        "llm_model": "test-model",
        "llm_concurrency": 5,
        "review_concurrency": 2,
        "llm_queue_timeout": 0.03,
        "agent1_timeout": 1.0,
        "agent2_timeout": 1.0,
        "agent3_timeout": 1.0,
        "agent1_total_timeout": 2.0,
        "agent2_total_timeout": 2.0,
        "agent3_total_timeout": 2.0,
    }
    return SimpleNamespace(**(values | overrides))


@pytest.fixture
def document():
    return {
        "is_valid_input": True,
        "rejection_reason": None,
        "scene_name": "等待",
        "summary": "单节点待命",
        "initial_state": "idle",
        "states": [{"id": "idle", "label": "等待", "type": "initial", "description": ""}],
        "events": [],
        "transitions": [],
        "ambiguities": [],
    }


def provider_response(text, finish_reason="stop", usage=None):
    return httpx.Response(
        200,
        json={
            "choices": [{"message": {"content": text}, "finish_reason": finish_reason}],
            "usage": usage or {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        },
    )


def trace():
    return {
        "trace_id": "trace-1",
        "model_version_id": "version-1",
        "version": 3,
        "current_state": "idle",
        "trace_logs": [
            {
                "node_id": "node-3",
                "step": 1,
                "source": "idle",
                "event": "unknown",
                "target": "idle",
                "status": "REJECTED",
            }
        ],
    }


def test_generate_parameters_prompts_and_usage(document):
    calls = []

    async def handler(request):
        calls.append(request)
        return provider_response(json.dumps(document))

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = AgentService(settings(), client)
            result = await service.generate("if state == 'idle': pass", "code")
            assert result.can_confirm
            assert service.usage_totals == {
                "prompt_tokens": 10,
                "completion_tokens": 5,
                "total_tokens": 15,
            }
            await service.aclose()
            assert not client.is_closed  # Caller owns an injected transport/client.

    asyncio.run(run())
    assert len(calls) == 1
    request = calls[0]
    assert str(request.url) == "https://provider.test/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer test-private-key"
    body = json.loads(request.content)
    assert body["model"] == "test-model"
    assert body["temperature"] == 0.1
    assert body["max_tokens"] == 2500
    assert body["response_format"] == {"type": "json_object"}
    assert body["stream"] is False
    assert "Few-Shot Examples" in body["messages"][0]["content"]
    assert "有入边但从初始状态不可达的环仅是 Warning" in body["messages"][0]["content"]
    assert "if state == 'idle': pass" in body["messages"][1]["content"]


@pytest.mark.parametrize("first_kind", ["json", "schema", "graph", "truncated"])
def test_exactly_one_self_healing_retry_with_original_output_and_diagnostics(document, first_kind):
    invalid = deepcopy(document)
    if first_kind == "schema":
        invalid["states"][0]["label"] = ""
    if first_kind == "graph":
        invalid["initial_state"] = "missing"
    original = "not json" if first_kind == "json" else json.dumps(invalid)
    calls = []

    async def handler(request):
        calls.append(json.loads(request.content))
        if len(calls) == 1:
            return provider_response(original, "length" if first_kind == "truncated" else "stop")
        return provider_response(json.dumps(document))

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = AgentService(settings(), client)
            assert (await service.generate("测试", "natural_language")).can_confirm
            assert service.usage_totals["total_tokens"] == 30

    asyncio.run(run())
    assert len(calls) == 2
    assert calls[1]["temperature"] == 0.0
    assert calls[1]["messages"][-2] == {"role": "assistant", "content": original}
    repair = calls[1]["messages"][-1]["content"]
    assert "具体报错列表" in repair
    assert "code" in repair


def test_second_invalid_result_is_error_not_a_model_and_releases_slot(document):
    calls = 0

    async def handler(request):
        nonlocal calls
        calls += 1
        return provider_response("{}" if calls <= 2 else json.dumps(document))

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = AgentService(settings(llm_concurrency=1), client)
            with pytest.raises(AppError) as raised:
                await service.generate("测试", "text")
            assert raised.value.code == "invalid_model"
            assert raised.value.details
            assert (await service.generate("重新尝试", "text")).can_confirm

    asyncio.run(run())
    assert calls == 3


@pytest.mark.parametrize("kind", ["warning", "rejection"])
def test_warning_or_valid_rejection_does_not_trigger_repair(document, kind):
    if kind == "warning":
        document["states"].append(
            {"id": "island", "label": "环", "type": "normal", "description": ""}
        )
        document["events"] = [{"id": "tick", "label": "循环"}]
        document["transitions"] = [
            {"source": "island", "event": "tick", "target": "island", "condition_note": ""}
        ]
    else:
        document.update(
            is_valid_input=False,
            rejection_reason="输入与状态无关。",
            initial_state=None,
            states=[],
        )
    calls = 0

    async def handler(request):
        nonlocal calls
        calls += 1
        return provider_response(json.dumps(document))

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            result = await AgentService(settings(), client).generate("测试", "text")
            assert not result.errors
            assert result.can_confirm is (kind == "warning")
            assert bool(result.warnings) is (kind == "warning")

    asyncio.run(run())
    assert calls == 1


def test_revision_supplies_current_document_and_clarifications(document):
    requests = []

    async def handler(request):
        requests.append(json.loads(request.content))
        return provider_response(json.dumps(document))

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            assert (await AgentService(settings(), client).revise(document, "保留初态")).can_confirm

    asyncio.run(run())
    assert "最小变更原则" in requests[0]["messages"][0]["content"]
    assert "保留初态" in requests[0]["messages"][1]["content"]
    assert '"initial_state": "idle"' in requests[0]["messages"][1]["content"]


@pytest.mark.parametrize("failure", ["http", "network", "timeout", "envelope", "oversize"])
def test_transport_failures_are_sanitized_not_retried_and_release_slot(document, failure):
    calls = 0

    async def handler(request):
        nonlocal calls
        calls += 1
        if calls > 1:
            return provider_response(json.dumps(document))
        if failure == "http":
            return httpx.Response(401, text="private-token-and-provider-details")
        if failure == "network":
            raise httpx.ConnectError("test-private-key in upstream URL")
        if failure == "timeout":
            raise httpx.ReadTimeout("private URL timed out")
        if failure == "envelope":
            return httpx.Response(200, json={"choices": []})
        return httpx.Response(200, content=b"x" * (MAX_RESPONSE_BYTES + 1))

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = AgentService(settings(llm_concurrency=1), client)
            with pytest.raises(AppError) as raised:
                await service.generate("测试", "text")
            assert "private" not in str(raised.value)
            assert raised.value.code in {
                "llm_upstream_error",
                "llm_connection_error",
                "llm_timeout",
                "llm_invalid_response",
                "llm_response_too_large",
            }
            assert calls == 1
            assert (await service.generate("恢复", "text")).can_confirm

    asyncio.run(run())


def test_missing_configuration_does_not_call_provider():
    async def handler(request):
        pytest.fail("Unconfigured LLM must not be called")

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = AgentService(settings(llm_api_key=""), client)
            with pytest.raises(AppError) as raised:
                await service.generate("测试", "text")
            assert raised.value.code == "llm_not_configured"

    asyncio.run(run())


def test_generation_and_revision_share_pool_but_review_has_its_own(document):
    async def run():
        entered = asyncio.Event()
        release = asyncio.Event()

        async def handler(request):
            body = json.loads(request.content)
            if body["temperature"] == 0.4:
                return provider_response("当前有效轨迹保持等待状态。")
            entered.set()
            await release.wait()
            return provider_response(json.dumps(document))

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = AgentService(settings(llm_concurrency=1), client)
            first = asyncio.create_task(service.generate("测试", "text"))
            await entered.wait()
            try:
                with pytest.raises(AppError) as raised:
                    await service.revise(document, "确认")
                assert raised.value.code == "llm_busy"
                assert (await service.review(document, trace()))["text"]
            finally:
                release.set()
                assert (await first).can_confirm

    asyncio.run(run())


@pytest.mark.parametrize("during_repair", [False, True])
def test_cancellation_releases_shared_slot_even_during_repair(document, during_repair):
    async def run():
        blocked = asyncio.Event()
        calls = 0

        async def handler(request):
            nonlocal calls
            calls += 1
            if during_repair and calls == 1:
                return provider_response("{}")
            if calls == (2 if during_repair else 1):
                blocked.set()
                await asyncio.Event().wait()
            return provider_response(json.dumps(document))

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = AgentService(settings(llm_concurrency=1), client)
            first = asyncio.create_task(service.generate("测试", "text"))
            await blocked.wait()
            first.cancel()
            with pytest.raises(asyncio.CancelledError):
                await first
            assert (await service.revise(document, "恢复")).can_confirm

    asyncio.run(run())


def test_repair_retains_slot_and_total_deadline_includes_repair(document):
    async def run():
        repairing = asyncio.Event()
        calls = 0

        async def handler(request):
            nonlocal calls
            calls += 1
            if calls == 1:
                return provider_response("{}")
            if calls == 2:
                repairing.set()
                await asyncio.Event().wait()
            return provider_response(json.dumps(document))

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = AgentService(
                settings(llm_concurrency=1, llm_queue_timeout=0.01, agent1_total_timeout=0.08),
                client,
            )
            first = asyncio.create_task(service.generate("测试", "text"))
            await repairing.wait()
            with pytest.raises(AppError) as busy:
                await service.revise(document, "并发修订")
            assert busy.value.code == "llm_busy"
            with pytest.raises(AppError) as expired:
                await first
            assert expired.value.code == "llm_timeout"
            assert calls == 2
            assert (await service.revise(document, "恢复")).can_confirm

    asyncio.run(run())


def test_total_deadline_can_expire_during_queue_without_leaking_a_slot(document):
    async def run():
        entered = asyncio.Event()
        release = asyncio.Event()

        async def handler(request):
            entered.set()
            await release.wait()
            return provider_response(json.dumps(document))

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = AgentService(
                settings(llm_concurrency=1, llm_queue_timeout=1, agent2_total_timeout=0.02), client
            )
            first = asyncio.create_task(service.generate("占用", "text"))
            await entered.wait()
            try:
                with pytest.raises(AppError) as raised:
                    await service.revise(document, "排队")
                assert raised.value.code == "llm_timeout"
            finally:
                release.set()
                await first
            assert (await service.revise(document, "恢复")).can_confirm

    asyncio.run(run())


@pytest.mark.parametrize("operation", ["generate", "revise", "review"])
def test_per_call_timeout_cancels_provider_and_releases_its_slot(document, operation):
    async def run():
        calls = 0

        async def handler(request):
            nonlocal calls
            calls += 1
            if calls == 1:
                await asyncio.Event().wait()
            if operation == "review":
                return provider_response("仍处于等待状态。")
            return provider_response(json.dumps(document))

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = AgentService(
                settings(agent1_timeout=0.02, agent2_timeout=0.02, agent3_timeout=0.02), client
            )

            async def call():
                if operation == "generate":
                    return await service.generate("测试", "text")
                if operation == "revise":
                    return await service.revise(document, "测试")
                return await service.review(document, trace())

            with pytest.raises(AppError) as raised:
                await call()
            assert raised.value.code == "llm_timeout"
            assert calls == 1
            assert await call()

    asyncio.run(run())


def test_review_queue_is_bounded_and_cancellation_releases_slot(document):
    async def run():
        entered = asyncio.Event()
        calls = 0

        async def handler(request):
            nonlocal calls
            calls += 1
            if calls == 1:
                entered.set()
                await asyncio.Event().wait()
            return provider_response("尚无合法转换。")

        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            service = AgentService(settings(review_concurrency=1), client)
            first = asyncio.create_task(service.review(document, trace()))
            await entered.wait()
            try:
                with pytest.raises(AppError) as raised:
                    await service.review(document, trace())
                assert raised.value.code == "llm_busy"
                assert calls == 1
            finally:
                first.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await first
            assert (await service.review(document, trace()))["text"]

    asyncio.run(run())


def test_review_is_nonstreaming_with_current_path_and_no_extra_audit_data(document):
    requests = []
    long_text = "复盘内容" * 100

    async def handler(request):
        requests.append(json.loads(request.content))
        return provider_response(long_text, usage={"prompt_tokens": 1, "total_tokens": 3})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            current = trace() | {"audit_nodes": [{"event": "removed_branch_secret"}]}
            result = await AgentService(settings(), client).review(document, current)
            assert result == {"text": long_text, "usage": {"prompt_tokens": 1, "total_tokens": 3}}

    asyncio.run(run())
    body = requests[0]
    assert body["stream"] is False
    assert body["temperature"] == 0.4
    assert body["max_tokens"] == 800
    assert "response_format" not in body
    prompt = body["messages"][1]["content"]
    assert '"version": 3' in prompt
    assert '"status": "REJECTED"' in prompt
    assert "removed_branch_secret" not in prompt
    assert "省略" in body["messages"][0]["content"]


def test_review_truncation_is_not_returned_as_complete_output(document):
    async def run():
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request: provider_response("半句", "length"))
        ) as client:
            with pytest.raises(AppError) as raised:
                await AgentService(settings(), client).review(document, trace())
            assert raised.value.code == "incomplete_review"

    asyncio.run(run())


def test_prompt_replacement_does_not_interpret_placeholders_in_user_data():
    rendered = render_prompt("model_user.txt", input_type="text", user_input="{{input_type}}")
    assert "【输入类型】：text" in rendered
    assert "{{input_type}}" in rendered


def test_owned_client_is_closed():
    async def run():
        service = AgentService(settings())
        await service.aclose()
        assert service._client.is_closed

    asyncio.run(run())


def test_invalid_provider_url_is_a_safe_connection_error():
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: None)) as client:
            service = AgentService(settings(llm_base_url="https://provider.test:bad/v1"), client)
            with pytest.raises(AppError) as raised:
                await service.generate("规则", "natural_language")
            assert raised.value.code == "llm_connection_error"
            assert "provider.test" not in raised.value.message
            assert "test-private-key" not in raised.value.message

    asyncio.run(run())
