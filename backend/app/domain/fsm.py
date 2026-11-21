"""Deterministic static checks for the shared FSM contract.

The validator never evaluates source text or condition_note. It accepts partial
transition tables and terminal states with outgoing transitions by design.
"""

from pydantic import ValidationError

from backend.app.schemas.fsm import FSMDocument, FSMValidationResult, ValidationIssue


def validate_fsm(payload: object) -> FSMValidationResult:
    """Validate a decoded JSON payload (or model) without mutating the caller.

    Structural failures have no model. Domain failures retain the parsed model
    for diagnosis, but can_confirm is false. Reachability warnings are calculated
    only after graph integrity succeeds, and never prevent human confirmation.
    A rejected input can be well formed without being a confirmable FSM.
    """
    try:
        model = FSMDocument.model_validate(payload)
    except ValidationError as exc:
        return FSMValidationResult(
            model=None,
            errors=[
                ValidationIssue(
                    severity="error",
                    code="schema_error",
                    path=list(error["loc"]),
                    message=error["msg"],
                )
                for error in exc.errors(include_url=False, include_input=False)
            ],
        )

    errors: list[ValidationIssue] = []

    def error(code: str, path: list[str | int], message: str) -> None:
        errors.append(ValidationIssue(severity="error", code=code, path=path, message=message))

    if not model.is_valid_input:
        if model.rejection_reason is None or not model.rejection_reason.strip():
            error("invalid_rejection", ["rejection_reason"], "拒绝输入必须给出非空理由。")
        if model.initial_state is not None:
            error("invalid_rejection", ["initial_state"], "拒绝输入的初始状态必须为 null。")
        for field in ("states", "events", "transitions", "ambiguities"):
            if getattr(model, field):
                error("invalid_rejection", [field], "拒绝输入的模型数组必须为空。")
        return FSMValidationResult(model=model, errors=errors)

    if model.rejection_reason is not None:
        error(
            "unexpected_rejection_reason", ["rejection_reason"], "有效输入的拒绝理由必须为 null。"
        )

    # Check duplicates before constructing graph indexes; never silently overwrite.
    for field in ("states", "events", "ambiguities"):
        seen: set[str] = set()
        for index, item in enumerate(getattr(model, field)):
            if item.id in seen:
                error("duplicate_id", [field, index, "id"], f"同一集合内 ID 重复：{item.id}。")
            seen.add(item.id)

    state_ids = {state.id for state in model.states}
    event_ids = {event.id for event in model.events}
    initial_states = [state for state in model.states if state.type == "initial"]
    if model.initial_state is None:
        error("missing_initial_state", ["initial_state"], "有效模型必须指定初始状态。")
    elif model.initial_state not in state_ids:
        error("unknown_initial_state", ["initial_state"], "初始状态未在 states 中定义。")
    if len(initial_states) != 1:
        error("initial_state_count", ["states"], "模型必须且只能包含一个 type=initial 状态。")
    elif initial_states[0].id != model.initial_state:
        error(
            "initial_state_mismatch", ["initial_state"], "初始状态引用与 type=initial 标记不一致。"
        )

    pairs: set[tuple[str, str]] = set()
    incoming: set[str] = set()
    adjacency: dict[str, list[str]] = {state_id: [] for state_id in state_ids}
    for index, transition in enumerate(model.transitions):
        for field in ("source", "target"):
            if getattr(transition, field) not in state_ids:
                error("unknown_state", ["transitions", index, field], "转移引用了未定义的状态。")
        if transition.event not in event_ids:
            error("unknown_event", ["transitions", index, "event"], "转移引用了未定义的事件。")
        pair = (transition.source, transition.event)
        if pair in pairs:
            error(
                "duplicate_transition",
                ["transitions", index],
                "同一 (source, event) 只能出现一次，即使 target 相同也不能重复。",
            )
        pairs.add(pair)
        if (
            transition.source in state_ids
            and transition.target in state_ids
            and transition.event in event_ids
        ):
            incoming.add(transition.target)
            adjacency[transition.source].append(transition.target)

    for index, state in enumerate(model.states):
        if state.id != model.initial_state and state.id not in incoming:
            error("state_without_incoming", ["states", index], "非初始状态没有有效入边。")

    if errors:
        return FSMValidationResult(model=model, errors=errors)

    # Iterative traversal is O(states + transitions), including cyclic graphs.
    reachable: set[str] = set()
    pending = [model.initial_state] if model.initial_state is not None else []
    while pending:
        current = pending.pop()
        if current in reachable:
            continue
        reachable.add(current)
        pending.extend(adjacency[current])

    warnings = [
        ValidationIssue(
            severity="warning",
            code="unreachable_state",
            path=["states", index],
            message=f"状态 {state.id} 有入边，但从初始状态不可达；请人工核对。",
        )
        for index, state in enumerate(model.states)
        if state.id not in reachable
    ]
    return FSMValidationResult(model=model, warnings=warnings)
