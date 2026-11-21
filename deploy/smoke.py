"""Actual HTTP acceptance from the API container; credentials never leave memory."""

import argparse
import http.cookiejar
import json
import os
import sys
import urllib.request


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=["create", "verify"])
    args = parser.parse_args()
    base = "http://web:8080"
    cookies = http.cookiejar.CookieJar()
    client = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookies))

    def api(path: str, body: dict | None = None) -> dict:
        request = urllib.request.Request(
            base + path,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json", "Origin": base},
        )
        with client.open(request, timeout=15) as response:
            return json.load(response)

    assert api("/api/health")["status"] == "ok"
    assert api("/api/auth/login", {"password": os.environ["SHARED_PASSWORD"]})["authenticated"]
    assert api("/api/auth/me")["authenticated"]
    session = next(item for item in cookies if item.name == "fsm_session")
    assert session.path == "/api" and not session.secure
    models = api("/api/fsm/models")["items"]
    for key in ("login_lock", "smart_door", "traffic_light"):
        assert sum(model["seed_key"] == key for model in models) == 1
    if args.phase == "verify":
        expected = json.load(sys.stdin)
        actual = api("/api/traces/" + expected["trace_id"])
        assert actual == expected, "Persisted trace changed"
        api("/api/auth/logout", {})
        print(json.dumps({"persisted": True, "trace_id": actual["trace_id"]}))
        return
    model = next(item for item in models if item["seed_key"] == "traffic_light")
    api(
        "/api/fsm/models/" + model["id"] + "/confirm",
        {"model_version_id": model["latest_version_id"], "accept_defaults": True},
    )
    trace = api("/api/simulations", {"model_version_id": model["latest_version_id"]})
    path = "/api/simulations/" + trace["trace_id"]
    assert trace["current_state"] == "red"
    trace = api(path + "/steps", {"event_id": "timer_tick", "expected_version": trace["version"]})
    assert trace["current_state"] == "green"
    trace = api(
        path + "/steps", {"event_id": "unknown_event", "expected_version": trace["version"]}
    )
    assert trace["current_state"] == "green" and trace["trace_logs"][-1]["status"] == "REJECTED"
    discarded = trace["trace_logs"][-1]["node_id"]
    trace = api(path + "/undo", {"expected_version": trace["version"]})
    trace = api(path + "/steps", {"event_id": "timer_tick", "expected_version": trace["version"]})
    assert trace["current_state"] == "yellow" and len(trace["trace_logs"]) == 2
    assert discarded not in [item["node_id"] for item in trace["trace_logs"]]
    assert api("/api/traces/" + trace["trace_id"]) == trace
    api("/api/auth/logout", {})
    print(json.dumps(trace))


if __name__ == "__main__":
    main()
