"""OpenAPI documentation models and examples; HTTP serialization stays unchanged."""

import json
from typing import Annotated, Literal
from uuid import UUID

from fastapi import FastAPI
from pydantic import BaseModel, Field

from api.schemas import Artifact


class Usage(BaseModel):
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int
    prompt_tokens_details: dict[str, int] | None = None


class AssistantMessage(BaseModel):
    role: Literal["assistant"]
    content: str


class CompletionChoice(BaseModel):
    index: Literal[0]
    message: AssistantMessage
    finish_reason: Literal["stop"]


class CompletionResponse(BaseModel):
    id: str = Field(description="Identifier of this response, distinct from conversation_id.")
    object: Literal["chat.completion"]
    created: int = Field(description="Creation time in Unix seconds.")
    artifacts: list[Artifact] | None = Field(
        default=None,
        description=(
            "Custom extension: generated file references; omitted when empty. "
            "On SSE, included in the final stop chunk even without activity "
            "events."
        ),
    )
    model: str = Field(description="Resolved real Codex model ID, not the codex alias.")
    conversation_id: UUID = Field(
        description="Custom extension: stable ID used to continue the conversation."
    )
    choices: list[CompletionChoice]
    usage: Usage | None = Field(
        default=None, description="Omitted when the CLI does not report token usage."
    )


class HealthResponse(BaseModel):
    status: Literal["ok"] = Field(description="API liveness; does not check Codex authentication.")


class ModelResponse(BaseModel):
    id: str = Field(description="Model alias or explicit model ID.")
    object: Literal["model"]
    created: int = Field(description="Always 0; this API does not retrieve model creation dates.")
    owned_by: Literal["codex-devbox-api"]


class ModelListResponse(BaseModel):
    object: Literal["list"]
    data: list[ModelResponse]


class ConversationSummary(BaseModel):
    id: UUID = Field(
        description="Public conversation ID; distinct from the internal Codex thread ID."
    )
    object: Literal["conversation"]
    created: int = Field(description="Conversation creation time in Unix seconds.")
    updated: int = Field(
        description="Creation or latest successfully committed turn time in Unix seconds."
    )
    model: str = Field(
        description=(
            "Last successfully selected real model ID, or the initial selection. "
            "Legacy conversations may retain an alias."
        )
    )
    last_turn_incomplete: bool = Field(
        description="True while a turn is pending or after an unconfirmed/interrupted turn."
    )
    title: str | None = Field(
        default=None,
        max_length=80,
        description="First confirmed user message, with whitespace collapsed and truncated.",
    )


class ConversationMessage(BaseModel):
    role: Literal["system", "developer", "user", "assistant"]
    content: str
    created: int = Field(description="Message commit time in Unix seconds.")


class ConversationResponse(ConversationSummary):
    messages: list[ConversationMessage] = Field(
        description="Confirmed messages in order. Failed or pending messages are not included."
    )


class ConversationListResponse(BaseModel):
    object: Literal["list"]
    data: list[ConversationSummary] = Field(
        description="Summaries, newest first. Use the detail route to retrieve messages."
    )
    has_more: bool = Field(description="Whether additional conversations exist after this page.")
    limit: int = Field(ge=1, le=100, description="Requested maximum page size.")
    offset: int = Field(ge=0, description="Number of conversations skipped.")


class WebSearchAction(BaseModel):
    type: Literal["search", "open_page", "find_in_page", "other"]
    query: str | None = None
    queries: list[str] | None = None
    url: str | None = None
    pattern: str | None = None


class WebSearchItem(BaseModel):
    id: str = Field(description="ID linking the start, updates and completion of an operation.")
    type: Literal["web_search"]
    query: str | None = Field(
        default=None,
        description="Query, when provided by the CLI. It may be empty when the operation starts.",
    )
    action: WebSearchAction | None = Field(
        default=None,
        description="Known action and details; other may mean that details are not available yet.",
    )


class TurnStartedEvent(BaseModel):
    type: Literal["turn.started"] = Field(description="Codex starts processing the turn.")


class PythonExecutionItem(BaseModel):
    id: str
    type: Literal["python_execution"]
    status: Literal["in_progress", "completed", "failed"]
    code: str | None = Field(default=None, description="Executed Python source, supplied on start.")
    stdout: str | None = None
    stderr: str | None = None
    stdout_truncated: bool | None = None
    stderr_truncated: bool | None = None
    duration_ms: int | None = None
    exit_code: int | None = None
    error: str | None = None
    artifacts: list[Artifact] | None = None


class McpToolCallItem(BaseModel):
    id: str
    type: Literal["mcp_tool_call"]
    mcp_id: UUID = Field(description="Public catalog ID selected for this turn.")
    server_name: str
    tool: str
    status: Literal["in_progress", "completed", "failed"]


class ToolActivityEvent(BaseModel):
    type: Literal["item.started", "item.updated", "item.completed"] = Field(
        description=(
            "Start, update or completion of a tool operation. Public MCPs emit start and end."
        )
    )
    item: Annotated[
        WebSearchItem | PythonExecutionItem | McpToolCallItem, Field(discriminator="type")
    ]


class MessageDelta(BaseModel):
    role: Literal["assistant"] | None = None
    content: str | None = None


class ChunkChoice(BaseModel):
    index: Literal[0]
    delta: MessageDelta
    finish_reason: Literal["stop"] | None = None


class CompletionChunk(BaseModel):
    """JSON carried in each SSE data: frame, except [DONE] and errors."""

    id: str
    object: Literal["chat.completion.chunk"]
    created: int
    artifacts: list[Artifact] | None = Field(
        default=None,
        description=(
            "Custom extension: generated file references; omitted when empty. "
            "On SSE, included in the final stop chunk even without activity "
            "events."
        ),
    )
    model: str = Field(description="Resolved real Codex model ID, not the codex alias.")
    conversation_id: UUID
    choices: list[ChunkChoice] = Field(
        description="One choice for text or completion; an empty list for activity or usage chunks."
    )
    codex_event: (
        Annotated[TurnStartedEvent | ToolActivityEvent, Field(discriminator="type")] | None
    ) = Field(
        default=None,
        description=(
            "Custom extension, not an OpenAI standard field. Only present when "
            "stream_options.include_events=true is requested. Not tool_calls or internal reasoning."
        ),
    )
    usage: Usage | None = Field(
        default=None,
        description="With include_usage=true: null during the turn, then a final usage chunk.",
    )


class ErrorDetail(BaseModel):
    message: str
    type: Literal["invalid_request_error", "server_error"]
    param: str | None = None
    code: str | None = None


class ErrorResponse(BaseModel):
    error: ErrorDetail


COMMON = {
    "id": "chatcmpl-example",
    "created": 1796070000,
    "model": "gpt-6.2-sol",
    "conversation_id": "5d62df80-efc9-47fd-a1d4-6dd1bdad4ef8",
}
COMPLETE_EXAMPLE = {
    **COMMON,
    "object": "chat.completion",
    "choices": [
        {"index": 0, "message": {"role": "assistant", "content": "Hello."}, "finish_reason": "stop"}
    ],
    "usage": {"prompt_tokens": 30, "completion_tokens": 5, "total_tokens": 35},
}


MODEL_EXAMPLE = {
    "id": "codex",
    "object": "model",
    "created": 0,
    "owned_by": "codex-devbox-api",
}
CONVERSATION_EXAMPLE = {
    "id": COMMON["conversation_id"],
    "object": "conversation",
    "created": COMMON["created"],
    "updated": COMMON["created"],
    "model": "gpt-6.2-sol",
    "last_turn_incomplete": False,
    "title": "Hello.",
}
CONVERSATION_DETAIL_EXAMPLE = {
    **CONVERSATION_EXAMPLE,
    "messages": [
        {"role": "user", "content": "Hello.", "created": COMMON["created"]},
        {"role": "assistant", "content": "How can I help?", "created": COMMON["created"]},
    ],
}


def json_responses(
    model: type[BaseModel], example: dict, *, storage: bool = False, not_found: bool = False
) -> dict:
    responses = {
        200: {
            "model": model,
            "description": "Successful JSON response.",
            "content": {"application/json": {"example": example}},
        }
    }
    for status, description in {
        400: "Invalid request parameters; validation failures use HTTP 400, not 422.",
        "4XX": "Other client errors using the OpenAI-shaped error object.",
    }.items():
        responses[status] = {"model": ErrorResponse, "description": description}
    if storage:
        responses[503] = {
            "model": ErrorResponse,
            "description": "Conversation storage unavailable.",
        }
    if not_found:
        responses[404] = {"model": ErrorResponse, "description": "Conversation not found."}
    return responses


GET_RESPONSES = {
    "health": json_responses(HealthResponse, {"status": "ok"}),
    "models": json_responses(
        ModelListResponse,
        {"object": "list", "data": [MODEL_EXAMPLE, {**MODEL_EXAMPLE, "id": "gpt-6.2-sol"}]},
    ),
    "model": json_responses(ModelResponse, MODEL_EXAMPLE),
    "conversations": json_responses(
        ConversationListResponse,
        {
            "object": "list",
            "data": [CONVERSATION_EXAMPLE],
            "has_more": False,
            "limit": 20,
            "offset": 0,
        },
        storage=True,
    ),
    "conversation": json_responses(
        ConversationResponse, CONVERSATION_DETAIL_EXAMPLE, storage=True, not_found=True
    ),
}


def example_chunk(delta: dict, finish: str | None = None) -> dict:
    return {
        **COMMON,
        "object": "chat.completion.chunk",
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }


def activity_chunk(event: dict) -> dict:
    return {**COMMON, "object": "chat.completion.chunk", "choices": [], "codex_event": event}


def sse(*values: dict, include_usage: bool = False) -> str:
    frames = []
    for value in values:
        if include_usage and "usage" not in value and "error" not in value:
            value = {**value, "usage": None}
        frames.append("data: " + json.dumps(value, ensure_ascii=False) + "\n\n")
    return "".join(frames) + "data: [DONE]\n\n"


INITIAL_CHUNK = example_chunk({"role": "assistant", "content": ""})
FINISH_CHUNK = example_chunk({}, "stop")
SSE_EXAMPLES = {
    "text": {
        "summary": "Text streaming without custom events",
        "value": sse(INITIAL_CHUNK, example_chunk({"content": "Hello."}), FINISH_CHUNK),
    },
    "web_activity": {
        "summary": "Web activity: empty initial query, update and completion metadata",
        "value": sse(
            INITIAL_CHUNK,
            activity_chunk({"type": "turn.started"}),
            activity_chunk(
                {
                    "type": "item.started",
                    "item": {
                        "id": "search-1",
                        "type": "web_search",
                        "query": "",
                        "action": {"type": "other"},
                    },
                }
            ),
            activity_chunk(
                {
                    "type": "item.updated",
                    "item": {
                        "id": "search-1",
                        "type": "web_search",
                        "query": "FastAPI release notes",
                        "action": {"type": "search", "queries": ["FastAPI release notes"]},
                    },
                }
            ),
            activity_chunk(
                {
                    "type": "item.completed",
                    "item": {
                        "id": "search-1",
                        "type": "web_search",
                        "query": "FastAPI release notes",
                        "action": {"type": "search", "queries": ["FastAPI release notes"]},
                    },
                }
            ),
            example_chunk({"content": "Here is a summary of the release notes."}),
            FINISH_CHUNK,
            {
                **COMMON,
                "object": "chat.completion.chunk",
                "choices": [],
                "usage": {"prompt_tokens": 30, "completion_tokens": 5, "total_tokens": 35},
            },
            include_usage=True,
        ),
    },
    "failure": {
        "summary": "Failure after SSE starts: HTTP 200, error and [DONE], without success",
        "value": sse(
            INITIAL_CHUNK,
            {
                "error": {
                    "message": "Codex request timed out",
                    "type": "server_error",
                    "param": None,
                    "code": "codex_timeout",
                }
            },
        ),
    },
}

PYTHON_ARTIFACT_EXAMPLE = {
    "id": "file-example",
    "object": "conversation.file",
    "name": "answer.txt",
    "media_type": "text/plain",
    "size": 2,
    "created": COMMON["created"],
    "expires_at": COMMON["created"] + 86400,
    "url": "/v1/conversations/" + COMMON["conversation_id"] + "/files/file-example/content",
}
SSE_EXAMPLES["python_execution"] = {
    "summary": "Python source, execution result and generated artifact (custom extensions)",
    "value": "".join(
        "data: " + json.dumps({**COMMON, "object": "chat.completion.chunk", **frame}) + "\n\n"
        for frame in [
            {
                "choices": [],
                "codex_event": {
                    "type": "item.started",
                    "item": {
                        "id": "py-example",
                        "type": "python_execution",
                        "status": "in_progress",
                        "code": "print(6 * 7)\nopen('/work/out/answer.txt', 'w').write('42')",
                    },
                },
            },
            {
                "choices": [],
                "codex_event": {
                    "type": "item.completed",
                    "item": {
                        "id": "py-example",
                        "type": "python_execution",
                        "status": "completed",
                        "stdout": "42\n",
                        "stderr": "",
                        "stdout_truncated": False,
                        "stderr_truncated": False,
                        "duration_ms": 100,
                        "exit_code": 0,
                        "artifacts": [PYTHON_ARTIFACT_EXAMPLE],
                    },
                },
            },
            {
                "choices": [
                    {"index": 0, "delta": {"content": "The result is 42."}, "finish_reason": None}
                ]
            },
            {
                "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                "artifacts": [PYTHON_ARTIFACT_EXAMPLE],
            },
        ]
    )
    + "data: [DONE]\n\n",
}

MCP_EVENT_ITEM = {
    "id": "mcp-call-1",
    "type": "mcp_tool_call",
    "mcp_id": "5b2ae29a-be54-4510-9e45-0711d4b0d7b6",
    "server_name": "Microsoft Learn",
    "tool": "microsoft_docs_search",
}
SSE_EXAMPLES["public_mcp_activity"] = {
    "summary": "Public MCP tool starts and completes",
    "value": sse(
        INITIAL_CHUNK,
        activity_chunk(
            {"type": "item.started", "item": {**MCP_EVENT_ITEM, "status": "in_progress"}}
        ),
        activity_chunk(
            {"type": "item.completed", "item": {**MCP_EVENT_ITEM, "status": "completed"}}
        ),
        example_chunk({"content": "Here is the relevant documentation."}),
        FINISH_CHUNK,
    ),
}

CHAT_REQUEST_EXAMPLES = {
    "complete": {
        "summary": "Complete response",
        "value": {
            "model": "gpt-6.2-sol",
            "messages": [{"role": "user", "content": "What is tmux?"}],
        },
    },
    "public_mcp": {
        "summary": "Select an approved public MCP for this turn",
        "value": {
            "model": "codex",
            "mcp_ids": ["5b2ae29a-be54-4510-9e45-0711d4b0d7b6"],
            "messages": [{"role": "user", "content": "Look up .NET BackgroundService."}],
        },
    },
    "web_activity": {
        "summary": "Streaming with web activity and token usage",
        "value": {
            "model": "codex",
            "stream": True,
            "stream_options": {"include_events": True, "include_usage": True},
            "messages": [
                {
                    "role": "user",
                    "content": "Search for the latest FastAPI updates and cite your sources.",
                }
            ],
        },
    },
    "system_prompt": {
        "summary": "Start a conversation with a stored system prompt",
        "value": {
            "model": "codex",
            "messages": [{"role": "user", "content": "How do I reset my password?"}],
            "prompt_id": "5b2ae29a-be54-4510-9e45-0711d4b0d7b6",
            "prompt_parameters": {"language": "English"},
        },
    },
    "resume": {
        "summary": "Continue a conversation using exec",
        "value": {
            "model": "codex",
            "codex_backend": "exec",
            "conversation_id": COMMON["conversation_id"],
            "messages": [{"role": "user", "content": "Expand on your previous response."}],
        },
    },
}

CHAT_DESCRIPTION = """
Text chat supporting a subset of OpenAI Chat Completions, without HTTP authentication.

- **stream=false** (default): a JSON `CompletionResponse`.
- **stream=true**: `text/event-stream`, with `data: <JSON>` frames and `data: [DONE]` at the end.
  Each JSON frame is described by **CompletionChunk**, in the Schemas section below.
  Text may arrive as a single block at the end; token-by-token delivery is not guaranteed.
- **stream_options.include_events=true**: adds the custom **codex_event** extension.
  It is not a standard OpenAI field or `tool_calls`. These chunks contain `choices: []`.
- **stream_options.include_usage=true**: adds a final usage chunk with `choices: []`;
  preceding chunks contain `usage: null`. Both options require `stream=true`.
- **conversation_id** is another custom extension: omit it to create a conversation;
  provide an existing ID with only new messages to continue. Also returned in `X-Conversation-ID`.
- **prompt_id** optionally prepends the active Markdown prompt as a system message on the
  initial request. Omit it to send only the supplied messages. With **prompt_parameters**,
  provide a text value for every distinct `{{name}}` in the active version. Extra or missing
  values and prompt selection on continuations return HTTP 400. An unknown prompt ID returns
  HTTP 404. The rendered message is recorded in history when the turn succeeds.
- **codex_backend** selects the backend for this request. **app-server** is the default.
  Use **exec** to select the command-line adapter for any turn, including a continuation.
  Invalid values return HTTP 400 before the conversation is created or SSE begins.

### codex_event types

| type | Meaning |
| --- | --- |
| turn.started | Codex has started processing the turn. |
| item.started | A web_search operation starts; query may be empty and action may be other. |
| item.updated | Updated operation details, if emitted by the CLI. |
| item.completed | The operation ends; includes metadata, not raw search results. |

Correlate an operation's events using `item.id`. `item.action.type` can be
`search`, `open_page`, `find_in_page` or `other`; it may include `query`, `queries`, `url` or
`pattern`. Reasoning, raw results, headers and other tools are not exposed.
The assistant's written response arrives in `choices[0].delta.content`.

Events depend on the CLI version and whether the model uses web search.
`include_events` exposes activity; it does not force searches or invent missing phases.
The model can use the tools enabled for the turn. Pass approved public MCP IDs
from `GET /v1/mcps` in `mcp_ids` to make their tools available through App Server.
With events enabled, public MCP calls emit `item.started` and `item.completed` with
`item.type=mcp_tool_call`, a call ID, public catalog ID, server name, tool and status.
Arguments, results and error details are excluded. Client-defined `tools` are unsupported.

### Errors and display

Validation returns **400**, not 422. After SSE starts, a failure is sent as
`data: {"error": ...}` followed by `[DONE]`, retaining HTTP 200 and without `finish_reason: "stop"`.
Earlier events or text fragments do not, on their own, confirm a successful turn.

Swagger documents frames with examples, but Try it out may display the buffered response body.
Use `curl --no-buffer` or an SSE client to observe progressive delivery. The OpenAI SDK exposes
the extension through `(chunk.model_extra or {}).get("codex_event")`.
"""

GET_RESPONSES["models"][503] = {
    "model": ErrorResponse,
    "description": "Complete visible catalog unavailable (model_catalog_unavailable).",
}
GET_RESPONSES["model"].update(
    {
        404: {
            "model": ErrorResponse,
            "description": "Unknown model (model_not_found, param model).",
        },
        503: {"model": ErrorResponse, "description": "Catalog or configured default unavailable."},
    }
)
CHAT_DESCRIPTION += """

When enabled by the administrator, run_python executes offline Python in an isolated
Linux sandbox. With include_events=true, python_execution items expose source code
on item.started and bounded stdout, stderr, status, duration and artifact references
on item.completed. Console output is delivered when execution ends, not token by token.
Generated files are also returned in the custom artifacts field of JSON responses and
final stop chunks, independently of include_events. These are server-executed tools,
not client tool_calls. Conversation file routes are custom and not OpenAI Files API.
"""
CHAT_DESCRIPTION += """

Model selection: an explicit visible ID overrides CODEX_DEVBOX_MODEL, then the Codex
configured model, then the catalog default. Omitted model and codex use that default
chain. Catalog metadata is cached for 60 seconds; unknown IDs trigger one refresh.
Selection is validated before creating a conversation or opening SSE: unknown IDs
return HTTP 404 (model_not_found, param model), unavailable defaults return HTTP 503
(default_model_unavailable), and inaccessible/invalid catalogs return HTTP 503
(model_catalog_unavailable). Responses and chunks contain the resolved real model ID.
"""

CHAT_RESPONSES = {
    200: {
        "model": CompletionResponse,
        "description": "Complete JSON or SSE; see CompletionChunk for SSE data frames.",
        "headers": {
            "X-Conversation-ID": {
                "description": "Stable public conversation ID (custom extension).",
                "schema": {"type": "string", "format": "uuid"},
            }
        },
        "content": {
            "application/json": {"example": COMPLETE_EXAMPLE},
            "text/event-stream": {
                "schema": {
                    "type": "string",
                    "description": "Frames containing data: <JSON>, followed by [DONE].",
                },
                "examples": SSE_EXAMPLES,
                "x-sse-data-schema": {"$ref": "#/components/schemas/CompletionChunk"},
            },
        },
    },
    **{
        code: {"model": ErrorResponse, "description": description}
        for code, description in {
            400: (
                "Invalid fields, unsupported options, stream_options without stream=true, "
                "or mcp_ids with the exec backend."
            ),
            404: (
                "Conversation, model or approved MCP server not found; "
                "unknown model IDs use code model_not_found and param model."
            ),
            499: "Client disconnected before a non-streaming response completed.",
            500: "Internal error during generation.",
            502: "CLI failure: executable, authentication, model, provider or invalid events.",
            503: "Storage, model catalog, default or Python infrastructure unavailable.",
            504: "Timeout before sending a non-streaming response.",
            "4XX": "Other OpenAI-shaped client errors; validation failures use HTTP 400.",
        }.items()
    },
}


def document_stream_schema(app: FastAPI) -> None:
    """Register the JSON inside SSE without pretending the wire format is JSON."""
    original_openapi = app.openapi

    def openapi():
        if app.openapi_schema is None:
            schema = original_openapi()
            components = schema.setdefault("components", {}).setdefault("schemas", {})
            chunk = CompletionChunk.model_json_schema(ref_template="#/components/schemas/{model}")
            components.update(chunk.pop("$defs", {}))
            components["CompletionChunk"] = chunk
            app.openapi_schema = schema
        return app.openapi_schema

    app.openapi = openapi
