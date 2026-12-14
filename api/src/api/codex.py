"""Codex exec adapter for a single chat turn."""

import asyncio
import json
from collections.abc import AsyncGenerator
from uuid import UUID

from api.codex_common import (
    MAX_OUTPUT_BYTES,
    Activity,
    CodexError,
    Result,
    Text,
    chat_prompt,
    codex_base_command,
    codex_environment,
    python_mcp_override,
    stop_process,
    usage_from_event,
    web_activity,
)
from api.config import Settings
from api.schemas import Message


class CodexRunner:
    def __init__(self, settings: Settings):
        self.settings = settings

    def command(
        self,
        thread_id: str | None,
        model: str | None,
        effort: str | None,
        python_socket: str | None = None,
    ) -> list[str]:
        args = codex_base_command(self.settings)
        if python_socket:
            args += ["-c", python_mcp_override(python_socket)]
        args += ["exec"]
        if thread_id:
            args += ["resume"]
        args += ["--ignore-user-config", "--ignore-rules", "--skip-git-repo-check", "--json"]
        if model:
            args += ["--model", model]
        if effort:
            args += ["-c", f"model_reasoning_effort={json.dumps(effort)}"]
        if thread_id:
            args += [str(UUID(thread_id))]
        return [*args, "-"]

    async def stream(
        self,
        messages: list[Message],
        *,
        thread_id: str | None,
        model: str | None,
        effort: str | None,
        python_socket: str | None = None,
        python_context: str = "",
    ) -> AsyncGenerator[Text | Activity | Result]:
        prompt = chat_prompt(
            messages,
            web_search=self.settings.web_search,
            python_enabled=python_socket is not None,
            python_context=python_context,
        )
        env = codex_environment()
        try:
            process = await asyncio.create_subprocess_exec(
                *self.command(thread_id, model, effort, python_socket),
                cwd=self.settings.workspace,
                env=env,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                start_new_session=True,
                limit=MAX_OUTPUT_BYTES,
            )
        except OSError:
            raise CodexError("Could not start Codex CLI; check the configured executable") from None
        try:
            assert process.stdin is not None and process.stdout is not None
            process.stdin.write(prompt.encode())
            await process.stdin.drain()
            process.stdin.close()
            actual_thread = thread_id
            completed = False
            usage = None
            items: dict[str, str] = {}
            total_bytes = 0
            while line := await process.stdout.readline():
                total_bytes += len(line)
                if total_bytes > MAX_OUTPUT_BYTES:
                    raise CodexError("Codex output exceeds the supported size")
                if not line.strip():
                    continue
                if completed:
                    raise CodexError("Unexpected events after Codex turn completion")
                event = json.loads(line)
                kind = event["type"]
                if kind == "thread.started":
                    actual_thread = str(UUID(event["thread_id"]))
                    if thread_id and actual_thread != thread_id:
                        raise CodexError("Codex resumed an unexpected conversation")
                elif kind == "turn.started":
                    yield Activity({"type": "turn.started"})
                elif kind in ("turn.failed", "error"):
                    raise CodexError(
                        "Codex request failed; check CLI login, model and account limits"
                    )
                elif kind in ("item.started", "item.updated", "item.completed"):
                    item = event["item"]
                    if item["type"] == "web_search":
                        yield web_activity(kind, item)
                    elif (
                        item["type"] == "mcp_tool_call"
                        and item.get("server") == "python"
                        and item.get("tool") == "run_python"
                        and item.get("error")
                    ):
                        # Only our bridge's transport/protocol failures abort the turn.
                        # User-code failures have a structured tool result instead.
                        raise CodexError("Python tool connection failed")
                    elif item["type"] == "agent_message" and kind != "item.started":
                        item_id = item["id"]
                        text = item["text"]
                        if not isinstance(item_id, str) or not isinstance(text, str):
                            raise CodexError("Invalid Codex message")
                        previous = items.get(item_id, "")
                        if not text.startswith(previous):
                            raise CodexError("Codex changed an already emitted message")
                        separator = "\n\n" if item_id not in items and items else ""
                        items[item_id] = text
                        delta = separator + text[len(previous) :]
                        if delta:
                            yield Text(delta)
                elif kind == "turn.completed":
                    completed = True
                    usage = usage_from_event(event.get("usage"))
            await process.wait()
            answer = "\n\n".join(items.values())
            if process.returncode or not completed or not actual_thread or not answer.strip():
                raise CodexError("Codex did not complete the response successfully")
            yield Result(answer, actual_thread, usage)
        except (ValueError, KeyError, TypeError, AttributeError, OSError):
            raise CodexError("Invalid or interrupted Codex event stream") from None
        finally:
            await stop_process(process)
