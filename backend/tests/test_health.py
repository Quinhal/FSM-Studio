"""Smoke coverage for the public API used by the dev proxy and future containers."""

from fastapi.testclient import TestClient

from backend.app.core.config import Settings
from backend.app.main import create_app


def test_health_is_available_without_external_services(tmp_path) -> None:
    with TestClient(create_app(Settings(database_path=tmp_path / "health.db"))) as client:
        response = client.get("/api/health")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {"status": "ok", "service": "fsm-api"}


def test_unknown_api_does_not_look_healthy(tmp_path) -> None:
    with TestClient(create_app(Settings(database_path=tmp_path / "health.db"))) as client:
        response = client.get("/api/unknown")

    assert response.status_code == 404
