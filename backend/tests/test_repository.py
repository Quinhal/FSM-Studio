"""Persistence, model isolation and transactional trace acceptance."""

import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from threading import Barrier

import pytest

from backend.app.core.errors import AppError
from backend.app.db.repository import (
    MAX_DOCUMENT_BYTES,
    MAX_TRACE_BYTES,
    TRACE_NODE_OVERHEAD,
    Repository,
)
from backend.app.db.seed import demo_models
from backend.app.schemas.fsm import FSMDocument


@pytest.fixture
def repository(tmp_path):
    repository = Repository(tmp_path / "fsm.db")
    repository.initialize()
    return repository


def seed_model(repository, seed_key="traffic_light"):
    summary = next(
        item for item in repository.list_models()["items"] if item["seed_key"] == seed_key
    )
    return repository.get_model(summary["id"])


def confirmed_trace(repository, seed_key="traffic_light"):
    model = seed_model(repository, seed_key)
    version_id = model["latest_version_id"]
    repository.confirm_model(model["id"], version_id, True)
    return repository.create_simulation(version_id)


def assert_app_error(code, operation):
    with pytest.raises(AppError) as captured:
        operation()
    assert captured.value.code == code


def test_initialization_migrates_and_seeds_three_pending_models_idempotently(repository):
    first = repository.list_models()
    assert first["total"] == 3
    assert {item["seed_key"] for item in first["items"]} == {
        "login_lock",
        "smart_door",
        "traffic_light",
    }
    assert all(item["status"] == "pending" for item in first["items"])
    for item in first["items"]:
        version = repository.get_version(item["latest_version_id"])
        assert version["document"]["ambiguities"]
        assert version["warnings"] == []
    repository.initialize()
    assert repository.list_models() == first
    with closing(sqlite3.connect(repository.path)) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 1
        assert connection.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []


def test_each_connection_enables_foreign_keys_and_busy_timeout(repository):
    with repository._connection() as connection:
        assert connection.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert connection.execute("PRAGMA busy_timeout").fetchone()[0] == 1000


def test_newer_database_version_is_not_silently_downgraded(repository):
    with closing(sqlite3.connect(repository.path)) as connection:
        connection.execute("PRAGMA user_version = 2")
        connection.commit()
    assert_app_error("schema_version", repository.initialize)


def test_model_roundtrip_pagination_and_restart(repository):
    document = demo_models()["traffic_light"]
    result = repository.create_model(document)
    assert result["seed_key"] is None
    assert result["versions"][0]["document"] == document.model_dump()
    assert result["versions"][0]["version"] == 1
    assert result["versions"][0]["status"] == "pending"
    assert repository.list_models(limit=1)["total"] == 4
    assert len(repository.list_models(limit=1, offset=1)["items"]) == 1
    assert repository.list_models(offset=100)["items"] == []
    restarted = Repository(repository.path)
    restarted.initialize()
    assert restarted.get_model(result["id"]) == result


@pytest.mark.parametrize("limit,offset", [(0, 0), (101, 0), (10, -1), (10, 2**63)])
def test_invalid_pagination_is_rejected(repository, limit, offset):
    assert_app_error("invalid_pagination", lambda: repository.list_models(limit, offset))


@pytest.mark.parametrize("limit,offset", [(0, 0), (101, 0), (10, -1), (10, 2**63)])
def test_invalid_version_pagination_is_rejected(repository, limit, offset):
    model = seed_model(repository)
    assert_app_error("invalid_pagination", lambda: repository.get_model(model["id"], limit, offset))


def test_version_history_is_bounded_pageable_and_retains_old_snapshots(repository):
    model = repository.create_model(demo_models()["traffic_light"])
    oldest_id = model["latest_version_id"]
    oldest = repository.get_version(oldest_id)
    for version_number in range(2, 24):
        document = demo_models()["traffic_light"]
        document.summary = f"版本 {version_number}"
        model = repository.revise_model(model["id"], model["latest_version_id"], document)
        assert model["version_total"] == version_number
        assert len(model["versions"]) == min(version_number, 20)
    first_page = repository.get_model(model["id"])
    assert first_page["version_total"] == 23
    assert [item["version"] for item in first_page["versions"]] == list(range(23, 3, -1))
    second_page = repository.get_model(model["id"], version_limit=20, version_offset=20)
    assert second_page["version_total"] == 23
    assert [item["version"] for item in second_page["versions"]] == [3, 2, 1]
    assert repository.get_model(model["id"], version_offset=23)["versions"] == []
    all_versions = repository.get_model(model["id"], version_limit=100)["versions"]
    assert len(all_versions) == 23
    assert repository.get_version(oldest_id) == oldest
    confirmed = repository.confirm_model(model["id"], model["latest_version_id"], True)
    assert confirmed["version_total"] == 23 and len(confirmed["versions"]) == 20
    assert confirmed["versions"][0]["status"] == "confirmed"


def test_document_size_budget_counts_utf8_bytes_and_rolls_back_large_writes(repository):
    document = demo_models()["traffic_light"]
    document.summary = ""
    empty_size = len(document.model_dump_json().encode("utf-8"))
    available = MAX_DOCUMENT_BYTES - empty_size
    document.summary = "字" * (available // 3) + "a" * (available % 3)
    assert len(document.model_dump_json().encode("utf-8")) == MAX_DOCUMENT_BYTES
    model = repository.create_model(document)
    assert model["versions"][0]["document"] == document.model_dump()
    document.summary += "a"
    assert_app_error("model_too_large", lambda: repository.create_model(document))
    assert_app_error(
        "model_too_large",
        lambda: repository.revise_model(model["id"], model["latest_version_id"], document),
    )
    assert repository.list_models()["total"] == 4
    assert repository.get_model(model["id"]) == model


@pytest.mark.parametrize(
    "operation",
    [
        lambda repo: repo.get_model("missing"),
        lambda repo: repo.get_version("missing"),
        lambda repo: repo.get_trace("missing"),
        lambda repo: repo.create_simulation("missing"),
    ],
)
def test_missing_entities_report_not_found(repository, operation):
    assert_app_error("not_found", lambda: operation(repository))


def test_unconfirmed_model_cannot_create_trace(repository):
    model = seed_model(repository)
    assert_app_error(
        "model_unconfirmed", lambda: repository.create_simulation(model["latest_version_id"])
    )


def test_remaining_ambiguities_need_explicit_default_acceptance(repository):
    model = seed_model(repository)
    assert_app_error(
        "ambiguities_pending",
        lambda: repository.confirm_model(model["id"], model["latest_version_id"], False),
    )
    confirmed = repository.confirm_model(model["id"], model["latest_version_id"], True)
    assert confirmed["versions"][0]["status"] == "confirmed"
    assert confirmed["versions"][0]["confirmed_at"]
    assert repository.confirm_model(model["id"], model["latest_version_id"], True) == confirmed


def test_resolved_model_and_warning_model_can_be_confirmed(repository):
    document = demo_models()["traffic_light"].model_dump()
    document["ambiguities"] = []
    document["states"].append(
        {"id": "island", "label": "孤环", "type": "normal", "description": ""}
    )
    document["transitions"].append(
        {"source": "island", "event": "timer_tick", "target": "island", "condition_note": ""}
    )
    model = repository.create_model(FSMDocument.model_validate(document))
    version_id = model["latest_version_id"]
    assert model["versions"][0]["warnings"][0]["code"] == "unreachable_state"
    repository.confirm_model(model["id"], version_id, False)
    assert repository.create_simulation(version_id)["current_state"] == "red"


def test_revision_creates_pending_snapshot_and_does_not_overwrite_seed_or_old_trace(repository):
    trace = confirmed_trace(repository)
    model = seed_model(repository)
    old_version = repository.get_version(trace["model_version_id"])
    document = deepcopy(old_version["document"])
    document["scene_name"] = "用户修订"
    revised = repository.revise_model(
        model["id"], old_version["id"], FSMDocument.model_validate(document)
    )
    assert revised["latest_version_id"] != old_version["id"]
    assert [version["version"] for version in revised["versions"]] == [2, 1]
    assert revised["versions"][0]["status"] == "pending"
    assert revised["versions"][1] == old_version
    assert repository.get_trace(trace["trace_id"]) == trace
    assert repository.create_simulation(old_version["id"])["current_state"] == "red"
    assert_app_error(
        "version_conflict", lambda: repository.confirm_model(model["id"], old_version["id"], True)
    )
    repository.initialize()
    assert repository.get_model(model["id"]) == revised
    assert repository.list_models()["total"] == 3


def test_stale_and_cross_model_revisions_or_confirmations_cannot_commit(repository):
    model = seed_model(repository)
    other = seed_model(repository, "login_lock")
    document = demo_models()["traffic_light"]
    assert_app_error(
        "version_conflict",
        lambda: repository.confirm_model(model["id"], other["latest_version_id"], True),
    )
    assert_app_error(
        "version_conflict",
        lambda: repository.revise_model(model["id"], other["latest_version_id"], document),
    )
    repository.revise_model(model["id"], model["latest_version_id"], document)
    assert_app_error(
        "version_conflict",
        lambda: repository.revise_model(model["id"], model["latest_version_id"], document),
    )
    assert len(repository.get_model(model["id"])["versions"]) == 2


def test_invalid_or_rejected_documents_are_never_persisted(repository):
    document = demo_models()["traffic_light"]
    document.initial_state = "missing"
    assert_app_error("invalid_model", lambda: repository.create_model(document))
    rejection = FSMDocument.model_validate(
        {
            "is_valid_input": False,
            "rejection_reason": "无状态规则",
            "scene_name": "",
            "summary": "",
            "initial_state": None,
            "states": [],
            "events": [],
            "transitions": [],
            "ambiguities": [],
        }
    )
    assert_app_error("invalid_model", lambda: repository.create_model(rejection))
    assert repository.list_models()["total"] == 3
    model = seed_model(repository)
    assert_app_error(
        "invalid_model",
        lambda: repository.revise_model(model["id"], model["latest_version_id"], document),
    )
    assert repository.get_model(model["id"]) == model


def test_trace_forward_rejected_undo_and_branch_keep_only_active_path(repository):
    trace = confirmed_trace(repository)
    assert trace["version"] == 0 and trace["trace_logs"] == []
    trace_id = trace["trace_id"]
    first = repository.step(trace_id, "timer_tick", 0)
    assert first["current_state"] == "green" and first["version"] == 1
    assert first["trace_logs"][0]["status"] == "ACCEPTED"
    rejected = repository.step(trace_id, "unknown", 1)
    assert rejected["current_state"] == "green" and rejected["version"] == 2
    assert rejected["trace_logs"][1] == {
        "node_id": rejected["trace_logs"][1]["node_id"],
        "step": 2,
        "source": "green",
        "event": "unknown",
        "target": "green",
        "status": "REJECTED",
    }
    restored = repository.undo(trace_id, 2)
    assert restored["trace_logs"] == first["trace_logs"] and restored["version"] == 3
    branch = repository.step(trace_id, "timer_tick", 3)
    assert branch["current_state"] == "yellow" and branch["version"] == 4
    assert [entry["event"] for entry in branch["trace_logs"]] == ["timer_tick", "timer_tick"]
    assert [entry["step"] for entry in branch["trace_logs"]] == [1, 2]
    assert branch["trace_logs"][-1]["node_id"] != rejected["trace_logs"][-1]["node_id"]
    with closing(sqlite3.connect(repository.path)) as connection:
        assert (
            connection.execute(
                "SELECT count(*) FROM trace_nodes WHERE trace_id = ?", (trace_id,)
            ).fetchone()[0]
            == 3
        )
    repository.undo(trace_id, 4)
    empty = repository.undo(trace_id, 5)
    assert empty["current_state"] == "red" and empty["trace_logs"] == []
    assert_app_error("empty_trace", lambda: repository.undo(trace_id, 6))
    assert repository.get_trace(trace_id) == empty


def test_stale_trace_commands_do_not_change_state_or_audit_history(repository):
    trace = confirmed_trace(repository)
    trace = repository.step(trace["trace_id"], "timer_tick", 0)
    assert_app_error(
        "version_conflict", lambda: repository.step(trace["trace_id"], "timer_tick", 0)
    )
    assert_app_error("version_conflict", lambda: repository.undo(trace["trace_id"], 0))
    assert repository.get_trace(trace["trace_id"]) == trace


def test_three_wrong_passwords_lock_and_further_events_are_rejected(repository):
    trace = confirmed_trace(repository, "login_lock")
    for expected_version, target in enumerate(("fail_1", "fail_2", "locked")):
        trace = repository.step(trace["trace_id"], "pwd_wrong", expected_version)
        assert trace["current_state"] == target
    trace = repository.step(trace["trace_id"], "pwd_correct", 3)
    assert trace["current_state"] == "locked"
    assert trace["trace_logs"][-1]["status"] == "REJECTED"


def test_node_limit_includes_abandoned_branches(repository):
    limited = Repository(repository.path, max_trace_steps=2)
    trace = confirmed_trace(limited)
    trace_id = trace["trace_id"]
    limited.step(trace_id, "timer_tick", 0)
    limited.undo(trace_id, 1)
    limited.step(trace_id, "timer_tick", 2)
    restored = limited.undo(trace_id, 3)
    assert_app_error("trace_limit", lambda: limited.step(trace_id, "timer_tick", 4))
    assert limited.get_trace(trace_id) == restored


def test_restart_and_lower_write_limit_preserve_existing_trace(repository):
    trace = confirmed_trace(repository)
    trace_id = trace["trace_id"]
    repository.step(trace_id, "timer_tick", 0)
    saved = repository.step(trace_id, "timer_tick", 1)
    restarted = Repository(repository.path, max_trace_steps=1)
    restarted.initialize()
    assert restarted.get_trace(trace_id) == saved
    assert_app_error("trace_limit", lambda: restarted.step(trace_id, "timer_tick", 2))
    assert restarted.undo(trace_id, 2)["current_state"] == "green"


def test_trace_byte_budget_counts_abandoned_nodes_and_preserves_state_on_failure(repository):
    document = demo_models()["traffic_light"]
    event_id = "a" * 15000
    document.events[0].id = event_id
    for transition in document.transitions:
        transition.event = event_id
    model = repository.create_model(document)
    repository.confirm_model(model["id"], model["latest_version_id"], True)
    trace = repository.create_simulation(model["latest_version_id"])
    trace_id = trace["trace_id"]
    node_bytes = len(event_id.encode("utf-8")) + len(b"redgreen") + TRACE_NODE_OVERHEAD
    capacity = MAX_TRACE_BYTES // node_bytes
    assert 0 < capacity < repository.max_trace_steps
    for _ in range(capacity):
        advanced = repository.step(trace_id, event_id, trace["version"])
        assert advanced["trace_logs"][-1]["status"] == "ACCEPTED"
        assert advanced["current_state"] == "green"
        trace = repository.undo(trace_id, advanced["version"])
        assert trace["current_state"] == "red" and trace["trace_logs"] == []
    assert_app_error("trace_limit", lambda: repository.step(trace_id, event_id, trace["version"]))
    assert repository.get_trace(trace_id) == trace
    with closing(sqlite3.connect(repository.path)) as connection:
        assert (
            connection.execute(
                "SELECT count(*) FROM trace_nodes WHERE trace_id = ?", (trace_id,)
            ).fetchone()[0]
            == capacity
        )


def test_trace_byte_budget_includes_long_source_and_target_ids(repository):
    document = demo_models()["traffic_light"]
    state_id = "s" * 12000
    document.initial_state = state_id
    document.states = [document.states[0]]
    document.states[0].id = state_id
    document.transitions = [document.transitions[0]]
    document.transitions[0].source = state_id
    document.transitions[0].target = state_id
    model = repository.create_model(document)
    repository.confirm_model(model["id"], model["latest_version_id"], True)
    trace = repository.create_simulation(model["latest_version_id"])
    node_bytes = len(state_id.encode("utf-8")) * 2 + len(b"timer_tick") + TRACE_NODE_OVERHEAD
    capacity = MAX_TRACE_BYTES // node_bytes
    for _ in range(capacity):
        trace = repository.step(trace["trace_id"], "timer_tick", trace["version"])
    assert_app_error(
        "trace_limit", lambda: repository.step(trace["trace_id"], "timer_tick", trace["version"])
    )
    assert repository.get_trace(trace["trace_id"]) == trace
    assert len(repository.undo(trace["trace_id"], trace["version"])["trace_logs"]) == capacity - 1


def test_busy_writer_returns_retryable_error_without_partial_model(repository):
    with closing(sqlite3.connect(repository.path, isolation_level=None)) as connection:
        connection.execute("BEGIN IMMEDIATE")
        try:
            assert_app_error(
                "database_busy", lambda: repository.create_model(demo_models()["traffic_light"])
            )
        finally:
            connection.rollback()
    assert repository.list_models()["total"] == 3


def test_concurrent_steps_with_same_version_have_exactly_one_winner(repository):
    trace = confirmed_trace(repository)
    barrier = Barrier(2)

    def attempt():
        barrier.wait(timeout=5)
        try:
            return repository.step(trace["trace_id"], "timer_tick", 0)
        except AppError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: attempt(), range(2)))
    assert sum(isinstance(result, dict) for result in results) == 1
    assert results.count("version_conflict") == 1
    saved = repository.get_trace(trace["trace_id"])
    assert saved["version"] == 1 and len(saved["trace_logs"]) == 1


def test_concurrent_revisions_with_same_base_have_exactly_one_winner(repository):
    model = seed_model(repository)
    barrier = Barrier(2)

    def attempt():
        barrier.wait(timeout=5)
        try:
            return repository.revise_model(
                model["id"], model["latest_version_id"], demo_models()["traffic_light"]
            )
        except AppError as exc:
            return exc.code

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: attempt(), range(2)))
    assert sum(isinstance(result, dict) for result in results) == 1
    assert results.count("version_conflict") == 1
    assert len(repository.get_model(model["id"])["versions"]) == 2


def test_expired_deadline_prevents_create_and_revision(repository):
    document = demo_models()["traffic_light"]
    model = seed_model(repository)
    assert_app_error(
        "request_timeout", lambda: repository.create_model(document, deadline=time.monotonic() - 1)
    )
    assert_app_error(
        "request_timeout",
        lambda: repository.revise_model(
            model["id"], model["latest_version_id"], document, deadline=time.monotonic() - 1
        ),
    )
    assert repository.list_models()["total"] == 3
    assert repository.get_model(model["id"]) == model


def test_deadline_reached_before_commit_rolls_back_model(repository, monkeypatch):
    original = repository._insert_model
    clock = [10.0]
    monkeypatch.setattr("backend.app.db.repository.time.monotonic", lambda: clock[0])

    def slow_insert(*args, **kwargs):
        model_id = original(*args, **kwargs)
        clock[0] = 12.0
        return model_id

    monkeypatch.setattr(repository, "_insert_model", slow_insert)
    assert_app_error(
        "request_timeout",
        lambda: repository.create_model(demo_models()["traffic_light"], deadline=11.0),
    )
    assert repository.list_models()["total"] == 3


def test_sessions_expire_revoke_and_survive_repository_restart(repository):
    repository.create_session("token_hash", time.time() + 60)
    repository.create_session("expired_hash", time.time() - 1)
    assert repository.get_session("token_hash")
    assert not repository.get_session("expired_hash")
    assert not repository.get_session("missing")
    restarted = Repository(repository.path)
    assert restarted.get_session("token_hash")
    restarted.delete_session("token_hash")
    restarted.delete_session("token_hash")
    assert not repository.get_session("token_hash")
    repository.create_session("new_hash", time.time() + 60)
    with closing(sqlite3.connect(repository.path)) as connection:
        assert connection.execute("SELECT token_hash FROM sessions").fetchall() == [("new_hash",)]
