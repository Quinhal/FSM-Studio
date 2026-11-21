"""FSM wire contracts; graph invariants live in domain.fsm, not field validators."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, computed_field

Identifier = Annotated[str, StringConstraints(pattern=r"^[a-z0-9_]+$")]
Label = Annotated[str, StringConstraints(min_length=1, max_length=16, pattern=r"\S")]
Description = Annotated[str, StringConstraints(max_length=40)]
StateType = Literal["initial", "normal", "terminal"]


class ContractModel(BaseModel):
    """Reject coercions and unrecognized executable/variable fields at every level."""

    model_config = ConfigDict(extra="forbid", strict=True, revalidate_instances="always")


class State(ContractModel):
    id: Identifier
    label: Label
    type: StateType
    description: Description


class Event(ContractModel):
    id: Identifier
    label: Label


class Transition(ContractModel):
    source: Identifier
    event: Identifier
    target: Identifier
    condition_note: str


class Ambiguity(ContractModel):
    id: Identifier
    quote: str
    question: str
    options: list[str]
    default_assumption: str


class FSMDocument(ContractModel):
    """Agent 1/2 payload, including a structurally valid input rejection.

    Parsing this contract alone does not certify graph validity or human approval.
    All fields are required; null and empty lists explicitly represent rejection.
    condition_note is explanatory text and never an executable guard.
    """

    is_valid_input: bool
    rejection_reason: str | None
    scene_name: str
    summary: str
    initial_state: Identifier | None
    states: list[State]
    events: list[Event]
    transitions: list[Transition]
    ambiguities: list[Ambiguity]


class ValidationIssue(ContractModel):
    severity: Literal["error", "warning"]
    code: str
    path: list[str | int]
    message: str


class FSMValidationResult(ContractModel):
    """Only can_confirm indicates static eligibility; it never grants approval."""

    model: FSMDocument | None
    errors: list[ValidationIssue] = Field(default_factory=list)
    warnings: list[ValidationIssue] = Field(default_factory=list)

    @computed_field
    @property
    def can_confirm(self) -> bool:
        return self.model is not None and self.model.is_valid_input and not self.errors
