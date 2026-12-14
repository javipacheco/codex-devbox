import os
import re
from pathlib import Path
from typing import Literal, Self
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, SecretStr, field_validator

from api.schemas import MODEL_PATTERN


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True)

    host: str = "0.0.0.0"
    port: int = Field(default=8000, ge=1, le=65535)
    timeout_seconds: FiniteFloat = Field(default=120, gt=0, le=3600)
    python_enabled: bool = False
    python_bwrap: str = "/usr/bin/bwrap"
    python_runtime: Path = Field(
        default_factory=lambda: Path.home() / ".local/share/codex-devbox-api/python-runtime"
    )
    public_base_url: str | None = None
    mcp_admin_key: SecretStr | None = None
    cors_origins: tuple[str, ...] = ("http://localhost:3000", "http://localhost:5173")
    model: str | None = None
    web_search: Literal["disabled", "cached", "live"] = "live"
    codex_bin: str = Field(default="codex", min_length=1)
    data_dir: Path = Field(default_factory=lambda: Path.home() / ".local/share/codex-devbox-api")

    @field_validator("public_base_url")
    @classmethod
    def validate_public_base_url(cls, value: str | None) -> str | None:
        if value is None:
            return None
        url = urlsplit(value)
        if (
            url.scheme not in ("http", "https")
            or not url.hostname
            or url.username is not None
            or url.password is not None
            or url.query
            or url.fragment
            or "?" in value
            or "#" in value
            or "\\" in value
            or any(char.isspace() or ord(char) < 32 for char in value)
        ):
            raise ValueError(
                "Set an absolute public HTTP(S) base URL without credentials, query or fragment"
            )
        # Accessing port also rejects malformed or out-of-range values.
        _ = url.port
        return value.rstrip("/")

    @field_validator("cors_origins", mode="before")
    @classmethod
    def validate_cors_origins(cls, value):
        origins = value.split(",") if isinstance(value, str) else value
        result = []
        for origin in origins:
            origin = origin.strip().rstrip("/")
            validated = cls.validate_public_base_url(origin)
            if validated is None or urlsplit(validated).path or "*" in validated:
                raise ValueError("Set explicit HTTP(S) origins without paths or wildcards")
            result.append(validated)
        return tuple(dict.fromkeys(result))

    @field_validator("model")
    @classmethod
    def validate_model(cls, value: str | None) -> str | None:
        if value is not None:
            if not re.fullmatch(MODEL_PATTERN, value) or value == "codex":
                raise ValueError("Set an actual Codex model ID, or leave it empty")
        return value

    @field_validator("data_dir", "python_runtime")
    @classmethod
    def absolute_directory(cls, value: Path) -> Path:
        return value.expanduser().resolve()

    @property
    def database(self) -> Path:
        return self.data_dir / "conversations.sqlite3"

    @property
    def workspace(self) -> Path:
        return self.data_dir / "workspace"

    @classmethod
    def from_env(cls) -> Self:
        values = {}
        for field in cls.model_fields:
            value = os.environ.get("CODEX_DEVBOX_" + field.upper())
            if value:
                values[field] = value
        return cls(**values)
