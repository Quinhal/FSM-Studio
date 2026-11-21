"""Contract and graph-rule acceptance for generated and revised FSM documents."""

from copy import deepcopy
from typing import Any

import pytest

from backend.app.domain.fsm import validate_fsm
from backend.app.schemas.fsm import FSMDocument


def state(state_id: str, kind: str = "normal") -> dict[str, str]:
    return {"id": state_id, "label": "状态", "type": kind, "description": ""}


def transition(source: str, target: str, event: str = "timer_tick") -> dict[str, str]:
    return {"source": source, "event": event, "target": target, "condition_note": ""}


@pytest.fixture
def traffic_light() -> dict[str, Any]:
    return {
        "is_valid_input": True,
        "rejection_reason": None,
        "scene_name": "交通信号灯",
        "summary": "红绿黄三色按定时事件循环切换。",
        "initial_state": "red",
        "states": [state("red", "initial"), state("green"), state("yellow")],
        "events": [{"id": "timer_tick", "label": "计时结束"}],
        "transitions": [
            transition("red", "green"),
            transition("green", "yellow"),
            transition("yellow", "red"),
        ],
        "ambiguities": [
            {
                "id": "amb_1",
                "quote": "初始灯色未声明",
                "question": "启动时亮什么灯？",
                "options": ["红灯", "绿灯"],
                "default_assumption": "默认红灯启动。",
            }
        ],
    }


@pytest.fixture
def rejection() -> dict[str, Any]:
    return {
        "is_valid_input": False,
        "rejection_reason": "输入不涉及状态流转。",
        "scene_name": "",
        "summary": "",
        "initial_state": None,
        "states": [],
        "events": [],
        "transitions": [],
        "ambiguities": [],
    }


def replace_at(payload: dict[str, Any], path: list[str | int], value: Any) -> None:
    target = payload
    for part in path[:-1]:
        target = target[part]
    target[path[-1]] = value


def assert_error(result: Any, code: str, path: list[str | int] | None = None) -> None:
    assert not result.can_confirm
    matches = [issue for issue in result.errors if issue.code == code]
    assert matches, result.model_dump()
    assert all(issue.severity == "error" and issue.message for issue in matches)
    if path is not None:
        assert any(issue.path == path for issue in matches), result.model_dump()


def test_valid_cycle_preserves_document_and_can_enter_confirmation(traffic_light):
    original = deepcopy(traffic_light)
    result = validate_fsm(traffic_light)

    assert result.can_confirm
    assert result.errors == result.warnings == []
    assert result.model is not None
    assert result.model.model_dump() == original
    assert traffic_light == original
    assert result.model_dump(mode="json")["can_confirm"] is True


def test_parsed_document_uses_same_validation_entry_point(traffic_light):
    document = FSMDocument.model_validate(traffic_light)
    result = validate_fsm(document)

    assert result.can_confirm
    assert result.model is not None
    assert result.model.model_dump() == traffic_light


def test_mutated_model_instance_is_revalidated_including_nested_values(traffic_light):
    document = FSMDocument.model_validate(traffic_light)
    document.states[0].label = ""

    result = validate_fsm(document)

    assert_error(result, "schema_error", ["states", 0, "label"])
    assert result.model is None


def test_valid_rejection_is_not_a_confirmable_model(rejection):
    result = validate_fsm(rejection)

    assert result.model is not None
    assert result.model.is_valid_input is False
    assert result.errors == result.warnings == []
    assert not result.can_confirm
    assert result.model_dump(mode="json")["can_confirm"] is False


@pytest.mark.parametrize("reason", [None, "", " \t\n"])
def test_rejected_input_requires_meaningful_reason(rejection, reason):
    rejection["rejection_reason"] = reason
    assert_error(validate_fsm(rejection), "invalid_rejection", ["rejection_reason"])


@pytest.mark.parametrize(
    "field", ["initial_state", "states", "events", "transitions", "ambiguities"]
)
def test_rejected_input_cannot_contain_a_model(rejection, traffic_light, field):
    rejection[field] = traffic_light[field]
    assert_error(validate_fsm(rejection), "invalid_rejection", [field])


@pytest.mark.parametrize("reason", ["拒绝理由", ""])
def test_valid_input_cannot_also_have_rejection_reason(traffic_light, reason):
    traffic_light["rejection_reason"] = reason
    assert_error(validate_fsm(traffic_light), "unexpected_rejection_reason", ["rejection_reason"])


@pytest.mark.parametrize("collection", ["states", "events"])
@pytest.mark.parametrize("length", [1, 8, 9, 16])
def test_relaxed_label_lengths_are_accepted(traffic_light, collection, length):
    traffic_light[collection][0]["label"] = "字" * length
    assert validate_fsm(traffic_light).can_confirm


@pytest.mark.parametrize("collection", ["states", "events"])
@pytest.mark.parametrize("label", ["", "字" * 17, " \t\n"])
def test_label_hard_boundaries_are_enforced(traffic_light, collection, label):
    traffic_light[collection][0]["label"] = label
    assert_error(validate_fsm(traffic_light), "schema_error", [collection, 0, "label"])


@pytest.mark.parametrize("length", [0, 15, 16, 40])
def test_description_hard_limit_is_forty(traffic_light, length):
    traffic_light["states"][0]["description"] = "述" * length
    assert validate_fsm(traffic_light).can_confirm


def test_description_over_forty_is_rejected(traffic_light):
    traffic_light["states"][0]["description"] = "述" * 41
    assert_error(validate_fsm(traffic_light), "schema_error", ["states", 0, "description"])


def test_noncore_text_style_is_not_a_graph_constraint(traffic_light):
    traffic_light["scene_name"] = "超过原始提示词十二字建议的交通信号灯场景名称"
    traffic_light["states"][0]["label"] = "Ready"
    traffic_light["transitions"][0]["condition_note"] = "timer_count >= 3（仅作业务说明）"
    assert validate_fsm(traffic_light).can_confirm


@pytest.mark.parametrize(
    "path",
    [
        ["states", 0, "id"],
        ["events", 0, "id"],
        ["ambiguities", 0, "id"],
        ["initial_state"],
        ["transitions", 0, "source"],
        ["transitions", 0, "target"],
        ["transitions", 0, "event"],
    ],
)
@pytest.mark.parametrize("identifier", ["", "Upper", "bad-id", "bad id", "状态", "red\n"])
def test_identifiers_match_the_entire_allowed_character_set(traffic_light, path, identifier):
    replace_at(traffic_light, path, identifier)
    assert_error(validate_fsm(traffic_light), "schema_error", path)


@pytest.mark.parametrize("identifier", ["0", "_", "1_first"])
def test_id_does_not_require_a_leading_letter(traffic_light, identifier):
    traffic_light["initial_state"] = identifier
    traffic_light["states"] = [state(identifier, "initial")]
    traffic_light["transitions"] = []
    assert validate_fsm(traffic_light).can_confirm


@pytest.mark.parametrize(
    ("path", "value"),
    [
        (["is_valid_input"], "true"),
        (["is_valid_input"], 1),
        (["is_valid_input"], 0),
        (["scene_name"], 123),
        (["states", 0, "label"], 123),
        (["states", 0, "type"], "other"),
        (["states", 0, "description"], None),
        (["states"], None),
        (["events"], {}),
        (["ambiguities", 0, "options"], "红灯"),
        (["ambiguities", 0, "options"], [1, 2]),
    ],
)
def test_schema_rejects_wrong_types_without_coercion(traffic_light, path, value):
    replace_at(traffic_light, path, value)
    result = validate_fsm(traffic_light)
    assert_error(result, "schema_error")
    assert result.model is None


@pytest.mark.parametrize("payload", [None, [], "{}", 1, True])
def test_nonobject_input_returns_structured_schema_errors(payload):
    result = validate_fsm(payload)
    assert_error(result, "schema_error")
    assert result.model is None
    assert result.warnings == []


@pytest.mark.parametrize(
    "field",
    [
        "is_valid_input",
        "rejection_reason",
        "scene_name",
        "summary",
        "initial_state",
        "states",
        "events",
        "transitions",
        "ambiguities",
    ],
)
def test_top_level_fields_are_required(traffic_light, field):
    del traffic_light[field]
    assert_error(validate_fsm(traffic_light), "schema_error", [field])


@pytest.mark.parametrize(
    ("collection", "field"),
    [
        ("states", "description"),
        ("events", "label"),
        ("transitions", "condition_note"),
        ("ambiguities", "default_assumption"),
    ],
)
def test_nested_contract_fields_are_required(traffic_light, collection, field):
    del traffic_light[collection][0][field]
    assert_error(validate_fsm(traffic_light), "schema_error", [collection, 0, field])


@pytest.mark.parametrize(
    "path",
    [
        ["variables"],
        ["states", 0, "count"],
        ["events", 0, "action"],
        ["transitions", 0, "guard"],
        ["ambiguities", 0, "execute"],
    ],
)
def test_unknown_fields_and_runtime_expressions_are_not_silently_ignored(traffic_light, path):
    replace_at(traffic_light, path, "count + 1")
    assert_error(validate_fsm(traffic_light), "schema_error", path)


def test_schema_reports_all_independent_field_errors(traffic_light):
    traffic_light["states"][0]["label"] = ""
    traffic_light["events"][0]["id"] = "BAD"
    result = validate_fsm(traffic_light)

    assert_error(result, "schema_error", ["states", 0, "label"])
    assert_error(result, "schema_error", ["events", 0, "id"])
    assert result.model is None
    assert result.warnings == []


@pytest.mark.parametrize("collection", ["states", "events", "ambiguities"])
def test_duplicate_ids_are_reported_before_any_dictionary_can_hide_them(traffic_light, collection):
    index = len(traffic_light[collection])
    traffic_light[collection].append(deepcopy(traffic_light[collection][0]))
    result = validate_fsm(traffic_light)

    assert_error(result, "duplicate_id", [collection, index, "id"])
    assert result.model is not None


def test_state_and_event_have_separate_id_namespaces(traffic_light):
    traffic_light["events"][0]["id"] = "red"
    for edge in traffic_light["transitions"]:
        edge["event"] = "red"
    assert validate_fsm(traffic_light).can_confirm


@pytest.mark.parametrize(
    ("initial", "code"),
    [(None, "missing_initial_state"), ("missing", "unknown_initial_state")],
)
def test_valid_input_needs_an_existing_initial_reference(traffic_light, initial, code):
    traffic_light["initial_state"] = initial
    assert_error(validate_fsm(traffic_light), code, ["initial_state"])


@pytest.mark.parametrize("initial_indices", [[], [0, 1]])
def test_exactly_one_initial_type_is_required(traffic_light, initial_indices):
    for index, item in enumerate(traffic_light["states"]):
        item["type"] = "initial" if index in initial_indices else "normal"
    assert_error(validate_fsm(traffic_light), "initial_state_count")


def test_initial_reference_and_type_must_agree(traffic_light):
    traffic_light["initial_state"] = "green"
    assert_error(validate_fsm(traffic_light), "initial_state_mismatch")


@pytest.mark.parametrize(
    ("field", "code"),
    [("source", "unknown_state"), ("target", "unknown_state"), ("event", "unknown_event")],
)
def test_dangling_references_are_located(traffic_light, field, code):
    traffic_light["transitions"][0][field] = "missing"
    assert_error(validate_fsm(traffic_light), code, ["transitions", 0, field])


@pytest.mark.parametrize("target", ["green", "yellow"])
def test_same_source_event_is_an_error_even_with_same_target(traffic_light, target):
    traffic_light["transitions"].append(transition("red", target))
    assert_error(validate_fsm(traffic_light), "duplicate_transition")


def test_noninitial_state_without_incoming_edge_is_blocking(traffic_light):
    traffic_light["states"].append(state("island"))
    result = validate_fsm(traffic_light)

    assert_error(result, "state_without_incoming")
    assert result.warnings == []


def test_single_initial_node_and_empty_transition_table_are_valid(traffic_light):
    traffic_light["states"] = [state("red", "initial")]
    traffic_light["events"] = []
    traffic_light["transitions"] = []
    result = validate_fsm(traffic_light)

    assert result.can_confirm
    assert result.errors == result.warnings == []


def test_partial_transition_table_and_unused_events_are_valid(traffic_light):
    traffic_light["events"].append({"id": "manual_reset", "label": "重置"})
    assert validate_fsm(traffic_light).can_confirm


def test_terminal_state_may_have_outgoing_edges(traffic_light):
    traffic_light["states"][2]["type"] = "terminal"
    assert validate_fsm(traffic_light).can_confirm


@pytest.mark.parametrize("self_loop", [False, True])
def test_unreachable_cycles_and_their_successors_are_nonblocking(traffic_light, self_loop):
    traffic_light["states"].extend([state("island_a"), state("island_b"), state("tail")])
    traffic_light["events"].append({"id": "leave", "label": "离开"})
    if self_loop:
        traffic_light["transitions"].extend(
            [transition("island_a", "island_a"), transition("island_b", "island_b")]
        )
    else:
        traffic_light["transitions"].extend(
            [transition("island_a", "island_b"), transition("island_b", "island_a")]
        )
    traffic_light["transitions"].append(transition("island_a", "tail", "leave"))
    result = validate_fsm(traffic_light)

    assert result.can_confirm  # Eligibility only; explicit user confirmation is a later API.
    assert result.errors == []
    assert len(result.warnings) == 3
    assert all(
        issue.code == "unreachable_state" and issue.severity == "warning" and issue.message
        for issue in result.warnings
    )
    assert {issue.path[1] for issue in result.warnings} == {3, 4, 5}
    assert result.model_dump(mode="json")["can_confirm"] is True


def test_independent_graph_errors_are_aggregated_without_reachability_noise(traffic_light):
    traffic_light["events"].append(deepcopy(traffic_light["events"][0]))
    traffic_light["transitions"][0].update(source="missing", event="unknown")
    traffic_light["transitions"].append(transition("green", "red"))
    result = validate_fsm(traffic_light)

    assert_error(result, "duplicate_id", ["events", 1, "id"])
    assert_error(result, "unknown_state", ["transitions", 0, "source"])
    assert_error(result, "unknown_event", ["transitions", 0, "event"])
    assert_error(result, "duplicate_transition")
    assert result.warnings == []
    assert result.model is not None


def test_three_failure_limit_is_represented_by_discrete_states(traffic_light):
    traffic_light.update(
        scene_name="登录锁定",
        summary="三次密码错误后锁定，此前密码正确可登录。",
        initial_state="idle",
        states=[
            state("idle", "initial"),
            state("fail_1"),
            state("fail_2"),
            state("locked", "terminal"),
            state("logged_in", "terminal"),
        ],
        events=[{"id": "wrong", "label": "密码错误"}, {"id": "correct", "label": "密码正确"}],
        transitions=[
            transition("idle", "fail_1", "wrong"),
            transition("fail_1", "fail_2", "wrong"),
            transition("fail_2", "locked", "wrong"),
            transition("idle", "logged_in", "correct"),
            transition("fail_1", "logged_in", "correct"),
            transition("fail_2", "logged_in", "correct"),
        ],
        ambiguities=[],
    )
    result = validate_fsm(traffic_light)

    assert result.can_confirm
    assert result.errors == result.warnings == []
    assert result.model is not None
    # Verify the explicit counter representation is preserved; no runtime expression is evaluated.
    assert [item.id for item in result.model.states] == [
        "idle",
        "fail_1",
        "fail_2",
        "locked",
        "logged_in",
    ]
    assert result.model.model_dump()["transitions"] == traffic_light["transitions"]
