import asyncio
import json
import logging
import sqlite3
from collections.abc import Awaitable
from contextlib import aclosing, asynccontextmanager, suppress
from time import monotonic, time
from typing import Annotated
from uuid import UUID, uuid4

import anyio
from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from api.catalog import ModelCatalog, ModelSelectionError
from api.codex_common import Activity, CodexError, Result, Text
from api.config import Settings
from api.documentation import (
    CHAT_DESCRIPTION,
    CHAT_REQUEST_EXAMPLES,
    CHAT_RESPONSES,
    GET_RESPONSES,
    document_stream_schema,
)
from api.file_routes import register_files
from api.files import FileError, Files
from api.mcp_routes import McpError, McpStore, register_mcps
from api.prompt_routes import register_prompts
from api.prompt_store import PromptError, PromptStore
from api.python_sandbox import Sandbox, SandboxError
from api.python_tools import PythonTools
from api.schemas import CompletionRequest, ModelID
from api.service import ChatService
from api.storage import ConversationNotFound, Storage

logger = logging.getLogger(__name__)


def error_body(status: int, message: str, code: str | None = None) -> dict:
    return {
        "error": {
            "message": message,
            "type": "server_error" if status >= 500 else "invalid_request_error",
            "param": None,
            "code": code,
        }
    }


def classify(exc: Exception) -> tuple[int, str, str]:
    if isinstance(exc, SandboxError):
        return 503, "Python infrastructure unavailable", "python_unavailable"
    if isinstance(exc, TimeoutError):
        return 504, "Codex request timed out", "codex_timeout"
    if isinstance(exc, CodexError):
        return 502, str(exc), "codex_error"
    if isinstance(exc, sqlite3.Error):
        return 503, "Conversation storage unavailable", "storage_error"
    if isinstance(exc, ConversationNotFound):
        return 404, "Conversation not found", "conversation_not_found"
    return 500, "Internal server error", "internal_error"


async def until_disconnect[T](request: Request, operation: Awaitable[T]) -> T:
    async def watch():
        while not await request.is_disconnected():  # noqa: ASYNC110 — ASGI polling
            await asyncio.sleep(0.1)

    task = asyncio.create_task(operation)
    watcher = asyncio.create_task(watch())
    try:
        await asyncio.wait((task, watcher), return_when=asyncio.FIRST_COMPLETED)
        if watcher.done() and not task.done():
            raise HTTPException(499, "Client disconnected")
        return await task
    finally:
        for pending in (task, watcher):
            if not pending.done():
                pending.cancel()
        for pending in (task, watcher):
            with suppress(asyncio.CancelledError, Exception):
                await pending


class ChatStreamingResponse(StreamingResponse):
    """Listen for disconnects even while Codex is silent, for every ASGI version."""

    async def __call__(self, scope, receive, send):
        async with anyio.create_task_group() as group:

            async def stream():
                try:
                    await self.stream_response(send)
                finally:
                    # A send failure may leave the iterator suspended at yield.
                    # Close it explicitly so its Codex subprocess cannot outlive HTTP.
                    with anyio.CancelScope(shield=True):
                        await self.body_iterator.aclose()
                    group.cancel_scope.cancel()

            group.start_soon(stream)
            await self.listen_for_disconnect(receive)
            group.cancel_scope.cancel()
        if self.background is not None:
            await self.background()


def model_entry(model: str) -> dict:
    return {"id": model, "object": "model", "created": 0, "owned_by": "codex-devbox-api"}


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    settings.workspace.mkdir(parents=True, exist_ok=True, mode=0o700)
    storage = Storage(settings.database)
    files = Files(storage, settings.public_base_url)
    mcps = McpStore(settings.data_dir / "mcps.sqlite3")
    prompts = PromptStore(settings.data_dir / "prompt-projects")
    python = PythonTools(files, Sandbox(settings)) if settings.python_enabled else None
    service = ChatService(settings, storage, python=python)

    @asynccontextmanager
    async def lifespan(app):
        files.cleanup(recover=True)
        if python:
            python.recover()
            await python.sandbox.check()

        async def cleanup():
            while True:
                await asyncio.sleep(60)
                files.cleanup()

        task = asyncio.create_task(cleanup())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    app = FastAPI(
        lifespan=lifespan,
        title="codex-devbox-api",
        version="0.1.0",
        description=(
            "Personal chat API backed by Codex CLI. Only MCP administration requires a key. "
            "Text Chat Completions with JSON and SSE. conversation_id, codex_backend, "
            "stream_options.include_events and codex_event are custom extensions. "
            "See POST /v1/chat/completions for schemas, events and examples."
        ),
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-MCP-Admin-Key"],
        allow_credentials=False,
    )
    catalog = ModelCatalog(settings)
    app.state.catalog = catalog
    app.state.storage = storage
    app.state.service = service
    app.state.files = files
    app.state.python = python
    register_files(app, storage, files, catalog, settings, until_disconnect)

    register_prompts(app, prompts)
    register_mcps(
        app, mcps, settings.mcp_admin_key.get_secret_value() if settings.mcp_admin_key else None
    )

    @app.exception_handler(McpError)
    async def mcp_error(request: Request, exc: McpError):
        body = error_body(exc.status, str(exc), exc.code)
        body["error"]["param"] = exc.param
        return JSONResponse(body, status_code=exc.status)

    @app.exception_handler(PromptError)
    async def prompt_error(request: Request, exc: PromptError):
        body = error_body(exc.status, str(exc), exc.code)
        body["error"]["param"] = exc.param
        return JSONResponse(body, status_code=exc.status)

    @app.exception_handler(FileError)
    async def file_error(request: Request, exc: FileError):
        return JSONResponse(error_body(exc.status, str(exc), exc.code), status_code=exc.status)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        return JSONResponse(
            error_body(exc.status_code, str(exc.detail)),
            status_code=exc.status_code,
            headers=exc.headers,
        )

    @app.exception_handler(ModelSelectionError)
    async def model_error(request: Request, exc: ModelSelectionError):
        body = error_body(exc.status, str(exc), exc.code)
        body["error"]["param"] = exc.param
        return JSONResponse(body, status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # Do not echo validation input: it can contain prompts or secrets.
        fields = ", ".join(sorted({".".join(map(str, e["loc"])) for e in exc.errors()}))
        return JSONResponse(
            error_body(400, f"Invalid or unsupported fields: {fields}", "invalid_request"),
            status_code=400,
        )

    @app.exception_handler(sqlite3.Error)
    @app.exception_handler(ConversationNotFound)
    async def storage_error(request: Request, exc: Exception):
        status, message, code = classify(exc)
        return JSONResponse(error_body(status, message, code), status_code=status)

    @app.get(
        "/health",
        response_model=None,
        responses=GET_RESPONSES["health"],
        summary="Check API liveness",
        description="Returns an object with status=ok. Does not call Codex or verify its login.",
    )
    async def health():
        return {"status": "ok"}

    @app.get(
        "/v1/models",
        response_model=None,
        responses=GET_RESPONSES["models"],
        summary="List visible Codex models",
        description=(
            "Returns the codex alias and all visible Codex models, without duplicates. "
            "Metadata is fetched through Codex app-server and cached for 60 seconds; "
            "no model response is generated. Catalog failures return HTTP 503."
        ),
    )
    async def models(request: Request):
        snapshot = await until_disconnect(request, catalog.get())
        ids = dict.fromkeys(("codex", *snapshot.models))
        return {"object": "list", "data": [model_entry(model) for model in ids]}

    @app.get(
        "/v1/models/{model}",
        response_model=None,
        responses=GET_RESPONSES["model"],
        summary="Describe a model ID",
        description=(
            "Validates the visible Codex catalog. Unknown IDs return HTTP 404 "
            "with code model_not_found and param model. The codex alias resolves "
            "the configured default; unavailable defaults return HTTP 503."
        ),
    )
    async def model_detail(model: ModelID, request: Request):
        await until_disconnect(request, catalog.resolve(model))
        return model_entry(model)

    @app.get(
        "/v1/conversations",
        response_model=None,
        responses=GET_RESPONSES["conversations"],
        summary="List conversations",
        description=(
            "Returns a paginated JSON object with data, has_more, limit and offset. "
            "Each summary includes a title derived from confirmed history, or null. "
            "Retrieve its detail to read messages. "
            "Ordered by creation time, newest first. Does not call the model."
        ),
    )
    async def conversations(
        limit: Annotated[
            int, Query(ge=1, le=100, description="Maximum conversations per page.")
        ] = 20,
        offset: Annotated[int, Query(ge=0, description="Number of conversations to skip.")] = 0,
    ):
        return await storage.list_conversations(limit, offset)

    @app.get(
        "/v1/conversations/{conversation_id}",
        response_model=None,
        responses=GET_RESPONSES["conversation"],
        summary="Retrieve a conversation",
        description=(
            "Returns conversation metadata and confirmed messages in order. "
            "The internal Codex thread ID is not exposed. An unknown ID returns HTTP 404."
        ),
    )
    async def conversation(conversation_id: UUID):
        return storage.public(await storage.get(str(conversation_id)))

    @app.post(
        "/v1/chat/completions",
        response_model=None,
        summary="Text chat and SSE streaming",
        description=CHAT_DESCRIPTION,
        responses=CHAT_RESPONSES,
    )
    async def completions(
        body: Annotated[CompletionRequest, Body(openapi_examples=CHAT_REQUEST_EXAMPLES)],
        request: Request,
    ):
        if body.stream_options is not None and not body.stream:
            raise HTTPException(400, "stream_options requires stream=true")
        if body.prompt_id is not None or body.prompt_parameters is not None:
            body = await until_disconnect(request, run_in_threadpool(prompts.expand, body))
        if body.mcp_ids and body.codex_backend != "app-server":
            raise McpError(
                400, "mcp_backend_unsupported", "MCP servers require app-server", "mcp_ids"
            )
        selected_mcps = await run_in_threadpool(mcps.selected, body.mcp_ids)
        selected_model = await until_disconnect(request, catalog.resolve(body.model))
        body = body.model_copy(update={"model": selected_model})
        conversation_id = str(body.conversation_id or uuid4())
        if body.conversation_id:
            await storage.get(conversation_id)
        else:
            await storage.create(conversation_id, body.model)
        completion_id = "chatcmpl-" + uuid4().hex
        created = int(time())
        headers = {"X-Conversation-ID": conversation_id}
        common = {
            "id": completion_id,
            "created": created,
            "model": body.model,
            "conversation_id": conversation_id,
        }
        started = monotonic()

        def log(outcome: str):
            logger.info(
                "chat_turn outcome=%s elapsed_ms=%d", outcome, round((monotonic() - started) * 1000)
            )

        if not body.stream:

            async def collect():
                async with aclosing(service.run(body, conversation_id, selected_mcps)) as events:
                    async for event in events:
                        if isinstance(event, Result):
                            return event
                raise CodexError("Codex returned no result")

            try:
                result = await until_disconnect(request, collect())
            except HTTPException:
                log("disconnected")
                raise
            except asyncio.CancelledError:
                log("cancelled")
                raise
            except Exception as exc:
                status, message, code = classify(exc)
                log(code)
                return JSONResponse(
                    error_body(status, message, code), status_code=status, headers=headers
                )
            log("success")
            response = {
                **common,
                "object": "chat.completion",
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": result.text},
                        "finish_reason": "stop",
                    },
                ],
            }
            if result.artifacts:
                response["artifacts"] = result.artifacts
            if result.usage is not None:
                response["usage"] = result.usage
            return JSONResponse(response, headers=headers)

        def chunk(
            delta: dict, finish_reason: str | None = None, artifacts: list | None = None
        ) -> str:
            value = {
                **common,
                "object": "chat.completion.chunk",
                "choices": [{"index": 0, "delta": delta, "finish_reason": finish_reason}],
            }
            if artifacts:
                value["artifacts"] = artifacts
            if body.stream_options and body.stream_options.include_usage:
                value["usage"] = None
            return "data: " + json.dumps(value, ensure_ascii=False) + "\n\n"

        async def generate():
            try:
                yield chunk({"role": "assistant", "content": ""})
                async with aclosing(service.run(body, conversation_id, selected_mcps)) as events:
                    async for event in events:
                        if isinstance(event, Text):
                            yield chunk({"content": event.content})
                        elif isinstance(event, Activity):
                            if body.stream_options and body.stream_options.include_events:
                                value = {
                                    **common,
                                    "object": "chat.completion.chunk",
                                    "choices": [],
                                    "codex_event": event.event,
                                }
                                if body.stream_options.include_usage:
                                    value["usage"] = None
                                yield "data: " + json.dumps(value, ensure_ascii=False) + "\n\n"
                        elif isinstance(event, Result):
                            yield chunk({}, "stop", event.artifacts)
                            if body.stream_options and body.stream_options.include_usage:
                                value = {
                                    **common,
                                    "object": "chat.completion.chunk",
                                    "choices": [],
                                    "usage": event.usage,
                                }
                                yield "data: " + json.dumps(value) + "\n\n"
                log("success")
                yield "data: [DONE]\n\n"
            except asyncio.CancelledError:
                log("cancelled")
                raise
            except Exception as exc:
                status, message, code = classify(exc)
                log(code)
                yield "data: " + json.dumps(error_body(status, message, code)) + "\n\n"
                yield "data: [DONE]\n\n"

        return ChatStreamingResponse(
            generate(),
            media_type="text/event-stream",
            headers={
                **headers,
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    document_stream_schema(app)
    return app
