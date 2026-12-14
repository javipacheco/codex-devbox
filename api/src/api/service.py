import asyncio
import json
from collections.abc import AsyncGenerator
from contextlib import aclosing, asynccontextmanager, suppress
from dataclasses import replace
from time import time
from typing import TYPE_CHECKING

from api.app_server import AppServerRunner
from api.codex import CodexRunner
from api.codex_common import Activity, Result, Text
from api.config import Settings
from api.python_sandbox import SandboxError
from api.python_tools import PythonTools
from api.schemas import CompletionRequest, Message
from api.storage import Storage

if TYPE_CHECKING:
    from api.mcp_routes import McpEntry


class ConversationLocks:
    def __init__(self):
        self.entries: dict[str, tuple[asyncio.Lock, int]] = {}

    @asynccontextmanager
    async def hold(self, key: str):
        lock, users = self.entries.get(key, (asyncio.Lock(), 0))
        self.entries[key] = (lock, users + 1)
        try:
            async with lock:
                yield
        finally:
            _, users = self.entries[key]
            if users == 1:
                del self.entries[key]
            else:
                self.entries[key] = (lock, users - 1)


class ChatService:
    def __init__(
        self,
        settings: Settings,
        storage: Storage,
        python: PythonTools | None = None,
    ):
        self.settings = settings
        self.storage = storage
        self.exec_runner = CodexRunner(settings)
        self.app_server_runner = AppServerRunner(settings)
        self.locks = ConversationLocks()
        self.python = python

    async def run(
        self, body: CompletionRequest, conversation_id: str, mcps: list["McpEntry"] | None = None
    ) -> AsyncGenerator[Text | Activity | Result]:
        async with asyncio.timeout(self.settings.timeout_seconds):
            async with self.locks.hold(conversation_id):
                row = await self.storage.get(conversation_id)
                # A pending turn may have modified Codex history even if HTTP/SQLite failed.
                thread_id = None if row["pending"] else row["thread_id"]
                messages = list(body.messages)
                if thread_id is None:
                    # Confirmed assistant output can exceed the HTTP input length limit.
                    messages = [
                        Message.model_construct(role=m["role"], content=m["content"])
                        for m in row["messages"]
                    ] + messages
                await self.storage.begin(conversation_id)
                async with aclosing(
                    self.events(messages, thread_id, body, conversation_id, mcps)
                ) as events:
                    async for event in events:
                        if isinstance(event, Result):
                            now = int(time())
                            history = [
                                *row["messages"],
                                *[{**m.model_dump(), "created": now} for m in body.messages],
                                {"role": "assistant", "content": event.text, "created": now},
                            ]
                            await self.storage.commit(
                                conversation_id, event.thread_id, body.model, history
                            )
                        yield event

    async def events(
        self,
        messages: list[Message],
        thread_id: str | None,
        body: CompletionRequest,
        conversation_id: str,
        mcps: list["McpEntry"] | None = None,
    ) -> AsyncGenerator[Text | Activity | Result]:
        def stream(**options):
            args = {
                "thread_id": thread_id,
                "model": body.model,
                "effort": body.reasoning_effort,
                **options,
            }
            if body.codex_backend == "app-server":
                return self.app_server_runner.stream(messages, mcps=mcps, **args)
            return self.exec_runner.stream(messages, **args)

        if self.python is None:
            async with aclosing(stream()) as events:
                async for event in events:
                    yield event
            return
        async with self.python.turn(conversation_id) as session:
            files = self.python.files.list(conversation_id)
            context = (
                "Available files: " + json.dumps(files) + ". Earlier file links may have expired. "
            )

            async def pump():
                try:
                    async with aclosing(
                        stream(
                            python_socket=session.socket_path,
                            python_context=context,
                        )
                    ) as events:
                        async for event in events:
                            await session.events.put(event)
                except Exception as exc:
                    await session.events.put(exc)
                finally:
                    await session.events.put(None)

            task = asyncio.create_task(pump())
            try:
                while True:
                    event = await session.events.get()
                    if event is None:
                        break
                    if isinstance(event, Exception):
                        raise event
                    if isinstance(event, Result):
                        if session.fatal:
                            raise SandboxError("Python execution infrastructure unavailable")
                        event = replace(event, artifacts=list(session.artifacts))
                    yield event
            finally:
                task.cancel()
                with suppress(asyncio.CancelledError):
                    await task
