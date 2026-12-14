from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

MODEL_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$"
ModelID = Annotated[str, Field(pattern=MODEL_PATTERN)]
MAX_MESSAGE_LENGTH = 16_384
MAX_MESSAGES = 64


class Message(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: Literal["system", "developer", "user", "assistant"]
    content: str = Field(min_length=1, max_length=MAX_MESSAGE_LENGTH)


class StreamOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")
    include_usage: bool = Field(
        default=False,
        description="With stream=true: a final usage chunk; preceding chunks contain usage=null.",
    )
    include_events: bool = Field(
        default=False,
        description=(
            "Custom extension: with stream=true, emits codex_event for turn.started and "
            "web_search, python_execution or mcp_tool_call activity. Chunks have empty choices. "
            "Does not force tools, "
            "represent OpenAI tool_calls, or expose reasoning or raw search results."
        ),
    )


class CompletionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: ModelID = Field(
        default="codex",
        description=(
            "Visible Codex model ID. Omitted or codex resolves CODEX_DEVBOX_MODEL, "
            "then the Codex configured model, then the catalog default. Unknown IDs return 404; "
            "unavailable defaults or catalog return 503 before streaming starts."
        ),
    )
    codex_backend: Literal["app-server", "exec"] = Field(
        default="app-server",
        description=(
            "Custom extension: select the Codex backend for this request. "
            "Use app-server for JSON-RPC or exec for the command-line adapter."
        ),
    )
    messages: list[Message] = Field(min_length=1, max_length=MAX_MESSAGES)
    conversation_id: UUID | None = Field(
        default=None,
        description="Custom extension: conversation ID; send only new messages when continuing.",
    )
    mcp_ids: list[UUID] = Field(
        default_factory=list,
        max_length=8,
        description="Custom extension: approved public MCP server IDs for this app-server turn.",
    )
    prompt_id: UUID | None = Field(
        default=None,
        description="Custom extension: prepend the active system prompt on the initial request.",
    )
    prompt_parameters: dict[str, str] | None = Field(
        default=None,
        description="Text values for active {{name}} placeholders; requires prompt_id.",
    )
    stream: bool = Field(
        default=False,
        description="false: complete JSON. true: SSE data: <JSON> frames ending with [DONE].",
    )
    stream_options: StreamOptions | None = Field(
        default=None, description="SSE options; rejected with HTTP 400 when stream=false."
    )
    n: Literal[1] = 1
    reasoning_effort: Annotated[str, Field(pattern=r"^[a-z]{1,16}$")] | None = None


class CreateConversation(BaseModel):
    model_config = ConfigDict(extra="forbid")
    model: ModelID = Field(
        default="codex",
        description="Visible model ID or the codex default alias; no inference is generated.",
    )


class Artifact(BaseModel):
    id: str = Field(description="Opaque private file ID, scoped to its conversation.")
    object: Literal["conversation.file"]
    name: str
    media_type: str
    size: int = Field(description="File size in bytes.")
    created: int
    expires_at: int = Field(
        description="Expiry in Unix seconds; refreshed by upload, download or Python execution."
    )
    url: str = Field(
        description=(
            "Attachment URL, absolute when CODEX_DEVBOX_PUBLIC_BASE_URL is configured, "
            "otherwise relative. Custom extension."
        )
    )


class FileList(BaseModel):
    object: Literal["list"]
    data: list[Artifact]


class DeletedFile(BaseModel):
    id: str
    object: Literal["conversation.file"] = "conversation.file"
    deleted: Literal[True] = True
