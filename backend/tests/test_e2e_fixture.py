"""Sanity checks for the test-only provider and isolated browser harness."""

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from backend.app.core.config import PROJECT_ROOT
from backend.app.domain.fsm import validate_fsm
from backend.app.prompts import render_prompt
from backend.tests.e2e_provider import (
    FIXTURE_KEY,
    create_provider,
    login_document,
    model_from_messages,
    review_from_messages,
)
from backend.tests.e2e_server import fixture_settings, load_fixture_config


def test_fixture_rejects_missing_or_unsafe_run_directory():
    for environment in ({}, {"FSM_E2E_RUN_DIR": str(PROJECT_ROOT / "data")}):
        with pytest.raises(ValueError, match="FSM_E2E_RUN_DIR"):
            load_fixture_config(environment)
    with pytest.raises(ValueError, match="FSM_E2E_RUN_DIR"):
        load_fixture_config({"FSM_E2E_RUN_DIR": str(PROJECT_ROOT / ".tmp" / "e2e")})
    with pytest.raises(ValueError, match="FSM_E2E_RUN_DIR"):
        load_fixture_config(
            {"FSM_E2E_RUN_DIR": str(PROJECT_ROOT / ".tmp" / "e2e" / ".." / "outside")}
        )


def test_fixture_settings_ignore_real_configuration(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "must-not-be-used")
    monkeypatch.setenv("DATABASE_PATH", str(PROJECT_ROOT / "data" / "fsm.sqlite3"))
    run_dir = PROJECT_ROOT / ".tmp" / "e2e" / "unit-test"
    config = load_fixture_config({"FSM_E2E_RUN_DIR": str(run_dir)})
    settings = fixture_settings(config, secure=False)
    secure = fixture_settings(config, secure=True)
    assert settings.database_path == Path(run_dir) / "fsm.sqlite3"
    assert secure.database_path == Path(run_dir) / "secure.sqlite3"
    assert settings.llm_api_key == secure.llm_api_key == FIXTURE_KEY
    assert settings.cookie_secure is False
    assert secure.cookie_secure is True
    assert settings.allowed_origins == ("http://127.0.0.1:18765",)
    assert secure.allowed_origins == ("https://127.0.0.1:18766",)


def test_provider_self_repair_and_calls_reset():
    async def run():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_provider()),
            base_url="http://fixture",
            headers={"Authorization": f"Bearer {FIXTURE_KEY}"},
        ) as client:
            await client.post("/__e2e/config", json={"scenario": "repair_once"})
            body = {
                "messages": [{"role": "user", "content": "登录锁定"}],
                "temperature": 0.1,
                "response_format": {"type": "json_object"},
            }
            response = await client.post("/v1/chat/completions", json=body)
            invalid = json.loads(response.json()["choices"][0]["message"]["content"])
            assert validate_fsm(invalid).errors
            repair_body = {**body, "temperature": 0}
            response = await client.post("/v1/chat/completions", json=repair_body)
            valid = json.loads(response.json()["choices"][0]["message"]["content"])
            assert validate_fsm(valid).can_confirm
            assert (await client.get("/__e2e/calls")).json() == {"calls": [body, repair_body]}
            await client.post("/__e2e/config", json={"scenario": "valid"})
            assert (await client.get("/__e2e/calls")).json() == {"calls": []}

    asyncio.run(run())


@pytest.mark.parametrize("authorization", [None, "Bearer wrong-fixture-key"])
def test_provider_rejects_missing_or_wrong_credentials_without_recording_calls(authorization):
    async def run():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=create_provider()), base_url="http://fixture"
        ) as client:
            headers = {} if authorization is None else {"Authorization": authorization}
            response = await client.post(
                "/v1/chat/completions",
                headers=headers,
                json={
                    "messages": [{"role": "user", "content": "登录锁定"}],
                    "temperature": 0.1,
                    "response_format": {"type": "json_object"},
                },
            )
            assert response.status_code == 401
            assert (await client.get("/__e2e/calls")).json() == {"calls": []}

    asyncio.run(run())


def test_revision_preserves_ids_and_resolves_only_requested_ambiguities():
    document = login_document()

    def revise(clarification: str) -> dict:
        prompt = render_prompt(
            "revision_user.txt",
            current_fsm_json=json.dumps(document, ensure_ascii=False),
            user_clarifications=clarification,
        )
        return model_from_messages([{"role": "user", "content": prompt}], "partial_revision")

    partial = revise("锁定后保持终态")
    assert partial["ambiguities"] == document["ambiguities"][1:]
    assert partial["states"] == document["states"]
    assert partial["transitions"] == document["transitions"]
    assert partial["scene_name"] == document["scene_name"]
    assert revise("全部解决，保留默认假设")["ambiguities"] == []


def test_review_uses_actual_snapshot_and_preserves_rejected_semantics():
    snapshot = {
        "trace_id": "real-trace",
        "model_version_id": "version-id",
        "version": 9,
        "current_state": "locked",
        "trace_logs": [
            {
                "node_id": "actual-node",
                "step": 1,
                "source": "locked",
                "event": "unique_actual_event",
                "target": "locked",
                "status": "REJECTED",
            }
        ],
    }
    prompt = render_prompt(
        "review_user.txt",
        scene_name="登录",
        fsm_rules_json=json.dumps(login_document(), ensure_ascii=False),
        trace_logs_json=json.dumps(snapshot, ensure_ascii=False),
    )
    review = review_from_messages([{"role": "user", "content": prompt}])
    assert "当前状态：locked" in review
    assert "有效轨迹共1步" in review
    assert "unique_actual_event REJECTED" in review
    assert "无匹配转移，状态保持locked" in review
    assert "pwd_wrong" not in review


def test_warning_fixture_has_a_non_blocking_unreachable_loop():
    result = validate_fsm(model_from_messages([], "warning"))
    assert result.can_confirm
    assert [warning.code for warning in result.warnings] == ["unreachable_state"]


def test_delayed_review_waits_for_release_and_config_releases_previous_gate():
    async def run():
        app = create_provider()
        snapshot = {"current_state": "idle", "trace_logs": []}
        prompt = render_prompt(
            "review_user.txt",
            scene_name="登录",
            fsm_rules_json=json.dumps(login_document(), ensure_ascii=False),
            trace_logs_json=json.dumps(snapshot),
        )
        body = {"messages": [{"role": "user", "content": prompt}], "temperature": 0.4}
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://fixture",
            headers={"Authorization": f"Bearer {FIXTURE_KEY}"},
        ) as client:
            for finish in ("release", "configure"):
                await client.post("/__e2e/config", json={"scenario": "review_delayed"})
                pending = asyncio.create_task(client.post("/v1/chat/completions", json=body))
                try:
                    # Yield until the actual request is captured; no wall-clock
                    # sleep guesses when the provider has reached its gate.
                    async with asyncio.timeout(1):
                        while not app.state.provider.calls:
                            await asyncio.sleep(0)
                    assert not pending.done()
                    if finish == "release":
                        response = await client.post("/__e2e/release-review", json={})
                        assert response.json() == {"released": True}
                    else:
                        await client.post("/__e2e/config", json={"scenario": "valid"})
                        assert not app.state.provider.review_gate.is_set()
                    response = await asyncio.wait_for(pending, timeout=1)
                    assert "有效轨迹共0步" in response.json()["choices"][0]["message"]["content"]
                finally:
                    if not pending.done():
                        pending.cancel()
                        await asyncio.gather(pending, return_exceptions=True)

    asyncio.run(run())
