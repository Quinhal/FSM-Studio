"""The opt-in demo link issues the same revocable sessions as password login."""

import sqlite3
import time
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from backend.app.core.config import Settings
from backend.app.core.security import COOKIE_NAME, token_hash
from backend.app.main import create_app


def demo_settings(tmp_path, **overrides):
    return Settings.model_validate(
        {
            "database_path": tmp_path / "demo.sqlite3",
            "shared_password": "test-password",
            "session_secret": "s" * 32,
            "cookie_secure": False,
            "demo_entry_enabled": True,
            **overrides,
        }
    )


def visit_demo(client, url="/fsm2026"):
    redirect = client.get(url, follow_redirects=False)
    assert redirect.status_code == 303
    assert redirect.headers["location"] == "/api/auth/demo-entry"
    assert "set-cookie" not in redirect.headers
    assert "no-store" in redirect.headers["cache-control"]
    assert redirect.headers["referrer-policy"] == "no-referrer"
    return client.get(redirect.headers["location"], follow_redirects=False)


def test_demo_entry_is_disabled_by_default(tmp_path):
    settings = demo_settings(tmp_path, demo_entry_enabled=False)
    assert Settings().demo_entry_enabled is False
    with TestClient(create_app(settings)) as client:
        response = client.get("/fsm2026", follow_redirects=False)
        assert response.status_code == 404
        assert "set-cookie" not in response.headers
        assert client.get("/api/auth/me").status_code == 401
        assert client.get("/api/auth/demo-entry", follow_redirects=False).status_code == 404


@pytest.mark.parametrize(
    ("secure", "base_url", "me_status"),
    [
        (False, "http://testserver", 200),
        (True, "https://testserver", 200),
        (True, "http://testserver", 401),
    ],
)
def test_demo_entry_redirect_cookie_and_transport(tmp_path, secure, base_url, me_status):
    settings = demo_settings(tmp_path, cookie_secure=secure)
    with TestClient(create_app(settings), base_url=base_url) as client:
        response = visit_demo(client, "/fsm2026?next=https://untrusted.example")
        assert response.status_code == 303
        assert response.headers["location"] == "/"
        assert "no-store" in response.headers["cache-control"]
        assert response.headers["referrer-policy"] == "no-referrer"
        cookie = response.headers["set-cookie"]
        assert "HttpOnly" in cookie and "SameSite=lax" in cookie and "Path=/api" in cookie
        assert ("; Secure" in cookie) is secure
        assert "Max-Age=43200" in cookie
        assert settings.shared_password not in response.text + cookie
        assert settings.session_secret not in response.text + cookie
        assert client.get("/api/auth/me").status_code == me_status


@pytest.mark.parametrize("missing", ["shared_password", "session_secret"])
def test_demo_entry_requires_complete_auth_configuration(tmp_path, missing):
    settings = demo_settings(tmp_path, **{missing: ""})
    with TestClient(create_app(settings)) as client:
        response = client.get("/fsm2026", follow_redirects=False)
        assert response.status_code == 503
        assert "set-cookie" not in response.headers
        assert client.get("/api/health").status_code == 200


def test_demo_session_is_hashed_persistent_expiring_and_revocable(tmp_path):
    settings = demo_settings(tmp_path)
    with TestClient(create_app(settings)) as client:
        visit_demo(client)
        token = client.cookies.get(COOKIE_NAME)
        assert client.get("/api/fsm/models").json()["total"] == 3
    with closing(sqlite3.connect(settings.database_path)) as connection:
        assert connection.execute("SELECT token_hash FROM sessions").fetchall() == [
            (token_hash(token, settings),)
        ]
    with TestClient(create_app(settings)) as client:
        headers = {"Cookie": f"{COOKIE_NAME}={token}"}
        assert client.get("/api/auth/me", headers=headers).status_code == 200
        with closing(sqlite3.connect(settings.database_path)) as connection, connection:
            connection.execute("UPDATE sessions SET expires_at = ?", (time.time() - 1,))
        assert client.get("/api/auth/me", headers=headers).status_code == 401
        visit_demo(client)
        renewed = client.cookies.get(COOKIE_NAME)
        assert client.post("/api/auth/logout", json={}).status_code == 200
        assert client.get("/api/auth/me").status_code == 401
        assert (
            client.get("/api/auth/me", headers={"Cookie": f"{COOKIE_NAME}={renewed}"}).status_code
            == 401
        )


def test_demo_link_and_password_login_share_the_50_attempt_limit(tmp_path):
    settings = demo_settings(tmp_path)
    with TestClient(create_app(settings)) as client:
        for _ in range(25):
            assert client.post("/api/auth/login", json={"password": "wrong"}).status_code == 401
            assert visit_demo(client).status_code == 303
        response = visit_demo(client)
        assert response.status_code == 429
        assert response.json()["error"]["code"] == "login_rate_limited"
        assert "set-cookie" not in response.headers
        assert client.post("/api/auth/login", json={"password": "test-password"}).status_code == 429


def test_only_exact_entry_path_allows_get_and_no_business_route_bypasses_auth(tmp_path):
    settings = demo_settings(tmp_path)
    with TestClient(create_app(settings)) as client:
        for path in ("/fsm2025", "/fsm2026-extra", "/api/fsm2026"):
            response = client.get(path, follow_redirects=False)
            assert response.status_code == 404
            assert "set-cookie" not in response.headers
        assert client.post("/fsm2026", json={}).status_code == 405
        assert client.get("/api/fsm/models").status_code == 401
        assert "/fsm2026" not in client.get("/openapi.json").json()["paths"]
        assert "/api/auth/demo-entry" not in client.get("/openapi.json").json()["paths"]
        assert client.post("/api/auth/login", json={"password": "wrong"}).status_code == 401


def test_revisiting_demo_entry_revokes_the_previous_api_scoped_cookie(tmp_path):
    settings = demo_settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        client.post("/api/auth/login", json={"password": "test-password"})
        old_token = client.cookies.get(COOKIE_NAME)
        assert visit_demo(client).status_code == 303
        new_token = client.cookies.get(COOKIE_NAME)
        assert new_token != old_token
        assert not app.state.repository.get_session(token_hash(old_token, settings))
        assert (
            client.get("/api/auth/me", headers={"Cookie": f"{COOKIE_NAME}={old_token}"}).status_code
            == 401
        )
        assert client.get("/api/auth/me").status_code == 200

        assert visit_demo(client).status_code == 303
        final_token = client.cookies.get(COOKIE_NAME)
        assert final_token != new_token
        assert client.post("/api/auth/logout", json={}).status_code == 200
        for revoked in (old_token, new_token, final_token):
            assert (
                client.get(
                    "/api/auth/me", headers={"Cookie": f"{COOKIE_NAME}={revoked}"}
                ).status_code
                == 401
            )


@pytest.mark.parametrize(("value", "expected"), [("true", True), ("false", False)])
def test_demo_entry_environment_switch(monkeypatch, value, expected):
    monkeypatch.setenv("DEMO_ENTRY_ENABLED", value)
    assert Settings.from_env().demo_entry_enabled is expected
