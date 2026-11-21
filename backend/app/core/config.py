"""Environment configuration; importing the application performs no disk writes."""

import os
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator

PROJECT_ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    database_path: Path = PROJECT_ROOT / "data" / "fsm.sqlite3"
    shared_password: str = Field(default="", repr=False)
    session_secret: str = Field(default="", repr=False)
    cookie_secure: bool = True
    session_ttl_seconds: int = Field(default=43200, ge=60, le=604800)
    allowed_origins: tuple[str, ...] = ("http://127.0.0.1:5173", "http://localhost:5173")
    max_trace_steps: int = Field(default=500, ge=1, le=5000)
    llm_base_url: str = "https://api.openai.com/v1"
    llm_api_key: str = Field(default="", repr=False)
    llm_model: str = ""
    llm_api_style: Literal["chat_completions", "responses"] = "chat_completions"
    llm_concurrency: int = Field(default=5, ge=1, le=5)
    review_concurrency: int = Field(default=2, ge=1, le=2)
    llm_queue_timeout: float = Field(default=5, gt=0, le=5)
    agent1_timeout: float = Field(default=30, gt=0, le=30)
    agent2_timeout: float = Field(default=25, gt=0, le=25)
    agent3_timeout: float = Field(default=20, gt=0, le=20)
    agent1_total_timeout: float = Field(default=75, gt=0, le=75)
    agent2_total_timeout: float = Field(default=65, gt=0, le=65)
    agent3_total_timeout: float = Field(default=25, gt=0, le=25)

    @field_validator("shared_password")
    @classmethod
    def password_length(cls, value: str) -> str:
        if value and (len(value) < 8 or len(value) > 256 or not value.strip()):
            raise ValueError("SHARED_PASSWORD must contain 8 to 256 characters")
        return value

    @field_validator("session_secret")
    @classmethod
    def secret_length(cls, value: str) -> str:
        if value and (len(value) < 32 or not value.strip()):
            raise ValueError("SESSION_SECRET must contain at least 32 characters")
        return value

    @field_validator("llm_base_url")
    @classmethod
    def base_url(cls, value: str) -> str:
        parts = urlsplit(value)
        if (
            parts.scheme not in {"http", "https"}
            or not parts.hostname
            or parts.username
            or parts.password
            or parts.query
            or parts.fragment
        ):
            raise ValueError("LLM_BASE_URL must be an HTTP(S) base URL without credentials/query")
        try:
            if parts.port == 0:
                raise ValueError("port zero is not a provider endpoint")
        except ValueError as exc:
            raise ValueError("LLM_BASE_URL has an invalid port") from exc
        return value.rstrip("/")

    @classmethod
    def from_env(cls) -> "Settings":
        values: dict[str, object] = {}
        for name in cls.model_fields:
            raw = os.environ.get(name.upper())
            if raw is not None:
                values[name] = (
                    tuple(origin.strip().rstrip("/") for origin in raw.split(",") if origin.strip())
                    if name == "allowed_origins"
                    else raw
                )
        return cls.model_validate(values)
