"""Smoke coverage for the public API used by the dev proxy and future containers."""

from fastapi.testclient import TestClient

from backend.app.main import create_app


def test_health_is_available_without_external_services() -> None:
    with TestClient(create_app()) as client:
        response = client.get("/api/health")

    assert response.status_code == 200
    assert response.headers["content-type"] == "application/json"
    assert response.json() == {"status": "ok", "service": "fsm-api"}


def test_unimplemented_api_does_not_look_healthy() -> None:
    with TestClient(create_app()) as client:
        response = client.get("/api/fsm/models")

    assert response.status_code == 404
