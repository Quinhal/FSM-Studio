"""HTTP acceptance of authenticated model/version and authoritative trace workflows."""

import asyncio
import json
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from threading import Event
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.app.core.config import Settings
from backend.app.core.errors import AppError
from backend.app.core.middleware import RequestGuard
from backend.app.core.security import COOKIE_NAME, token_hash
from backend.app.db.seed import demo_models
from backend.app.domain.fsm import validate_fsm
from backend.app.main import create_app


class StubAgents:
    """Only upstream generation is stubbed; every route and database operation is real."""

    def __init__(self):
        self.calls = []
        self.generated = demo_models()["traffic_light"].model_dump()
        self.resolve_ambiguities = True
        self.failure = None
        self.review_entered = None
        self.review_release = None

    async def generate(self, user_input, input_type):
        self.calls.append(("generate", user_input, input_type))
        if self.failure:
            raise self.failure
        return validate_fsm(self.generated)

    async def revise(self, document, clarifications):
        self.calls.append(("revise", deepcopy(document), clarifications))
        if self.failure:
            raise self.failure
        revised = deepcopy(document)
        revised["scene_name"] = "修订后的交通灯"
        if self.resolve_ambiguities:
            revised["ambiguities"] = []
        return validate_fsm(revised)

    async def review(self, document, trace):
        self.calls.append(("review", deepcopy(document), deepcopy(trace)))
        if self.review_entered is not None:
            self.review_entered.set()
            assert await asyncio.to_thread(self.review_release.wait, 5)
        return {"text": "按真实轨迹完成复盘。", "usage": {"total_tokens": 12}}


@pytest.fixture
def settings(tmp_path):
    return Settings(
        database_path=tmp_path / "api.sqlite3",
        shared_password="test-password",
        session_secret="s" * 32,
        cookie_secure=False,
    )


@pytest.fixture
def api(settings):
    agents = StubAgents()
    app = create_app(settings, agents=agents)
    with TestClient(app) as client:
        yield SimpleNamespace(client=client, agents=agents, app=app, settings=settings)


def login(client):
    response = client.post("/api/auth/login", json={"password": "test-password"})
    assert response.status_code == 200, response.text
    return response


def model_for(client, seed_key="traffic_light"):
    listing = client.get("/api/fsm/models")
    assert listing.status_code == 200, listing.text
    item = next(item for item in listing.json()["items"] if item["seed_key"] == seed_key)
    response = client.get(f"/api/fsm/models/{item['id']}")
    assert response.status_code == 200, response.text
    return response.json()


def start_trace(client):
    model = model_for(client)
    version_id = model["latest_version_id"]
    assert (
        client.post(
            f"/api/fsm/models/{model['id']}/confirm",
            json={"model_version_id": version_id, "accept_defaults": True},
        ).status_code
        == 200
    )
    response = client.post("/api/simulations", json={"model_version_id": version_id})
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("GET", "/api/auth/me", None),
        ("GET", "/api/fsm/models", None),
        ("GET", "/api/fsm/models/missing", None),
        ("DELETE", "/api/fsm/models/missing", {"model_version_id": "missing"}),
        ("POST", "/api/fsm/models", {"user_input": "红绿黄循环"}),
        (
            "POST",
            "/api/fsm/models/missing/clarifications",
            {"model_version_id": "missing", "clarifications": "默认红灯"},
        ),
        ("POST", "/api/fsm/models/missing/confirm", {"model_version_id": "missing"}),
        ("POST", "/api/simulations", {"model_version_id": "missing"}),
        (
            "POST",
            "/api/simulations/missing/steps",
            {"event_id": "timer_tick", "expected_version": 0},
        ),
        ("POST", "/api/simulations/missing/undo", {"expected_version": 0}),
        ("GET", "/api/traces/missing", None),
        ("POST", "/api/traces/missing/review", {"expected_version": 0}),
    ],
)
def test_all_business_routes_require_session_before_upstream_work(api, method, path, body):
    response = api.client.request(method, path, **({"json": body} if body is not None else {}))
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthenticated"
    assert api.agents.calls == []


@pytest.mark.parametrize(
    ("secure", "base_url", "expected_me"),
    [
        (False, "http://testserver", 200),
        (True, "https://testserver", 200),
        (True, "http://testserver", 401),
    ],
)
def test_cookie_flags_follow_transport_configuration(settings, secure, base_url, expected_me):
    settings.cookie_secure = secure
    with TestClient(create_app(settings, agents=StubAgents()), base_url=base_url) as client:
        response = login(client)
        cookie = response.headers["set-cookie"]
        assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Path=/api" in cookie
        assert ("; Secure" in cookie) is secure
        assert response.json() == {"authenticated": True}
        assert client.get("/api/auth/me").status_code == expected_me


def test_seven_character_demo_password_supports_authenticated_session(settings):
    values = settings.model_dump() | {"shared_password": "trial77"}
    short_password_settings = Settings.model_validate(values)
    with TestClient(create_app(short_password_settings, agents=StubAgents())) as client:
        response = client.post("/api/auth/login", json={"password": "trial77"})
        assert response.status_code == 200
        assert client.get("/api/auth/me").json() == {"authenticated": True}
        assert client.post("/api/auth/logout", json={}).status_code == 200
        assert client.get("/api/auth/me").status_code == 401


def test_wrong_password_login_rotation_logout_and_revocation(api):
    assert (
        api.client.post("/api/auth/login", json={"password": "wrong-password"}).status_code == 401
    )
    login(api.client)
    old_token = api.client.cookies.get(COOKIE_NAME)
    assert api.client.get("/api/auth/me").json() == {"authenticated": True}
    login(api.client)
    new_token = api.client.cookies.get(COOKIE_NAME)
    assert new_token != old_token
    assert not api.app.state.repository.get_session(token_hash(old_token, api.settings))
    response = api.client.post("/api/auth/logout", json={})
    assert response.status_code == 200 and response.json() == {"authenticated": False}
    assert "Max-Age=0" in response.headers["set-cookie"]
    assert api.client.get("/api/auth/me").status_code == 401
    assert (
        api.client.get("/api/auth/me", headers={"Cookie": f"{COOKIE_NAME}={new_token}"}).status_code
        == 401
    )
    assert api.client.post("/api/auth/logout", json={}).status_code == 200


def test_session_is_hashed_persistent_and_expiring(settings):
    with TestClient(create_app(settings, agents=StubAgents())) as first:
        login(first)
        token = first.cookies.get(COOKIE_NAME)
    with closing(sqlite3.connect(settings.database_path)) as connection:
        rows = connection.execute("SELECT token_hash FROM sessions").fetchall()
        assert rows == [(token_hash(token, settings),)]
        assert token not in rows[0][0]
    with TestClient(create_app(settings, agents=StubAgents())) as restarted:
        headers = {"Cookie": f"{COOKIE_NAME}={token}"}
        assert restarted.get("/api/auth/me", headers=headers).status_code == 200
        with closing(sqlite3.connect(settings.database_path)) as connection, connection:
            connection.execute("UPDATE sessions SET expires_at = ?", (time.time() - 1,))
        assert restarted.get("/api/auth/me", headers=headers).status_code == 401


def test_login_attempts_are_bounded(api, monkeypatch):
    now = 1_000.0
    monkeypatch.setattr("backend.app.core.security.time", SimpleNamespace(monotonic=lambda: now))
    for _ in range(50):
        assert api.client.post("/api/auth/login", json={"password": "wrong"}).status_code == 401
    now += 59
    response = api.client.post("/api/auth/login", json={"password": "test-password"})
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "login_rate_limited"
    now += 1
    login(api.client)


def test_unconfigured_auth_keeps_health_public_but_fails_closed(settings):
    settings.shared_password = ""
    with TestClient(create_app(settings, agents=StubAgents())) as client:
        assert client.get("/api/health").status_code == 200
        assert client.post("/api/auth/login", json={"password": "anything"}).status_code == 503
        assert client.get("/api/fsm/models").status_code == 503


def test_unconfigured_llm_keeps_seed_workflow_available(settings):
    with TestClient(create_app(settings)) as client:
        login(client)
        assert client.get("/api/fsm/models").json()["total"] == 3
        response = client.post("/api/fsm/models", json={"user_input": "红绿黄循环"})
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "llm_not_configured"
        assert client.get("/api/fsm/models").json()["total"] == 3


def test_seed_listing_details_pagination_and_confirm_gate(api):
    login(api.client)
    listing = api.client.get("/api/fsm/models").json()
    assert listing["total"] == 3
    assert {item["seed_key"] for item in listing["items"]} == {
        "login_lock",
        "smart_door",
        "traffic_light",
    }
    assert len(api.client.get("/api/fsm/models?limit=1&offset=1").json()["items"]) == 1
    assert api.client.get("/api/fsm/models?limit=0").status_code == 422
    assert api.client.get("/api/fsm/models/missing").status_code == 404
    model = model_for(api.client)
    version_id = model["latest_version_id"]
    assert model["versions"][0]["status"] == "pending"
    assert (
        api.client.post("/api/simulations", json={"model_version_id": version_id}).status_code
        == 409
    )
    response = api.client.post(
        f"/api/fsm/models/{model['id']}/confirm", json={"model_version_id": version_id}
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "ambiguities_pending"
    assert api.agents.calls == []


def test_generate_revise_confirm_and_old_trace_version_isolation(api):
    login(api.client)
    generated = api.client.post(
        "/api/fsm/models", json={"input_type": "code", "user_input": "if red: green"}
    )
    assert generated.status_code == 201
    model = generated.json()
    version_id = model["latest_version_id"]
    assert model["versions"][0]["status"] == "pending"
    assert api.agents.calls == [("generate", "if red: green", "code")]
    assert (
        api.client.post(
            f"/api/fsm/models/{model['id']}/confirm",
            json={"model_version_id": version_id, "accept_defaults": True},
        ).status_code
        == 200
    )
    trace = api.client.post("/api/simulations", json={"model_version_id": version_id}).json()
    revised = api.client.post(
        f"/api/fsm/models/{model['id']}/clarifications",
        json={"model_version_id": version_id, "clarifications": "确定红灯启动"},
    )
    assert revised.status_code == 200
    changed = revised.json()
    assert len(changed["versions"]) == 2
    new_version = changed["latest_version_id"]
    assert new_version != version_id
    assert changed["versions"][0]["status"] == "pending"
    assert changed["versions"][1]["status"] == "confirmed"
    assert api.client.get(f"/api/traces/{trace['trace_id']}").json() == trace
    assert (
        api.client.post("/api/simulations", json={"model_version_id": new_version}).status_code
        == 409
    )
    assert (
        api.client.post(
            f"/api/fsm/models/{model['id']}/confirm", json={"model_version_id": version_id}
        ).status_code
        == 409
    )
    calls_before = len(api.agents.calls)
    assert (
        api.client.post(
            f"/api/fsm/models/{model['id']}/clarifications",
            json={"model_version_id": version_id, "clarifications": "过期修改"},
        ).status_code
        == 409
    )
    assert len(api.agents.calls) == calls_before
    assert (
        api.client.post(
            f"/api/fsm/models/{model['id']}/confirm", json={"model_version_id": new_version}
        ).status_code
        == 200
    )


def test_restore_appends_unconfirmed_copy_and_preserves_existing_trace(api):
    login(api.client)
    trace = start_trace(api.client)
    model = model_for(api.client)
    v1 = model["versions"][0]
    base = f"/api/fsm/models/{model['id']}"
    revised = api.client.post(
        base + "/clarifications",
        json={"model_version_id": v1["id"], "clarifications": "确定红灯启动"},
    )
    assert revised.status_code == 200
    v2 = revised.json()["versions"][0]
    assert v2["document"] != v1["document"]
    calls = list(api.agents.calls)
    restored = api.client.post(
        base + "/restore", json={"model_version_id": v2["id"], "source_version_id": v1["id"]}
    )
    assert restored.status_code == 200
    updated = restored.json()
    assert updated["version_total"] == 3
    v3 = updated["versions"][0]
    assert v3["id"] == updated["latest_version_id"]
    assert v3["version"] == 3
    assert v3["document"] == v1["document"]
    assert v3["status"] == "pending" and v3["confirmed_at"] is None
    assert updated["versions"][1:] == [v2, v1]
    assert api.agents.calls == calls
    assert api.client.get(f"/api/traces/{trace['trace_id']}").json() == trace
    assert (
        api.client.post("/api/simulations", json={"model_version_id": v3["id"]}).status_code == 409
    )
    assert (
        api.client.post(
            base + "/confirm", json={"model_version_id": v3["id"], "accept_defaults": True}
        ).status_code
        == 200
    )
    assert (
        api.client.post("/api/simulations", json={"model_version_id": v3["id"]}).status_code == 201
    )


def test_restore_rejects_stale_latest_and_versions_outside_the_case(api):
    assert (
        api.client.post(
            "/api/fsm/models/model/restore",
            json={"model_version_id": "current", "source_version_id": "old"},
        ).status_code
        == 401
    )
    login(api.client)
    model = model_for(api.client)
    other = model_for(api.client, "login_lock")
    base = f"/api/fsm/models/{model['id']}"
    current = model["latest_version_id"]
    for latest, target, status, code in [
        ("stale", current, 409, "version_conflict"),
        (current, other["latest_version_id"], 404, "not_found"),
        (current, current, 409, "not_historical"),
    ]:
        response = api.client.post(
            base + "/restore", json={"model_version_id": latest, "source_version_id": target}
        )
        assert response.status_code == status
        assert response.json()["error"]["code"] == code
    assert api.client.get(base).json() == model
    assert api.agents.calls == []


def test_delete_protects_classic_models_and_rejects_cross_origin(api):
    login(api.client)
    model = model_for(api.client)
    path = f"/api/fsm/models/{model['id']}"
    body = {"model_version_id": model["latest_version_id"]}
    foreign = api.client.request(
        "DELETE", path, json=body, headers={"Origin": "https://other.example"}
    )
    assert foreign.status_code == 403
    assert foreign.json()["error"]["code"] == "origin_forbidden"
    protected = api.client.request("DELETE", path, json=body)
    assert protected.status_code == 409
    assert protected.json()["error"]["code"] == "classic_model_protected"
    assert api.client.get(path).json() == model
    assert not api.agents.calls


def test_delete_removes_every_version_trace_and_branch_of_the_chosen_model(api):
    login(api.client)
    kept = start_trace(api.client)
    other = api.client.post("/api/fsm/models", json={"user_input": "另一份红绿黄循环"})
    assert other.status_code == 201
    result = api.client.post("/api/fsm/models", json={"user_input": "红绿黄循环"})
    assert result.status_code == 201
    model = result.json()
    path = f"/api/fsm/models/{model['id']}"
    first = model["latest_version_id"]

    def simulate(version_id):
        assert (
            api.client.post(
                path + "/confirm", json={"model_version_id": version_id, "accept_defaults": True}
            ).status_code
            == 200
        )
        created = api.client.post("/api/simulations", json={"model_version_id": version_id})
        assert created.status_code == 201
        return created.json()["trace_id"]

    old_trace = simulate(first)
    old_path = f"/api/simulations/{old_trace}"
    assert (
        api.client.post(
            old_path + "/steps", json={"event_id": "timer_tick", "expected_version": 0}
        ).status_code
        == 200
    )
    assert api.client.post(old_path + "/undo", json={"expected_version": 1}).status_code == 200
    assert (
        api.client.post(
            old_path + "/steps", json={"event_id": "timer_tick", "expected_version": 2}
        ).status_code
        == 200
    )
    revised = api.client.post(
        path + "/clarifications", json={"model_version_id": first, "clarifications": "红灯启动"}
    )
    assert revised.status_code == 200
    second = revised.json()["latest_version_id"]
    new_trace = simulate(second)

    stale = api.client.request("DELETE", path, json={"model_version_id": first})
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "version_conflict"
    assert api.client.get(path).json()["version_total"] == 2
    assert api.client.get(f"/api/traces/{old_trace}").status_code == 200

    deleted = api.client.request("DELETE", path, json={"model_version_id": second})
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True}
    assert api.client.get(path).status_code == 404
    assert api.client.get("/api/fsm/models").json()["total"] == 4
    assert api.client.get(f"/api/fsm/models/{other.json()['id']}").json() == other.json()
    for trace_id in (old_trace, new_trace):
        assert api.client.get(f"/api/traces/{trace_id}").status_code == 404
    for version_id in (first, second):
        assert (
            api.client.post("/api/simulations", json={"model_version_id": version_id}).status_code
            == 404
        )
    assert api.client.get(f"/api/traces/{kept['trace_id']}").json() == kept
    with closing(sqlite3.connect(api.settings.database_path)) as connection:
        assert connection.execute(
            "SELECT count(*) FROM trace_nodes WHERE trace_id IN (?, ?)", (old_trace, new_trace)
        ).fetchone() == (0,)
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_partial_clarification_stays_pending(api):
    login(api.client)
    model = model_for(api.client)
    api.agents.resolve_ambiguities = False
    revised = api.client.post(
        f"/api/fsm/models/{model['id']}/clarifications",
        json={"model_version_id": model["latest_version_id"], "clarifications": "补充部分规则"},
    ).json()
    assert revised["versions"][0]["status"] == "pending"
    assert revised["versions"][0]["document"]["ambiguities"]
    assert (
        api.client.post(
            f"/api/fsm/models/{model['id']}/confirm",
            json={"model_version_id": revised["latest_version_id"]},
        ).status_code
        == 409
    )


def test_invalid_upstream_and_rejected_input_do_not_create_models(api):
    login(api.client)
    api.agents.failure = AppError(502, "invalid_model", "二次校验失败。")
    assert api.client.post("/api/fsm/models", json={"user_input": "规则"}).status_code == 502
    api.agents.failure = None
    api.agents.generated = {
        "is_valid_input": False,
        "rejection_reason": "不涉及状态流转",
        "scene_name": "",
        "summary": "",
        "initial_state": None,
        "states": [],
        "events": [],
        "transitions": [],
        "ambiguities": [],
    }
    response = api.client.post("/api/fsm/models", json={"user_input": "天气如何"})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "input_rejected"
    assert api.client.get("/api/fsm/models").json()["total"] == 3


def test_steps_rejection_undo_branch_and_review_use_only_effective_backend_path(api):
    login(api.client)
    trace = start_trace(api.client)
    trace_id = trace["trace_id"]
    first = api.client.post(
        f"/api/simulations/{trace_id}/steps", json={"event_id": "timer_tick", "expected_version": 0}
    ).json()
    assert first["current_state"] == "green" and first["version"] == 1
    rejected = api.client.post(
        f"/api/simulations/{trace_id}/steps", json={"event_id": "unknown", "expected_version": 1}
    ).json()
    assert rejected["current_state"] == "green"
    assert rejected["trace_logs"][-1]["status"] == "REJECTED"
    assert (
        api.client.post(
            f"/api/simulations/{trace_id}/steps",
            json={"event_id": "timer_tick", "expected_version": 1},
        ).status_code
        == 409
    )
    assert (
        api.client.post(
            f"/api/simulations/{trace_id}/undo", json={"expected_version": 1}
        ).status_code
        == 409
    )
    undo = api.client.post(f"/api/simulations/{trace_id}/undo", json={"expected_version": 2}).json()
    assert undo["version"] == 3 and undo["trace_logs"] == first["trace_logs"]
    branch = api.client.post(
        f"/api/simulations/{trace_id}/steps", json={"event_id": "timer_tick", "expected_version": 3}
    ).json()
    assert branch["current_state"] == "yellow" and branch["version"] == 4
    assert all(entry["event"] == "timer_tick" for entry in branch["trace_logs"])
    assert api.client.get(f"/api/traces/{trace_id}").json() == branch
    assert api.agents.calls == []  # Events and Undo never invoke an LLM.
    response = api.client.post(f"/api/traces/{trace_id}/review", json={"expected_version": 4})
    assert response.status_code == 200 and response.headers["content-type"] == "application/json"
    assert response.json()["trace_version"] == 4
    assert response.json()["usage"] == {"total_tokens": 12}
    assert api.agents.calls[-1][2] == branch
    assert (
        api.client.post(f"/api/traces/{trace_id}/review", json={"expected_version": 3}).status_code
        == 409
    )
    assert len(api.agents.calls) == 1


def test_undo_empty_trace_is_409(api):
    login(api.client)
    trace = start_trace(api.client)
    response = api.client.post(
        f"/api/simulations/{trace['trace_id']}/undo", json={"expected_version": 0}
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "empty_trace"


def test_review_response_remains_bound_to_snapshot_when_trace_changes(api):
    login(api.client)
    trace = start_trace(api.client)
    trace_id = trace["trace_id"]
    api.agents.review_entered = Event()
    api.agents.review_release = Event()
    with ThreadPoolExecutor(max_workers=1) as executor:
        pending = executor.submit(
            api.client.post, f"/api/traces/{trace_id}/review", json={"expected_version": 0}
        )
        try:
            assert api.agents.review_entered.wait(5)
            response = api.client.post(
                f"/api/simulations/{trace_id}/steps",
                json={"event_id": "timer_tick", "expected_version": 0},
            )
            assert response.status_code == 200 and response.json()["version"] == 1
        finally:
            api.agents.review_release.set()
        review = pending.result(timeout=5)
    assert review.status_code == 200
    assert review.json()["trace_version"] == 0
    assert api.agents.calls[-1][2]["trace_logs"] == []


@pytest.mark.parametrize("injected", [{"trace_logs": []}, {"current_state": "hacked"}])
def test_client_cannot_supply_review_or_step_state(api, injected):
    login(api.client)
    trace = start_trace(api.client)
    for path, body in [
        (f"/api/traces/{trace['trace_id']}/review", {"expected_version": 0}),
        (f"/api/simulations/{trace['trace_id']}/steps", {"event_id": "x", "expected_version": 0}),
    ]:
        assert api.client.post(path, json={**body, **injected}).status_code == 422
    assert api.agents.calls == []
    assert api.client.get(f"/api/traces/{trace['trace_id']}").json() == trace


def test_request_errors_are_safe_and_mutations_reject_foreign_origins(api):
    secret = "sensitive-password-" * 20
    response = api.client.post("/api/auth/login", json={"password": secret})
    assert response.status_code == 422
    assert secret not in response.text
    assert "input" not in response.json()["error"]["details"][0]
    response = api.client.post(
        "/api/auth/login",
        json={"password": "test-password"},
        headers={"Origin": "https://attacker.example"},
    )
    assert response.status_code == 403
    assert not api.client.cookies.get(COOKIE_NAME)
    assert api.client.post("/api/auth/login", content="password=x").status_code == 415
    assert (
        api.client.post(
            "/api/auth/login", content="x" * 65537, headers={"Content-Type": "application/json"}
        ).status_code
        == 413
    )
    assert (
        api.client.post(
            "/api/auth/login", content="{bad", headers={"Content-Type": "application/json"}
        ).status_code
        == 422
    )
    assert (
        api.client.post(
            "/api/auth/login",
            json={"password": "test-password"},
            headers={"Origin": "http://127.0.0.1:5173"},
        ).status_code
        == 200
    )
    assert api.client.get("/api/auth/me").headers["cache-control"] == "no-store"


@pytest.mark.parametrize("operation", ["generate", "revise"])
def test_total_deadline_includes_persistence_and_blocks_late_commit(api, monkeypatch, operation):
    login(api.client)
    repository = api.app.state.repository
    model = model_for(api.client)
    setting = "agent1_total_timeout" if operation == "generate" else "agent2_total_timeout"
    setattr(api.settings, setting, 0.1)
    method_name = "create_model" if operation == "generate" else "revise_model"
    original = getattr(repository, method_name)
    entered, finished = Event(), Event()

    def delayed_write(*args, **kwargs):
        entered.set()
        try:
            time.sleep(0.2)
            return original(*args, **kwargs)
        finally:
            finished.set()

    monkeypatch.setattr(repository, method_name, delayed_write)
    if operation == "generate":
        path, body = "/api/fsm/models", {"user_input": "红绿黄循环"}
    else:
        path = f"/api/fsm/models/{model['id']}/clarifications"
        body = {"model_version_id": model["latest_version_id"], "clarifications": "红灯启动"}
    response = api.client.post(path, json=body)
    assert entered.is_set()
    assert response.status_code == 504
    assert response.json()["error"]["code"] == "request_timeout"
    assert finished.wait(5)
    assert repository.list_models()["total"] == 3
    assert repository.get_model(model["id"]) == model


def test_long_valid_model_event_id_can_be_used_via_steps_api(api):
    login(api.client)
    event_id = "x" * 129
    api.agents.generated["events"][0]["id"] = event_id
    for transition in api.agents.generated["transitions"]:
        transition["event"] = event_id
    response = api.client.post("/api/fsm/models", json={"user_input": "合法的长事件标识符"})
    assert response.status_code == 201, response.text
    model = response.json()
    version_id = model["latest_version_id"]
    assert (
        api.client.post(
            f"/api/fsm/models/{model['id']}/confirm",
            json={"model_version_id": version_id, "accept_defaults": True},
        ).status_code
        == 200
    )
    trace = api.client.post("/api/simulations", json={"model_version_id": version_id}).json()
    response = api.client.post(
        f"/api/simulations/{trace['trace_id']}/steps",
        json={"event_id": event_id, "expected_version": 0},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["current_state"] == "green"
    assert result["trace_logs"][0]["event"] == event_id
    assert result["trace_logs"][0]["status"] == "ACCEPTED"


def test_model_detail_versions_are_bounded_paginated_and_report_total(api):
    login(api.client)
    model = model_for(api.client)
    model_id = model["id"]
    for _ in range(21):
        response = api.client.post(
            f"/api/fsm/models/{model_id}/clarifications",
            json={"model_version_id": model["latest_version_id"], "clarifications": "保留规则"},
        )
        assert response.status_code == 200, response.text
        model = response.json()
    default = api.client.get(f"/api/fsm/models/{model_id}").json()
    assert default["version_total"] == 22
    assert len(default["versions"]) == 20
    assert [version["version"] for version in default["versions"]] == list(range(22, 2, -1))
    page = api.client.get(f"/api/fsm/models/{model_id}?version_limit=2&version_offset=20").json()
    assert page["version_total"] == 22
    assert [version["version"] for version in page["versions"]] == [2, 1]
    assert page["latest_version_id"] == default["latest_version_id"]
    assert (
        api.client.get(f"/api/fsm/models/{model_id}?version_limit=100&version_offset=22").json()[
            "versions"
        ]
        == []
    )
    for query in (
        "version_limit=0",
        "version_limit=101",
        "version_offset=-1",
        f"version_offset={2**63}",
    ):
        assert api.client.get(f"/api/fsm/models/{model_id}?{query}").status_code == 422
    assert api.client.get(f"/api/fsm/models?offset={2**63}").status_code == 422


@pytest.mark.parametrize("operation", ["generate", "revise", "review"])
def test_expired_deadline_after_session_lookup_never_starts_agent(api, monkeypatch, operation):
    login(api.client)
    model = model_for(api.client)
    trace = start_trace(api.client)
    routes = {
        "generate": ("/api/fsm/models", {"user_input": "红绿黄循环"}, "agent1_total_timeout"),
        "revise": (
            f"/api/fsm/models/{model['id']}/clarifications",
            {"model_version_id": model["latest_version_id"], "clarifications": "红灯启动"},
            "agent2_total_timeout",
        ),
        "review": (
            f"/api/traces/{trace['trace_id']}/review",
            {"expected_version": 0},
            "agent3_total_timeout",
        ),
    }
    path, body, setting = routes[operation]
    setattr(api.settings, setting, 0.01)
    original = api.app.state.repository.get_session

    def delayed_auth(token):
        time.sleep(0.03)
        return original(token)

    monkeypatch.setattr(api.app.state.repository, "get_session", delayed_auth)
    response = api.client.post(path, json=body)
    assert response.status_code == 504, response.text
    assert response.json()["error"]["code"] == "request_timeout"
    assert api.agents.calls == []


def test_request_body_timeout_returns_408_without_reaching_routes(settings, monkeypatch):
    monkeypatch.setattr("backend.app.core.middleware.BODY_TIMEOUT_SECONDS", 0.01)
    sent, downstream = [], []

    async def application(scope, receive, send):
        downstream.append(True)

    async def receive():
        await asyncio.Event().wait()

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/api/auth/login",
        "raw_path": b"/api/auth/login",
        "root_path": "",
        "query_string": b"",
        "headers": [(b"host", b"testserver"), (b"content-type", b"application/json")],
        "server": ("testserver", 80),
        "client": ("127.0.0.1", 1234),
    }
    asyncio.run(RequestGuard(application, settings)(scope, receive, send))
    assert downstream == []
    assert sent[0]["type"] == "http.response.start" and sent[0]["status"] == 408
    assert json.loads(sent[1]["body"])["error"]["code"] == "body_timeout"


@pytest.mark.parametrize("operation", ["generate", "revise"])
@pytest.mark.parametrize("commit_fails", [False, True])
def test_commit_crossing_deadline_returns_collected_actual_outcome(
    api, monkeypatch, operation, commit_fails
):
    login(api.client)
    repository = api.app.state.repository
    previous = model_for(api.client)
    setting = "agent1_total_timeout" if operation == "generate" else "agent2_total_timeout"
    setattr(api.settings, setting, 0.08)
    real_connect = sqlite3.connect
    commit_started, commit_finished = Event(), Event()
    writes = []

    class SlowCommitConnection(sqlite3.Connection):
        def commit(self):
            # Authentication and model lookups are read-only. Delay only the target write.
            if self.total_changes:
                writes.append(self.total_changes)
                commit_started.set()
                try:
                    time.sleep(0.15)
                    if commit_fails:
                        raise sqlite3.OperationalError("simulated disk I/O failure")
                    return super().commit()
                finally:
                    commit_finished.set()
            return super().commit()

    def connect(*args, **kwargs):
        return real_connect(*args, **kwargs, factory=SlowCommitConnection)

    monkeypatch.setattr(sqlite3, "connect", connect)
    if operation == "generate":
        path, body = "/api/fsm/models", {"user_input": "红绿黄循环"}
    else:
        path = f"/api/fsm/models/{previous['id']}/clarifications"
        body = {"model_version_id": previous["latest_version_id"], "clarifications": "红灯启动"}
    response = api.client.post(path, json=body)
    # No timeout response while the write is still in flight, and exactly one write attempt.
    assert commit_started.is_set() and commit_finished.is_set()
    assert len(writes) == 1
    if commit_fails:
        assert response.status_code == 503, response.text
        assert response.json()["error"]["code"] == "storage_unavailable"
        assert repository.list_models()["total"] == 3
        assert repository.get_model(previous["id"]) == previous
    else:
        assert response.status_code == (201 if operation == "generate" else 200), response.text
        result = response.json()
        saved = repository.get_model(result["id"])
        assert saved == result
        assert result["version_total"] == (1 if operation == "generate" else 2)
        assert repository.list_models()["total"] == (4 if operation == "generate" else 3)
        if operation == "revise":
            assert result["versions"][1] == previous["versions"][0]


@pytest.mark.parametrize("port", ["abc", "99999", "0"])
def test_invalid_llm_endpoint_ports_fail_configuration_validation(port):
    with pytest.raises(ValidationError, match="invalid port"):
        Settings(llm_base_url=f"https://provider.example:{port}/v1")
