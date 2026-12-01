"""Strict request bodies never accept client-supplied states or trace logs."""

from typing import Annotated, Literal

from pydantic import Field, StringConstraints

from backend.app.schemas.fsm import ContractModel

ResourceId = Annotated[str, StringConstraints(min_length=1, max_length=128)]
InputText = Annotated[str, StringConstraints(min_length=1, max_length=12000, pattern=r"\S")]


class LoginRequest(ContractModel):
    password: Annotated[str, StringConstraints(min_length=1, max_length=256)]


class EmptyRequest(ContractModel):
    pass


class GenerateRequest(ContractModel):
    input_type: Literal["natural_language", "code"] = "natural_language"
    user_input: InputText


class ClarificationRequest(ContractModel):
    model_version_id: ResourceId
    clarifications: InputText


class ConfirmRequest(ContractModel):
    model_version_id: ResourceId
    accept_defaults: bool = False


class RestoreModelRequest(ContractModel):
    model_version_id: ResourceId
    source_version_id: ResourceId


class DeleteModelRequest(ContractModel):
    model_version_id: ResourceId


class SimulationRequest(ContractModel):
    model_version_id: ResourceId


class VersionRequest(ContractModel):
    expected_version: Annotated[int, Field(ge=0)]


class StepRequest(VersionRequest):
    # The request-body/model byte budgets bound size; don't reject valid model IDs.
    event_id: Annotated[str, StringConstraints(min_length=1)]
