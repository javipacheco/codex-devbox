"""One private Codex App Server process per chat turn."""

import asyncio
import json
import sys
from collections.abc import AsyncGenerator
from contextlib import suppress
from typing import TYPE_CHECKING
from uuid import UUID

import anyio

from api.codex_common import (
    DISABLED_FEATURES,
    MAX_OUTPUT_BYTES,
    Activity,
    CodexError,
    Result,
    Text,
    chat_prompt,
    codex_base_command,
    codex_environment,
    mcp_override,
    python_mcp_server,
    stop_process,
    usage_from_event,
    web_activity,
)
from api.config import Settings
from api.schemas import Message

if TYPE_CHECKING:
    from api.mcp_routes import McpEntry

ITEM_EVENTS = {
    "item/started": "item.started",
    "item/updated": "item.updated",
    "item/completed": "item.completed",
}
WEB_ACTIONS = {"openPage": "open_page", "findInPage": "find_in_page"}
POLICY_ERROR = "Codex App Server could not enforce the required tool policy"


class AppServerConnection:
    def __init__(self, process: asyncio.subprocess.Process):
        assert process.stdin is not None and process.stdout is not None
        self.stdin = process.stdin
        self.stdout = process.stdout
        self.bytes_read = 0

    async def send(self, method: str, params: dict | None = None, *, request_id: int = 0):
        message: dict = {"method": method}
        if params is not None:
            message["params"] = params
        if request_id:
            message["id"] = request_id
        self.stdin.write((json.dumps(message) + "\n").encode())
        await self.stdin.drain()

    async def read(self) -> dict | None:
        while line := await self.stdout.readline():
            self.bytes_read += len(line)
            if self.bytes_read > MAX_OUTPUT_BYTES:
                raise CodexError("Codex output exceeds the supported size")
            if not line.strip():
                continue
            message = json.loads(line)
            if not isinstance(message, dict):
                raise ValueError("Invalid RPC message")
            if "method" in message and "id" in message:
                # The API never grants approvals or services server-initiated tool requests.
                raise CodexError(POLICY_ERROR)
            return message
        return None

    @staticmethod
    def result(message: dict, request_id: int) -> dict:
        if message.get("id") != request_id or "error" in message:
            raise CodexError("Codex App Server request failed")
        result = message["result"]
        if not isinstance(result, dict):
            raise ValueError("Invalid RPC result")
        return result

    async def request(self, request_id: int, method: str, params: dict) -> dict:
        await self.send(method, params, request_id=request_id)
        while (message := await self.read()) is not None:
            if "id" in message:
                return self.result(message, request_id)
        raise CodexError("Codex App Server closed the connection")


class AppServerTurn:
    def __init__(
        self,
        thread_id: str,
        *,
        web_allowed: bool,
        tools: dict[str, list[str]],
        public_mcps: dict[str, "McpEntry"],
    ):
        self.thread_id = thread_id
        self.web_allowed = web_allowed
        self.tools = tools
        self.public_mcps = public_mcps
        self.mcp_connection_failed = False
        self.turn_id: str | None = None
        self.started = False
        self.completed = False
        self.usage: dict | None = None
        self.items: dict[str, str] = {}
        self.final_items: set[str] = set()

    def identify(self, turn_id: str):
        if not isinstance(turn_id, str) or not turn_id:
            raise ValueError("Invalid turn ID")
        if self.turn_id is not None and turn_id != self.turn_id:
            raise CodexError("Unexpected Codex turn")
        self.turn_id = turn_id

    def append(self, item_id: str, delta: str) -> Text | None:
        if not isinstance(item_id, str) or not item_id or not isinstance(delta, str):
            raise ValueError("Invalid text delta")
        if not delta:
            return None
        if item_id in self.final_items or (
            item_id in self.items and item_id != next(reversed(self.items))
        ):
            raise CodexError("Unexpected Codex text delta")
        separator = "\n\n" if item_id not in self.items and self.items else ""
        self.items[item_id] = self.items.get(item_id, "") + delta
        return Text(separator + delta)

    def finish_item(self, item: dict) -> Text | None:
        item_id, text = item["id"], item["text"]
        if not isinstance(item_id, str) or not isinstance(text, str):
            raise ValueError("Invalid final text")
        previous = self.items.get(item_id, "")
        if not text.startswith(previous):
            raise CodexError("Codex changed an already emitted message")
        result = self.append(item_id, text[len(previous) :])
        self.final_items.add(item_id)
        return result

    def notification(self, message: dict) -> list[Text | Activity]:
        method = message["method"]
        if method not in (
            "turn/started",
            "turn/completed",
            "item/agentMessage/delta",
            "thread/tokenUsage/updated",
            "error",
            *ITEM_EVENTS,
        ):
            return []
        params = message["params"]
        if params["threadId"] != self.thread_id:
            raise CodexError("Unexpected Codex thread")
        if method == "thread/tokenUsage/updated" and (
            self.turn_id is None or params["turnId"] != self.turn_id
        ):
            # Resume can replay usage for the previous turn after returning the thread.
            # Usage notifications cannot establish the identity of the next turn.
            return []
        if method in ("turn/started", "turn/completed"):
            self.identify(params["turn"]["id"])
        else:
            self.identify(params["turnId"])

        if self.completed:
            raise CodexError("Unexpected events after Codex turn completion")
        event: Text | Activity | None = None
        if method == "turn/started":
            if self.started:
                raise CodexError("Codex started the turn more than once")
            self.started = True
            event = Activity({"type": "turn.started"})
        elif method == "turn/completed":
            turn = params["turn"]
            self.completed = True
            if turn["status"] != "completed":
                raise CodexError("Codex App Server did not complete the turn successfully")
            # Some versions include final items here as well as (or instead of) item/completed.
            events = []
            for item in turn.get("items", []):
                if item["type"] == "agentMessage":
                    delta = self.finish_item(item)
                    if delta:
                        events.append(delta)
            return events
        elif method == "item/agentMessage/delta":
            event = self.append(params["itemId"], params["delta"])
        elif method == "thread/tokenUsage/updated":
            total = params["tokenUsage"]["total"]
            self.usage = usage_from_event(
                {
                    "input_tokens": total["inputTokens"],
                    "output_tokens": total["outputTokens"],
                    "cached_input_tokens": total.get("cachedInputTokens"),
                }
            )
        elif method == "error":
            if params.get("willRetry") is not True:
                raise CodexError("Codex App Server turn failed")
        else:
            item = params["item"]
            kind = item["type"]
            if kind == "webSearch":
                if not self.web_allowed:
                    raise CodexError(POLICY_ERROR)
                action = item.get("action")
                if isinstance(action, dict):
                    name = action.get("type")
                    item = {**item, "action": {**action, "type": WEB_ACTIONS.get(name, name)}}
                event = web_activity(ITEM_EVENTS[method], item)
            elif kind == "mcpToolCall":
                event = self.mcp_activity(method, item)
            elif kind in (
                "commandExecution",
                "fileChange",
                "imageView",
                "dynamicToolCall",
                "collabToolCall",
                "collabAgentToolCall",
            ):
                raise CodexError(POLICY_ERROR)
            elif kind == "agentMessage" and method == "item/completed":
                event = self.finish_item(item)
        return [event] if event else []

    def mcp_activity(self, method: str, item: dict) -> Activity | None:
        server, tool = item.get("server"), item.get("tool")
        if not isinstance(server, str) or tool not in self.tools.get(server, ()):
            raise CodexError(POLICY_ERROR)
        if server == "python":
            if item.get("error"):
                raise CodexError("Python tool connection failed")
            return None

        self.mcp_connection_failed = bool(item.get("error"))
        if method not in ("item/started", "item/completed"):
            return None
        mcp = self.public_mcps[server]
        item_id = item["id"]
        if not isinstance(item_id, str) or not item_id:
            raise ValueError("Invalid MCP item ID")
        status = "in_progress"
        if method == "item/completed":
            failed = self.mcp_connection_failed or item.get("status") == "failed"
            status = "failed" if failed else "completed"
        return Activity(
            {
                "type": ITEM_EVENTS[method],
                "item": {
                    "type": "mcp_tool_call",
                    "id": item_id,
                    "mcp_id": str(mcp.id),
                    "server_name": mcp.name,
                    "tool": tool,
                    "status": status,
                },
            }
        )

    def final_result(self) -> Result:
        answer = "\n\n".join(self.items.values())
        if not self.started or not answer.strip() or self.items.keys() - self.final_items:
            raise CodexError("Codex App Server did not return a complete response")
        return Result(answer, self.thread_id, self.usage)


class AppServerRunner:
    def __init__(self, settings: Settings):
        self.settings = settings

    @staticmethod
    def mcp_servers(python_socket: str | None, mcps: dict[str, "McpEntry"]) -> dict[str, dict]:
        servers = {"python": python_mcp_server(python_socket)} if python_socket else {}
        for name, mcp in mcps.items():
            servers[name] = {
                "command": sys.executable,
                "args": ["-m", "api.remote_mcp", "bridge", mcp.url, *mcp.tools],
                "enabled_tools": mcp.tools,
                "required": True,
                "default_tools_approval_mode": "approve",
                "startup_timeout_sec": 12,
                "tool_timeout_sec": 30,
            }
        return servers

    def command(self, servers: dict[str, dict]) -> list[str]:
        args = codex_base_command(self.settings)
        args += ["-c", 'approval_policy="never"', "-c", 'model_provider="openai"']
        args += ["--disable", "remote_control", "--disable", "remote_plugin"]
        if servers:
            args += ["-c", mcp_override(servers)]
        return [*args, "app-server", "--listen", "stdio://", "--strict-config"]

    def verify_config(self, config: dict, expected: dict[str, dict]):
        features = config["features"]
        servers = config["mcp_servers"]
        if (
            config["approval_policy"] != "never"
            or config["sandbox_mode"] != "read-only"
            or config["web_search"] != self.settings.web_search
            or config["project_doc_max_bytes"] != 0
            or config["model_provider"] != "openai"
            or config.get("chatgpt_base_url", "https://chatgpt.com/backend-api/").rstrip("/")
            != "https://chatgpt.com/backend-api"
            or "openai" in (config.get("model_providers") or {})
            or not isinstance(servers, dict)
            or any(
                features[name] is not False
                for name in (*DISABLED_FEATURES, "remote_control", "remote_plugin")
            )
            or any(
                config.get(name)
                for name in (
                    "notify",
                    "tools",
                    "default_permissions",
                    "experimental_use_unified_exec_tool",
                    "model_instructions_file",
                    "openai_base_url",
                )
            )
            or set(servers) != set(expected)
        ):
            raise CodexError(POLICY_ERROR)
        for name, fields in expected.items():
            server = servers[name]
            if (
                any(server.get(key) != value for key, value in fields.items())
                or server.get("enabled", True) is not True
                or server.get("environment_id", "local") != "local"
                or any(
                    server.get(key)
                    for key in (
                        "env",
                        "env_vars",
                        "cwd",
                        "url",
                        "disabled_tools",
                        "tools",
                        "http_headers",
                        "env_http_headers",
                        "bearer_token_env_var",
                        "http_headers_helper",
                    )
                )
            ):
                raise CodexError(POLICY_ERROR)

    async def stream(
        self,
        messages: list[Message],
        *,
        thread_id: str | None,
        model: str,
        effort: str | None,
        python_socket: str | None = None,
        python_context: str = "",
        mcps: list["McpEntry"] | None = None,
    ) -> AsyncGenerator[Text | Activity | Result]:
        cwd = str(self.settings.workspace)
        public_mcps = {"mcp_" + mcp.id.hex: mcp for mcp in (mcps or ())}
        servers = self.mcp_servers(python_socket, public_mcps)
        try:
            process = await asyncio.create_subprocess_exec(
                *self.command(servers),
                cwd=cwd,
                env={
                    **codex_environment(),
                    "CODEX_INTERNAL_APP_SERVER_REMOTE_CONTROL_DISABLED": "1",
                },
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                start_new_session=True,
                limit=MAX_OUTPUT_BYTES,
            )
        except OSError:
            raise CodexError("Could not start Codex App Server") from None

        connection = AppServerConnection(process)
        turn = None
        try:
            await connection.request(
                1, "initialize", {"clientInfo": {"name": "codex-devbox-api", "version": "0.1.0"}}
            )
            await connection.send("initialized")
            config = await connection.request(
                2, "config/read", {"cwd": cwd, "includeLayers": False}
            )
            self.verify_config(config["config"], servers)
            params = {"cwd": cwd, "model": model, "approvalPolicy": "never", "sandbox": "read-only"}
            method = "thread/start"
            if thread_id:
                method = "thread/resume"
                params.update(threadId=str(UUID(thread_id)), excludeTurns=True)
            thread = await connection.request(3, method, params)
            actual_thread = str(UUID(thread["thread"]["id"]))
            if thread_id and actual_thread != thread_id:
                raise CodexError("Codex resumed an unexpected conversation")
            if (
                thread["approvalPolicy"] != "never"
                or thread["sandbox"]["type"] != "readOnly"
                or thread["sandbox"].get("networkAccess", False) is not False
                or thread["cwd"] != cwd
                or thread["modelProvider"] != "openai"
            ):
                raise CodexError(POLICY_ERROR)

            turn = AppServerTurn(
                actual_thread,
                web_allowed=self.settings.web_search != "disabled",
                tools={name: server["enabled_tools"] for name, server in servers.items()},
                public_mcps=public_mcps,
            )
            prompt = chat_prompt(
                messages,
                web_search=self.settings.web_search,
                python_enabled=python_socket is not None,
                python_context=python_context,
                public_mcp_enabled=bool(public_mcps),
            )
            params = {
                "threadId": actual_thread,
                "input": [{"type": "text", "text": prompt}],
                "model": model,
                "cwd": cwd,
                "approvalPolicy": "never",
                "sandboxPolicy": {"type": "readOnly"},
            }
            if effort is not None:
                params["effort"] = effort
            await connection.send("turn/start", params, request_id=4)
            acknowledged = False
            while (message := await connection.read()) is not None:
                if "id" in message:
                    if acknowledged:
                        raise ValueError("Unexpected RPC response")
                    response = connection.result(message, 4)
                    turn.identify(response["turn"]["id"])
                    acknowledged = True
                else:
                    for event in turn.notification(message):
                        yield event
                    if turn.mcp_connection_failed:
                        raise CodexError("Public MCP tool connection failed")
                if acknowledged and turn.completed:
                    # EOF on stdio requests normal server shutdown. Drain stdout before waiting.
                    connection.stdin.close()
                    break
            if not acknowledged or not turn.completed:
                raise CodexError("Codex App Server closed before completing the turn")
            while (message := await connection.read()) is not None:
                if "id" in message:
                    raise ValueError("Unexpected RPC response during shutdown")
                turn.notification(message)
            if await process.wait() != 0:
                raise CodexError("Codex App Server did not exit cleanly")
            yield turn.final_result()
        except (ValueError, KeyError, TypeError, AttributeError, OSError):
            raise CodexError("Invalid or interrupted Codex App Server protocol") from None
        finally:
            with anyio.CancelScope(shield=True):
                try:
                    if turn and turn.turn_id and not turn.completed and process.returncode is None:
                        with suppress(TimeoutError, OSError, CodexError, ValueError):
                            async with asyncio.timeout(0.25):
                                await connection.send(
                                    "turn/interrupt",
                                    {"threadId": turn.thread_id, "turnId": turn.turn_id},
                                    request_id=5,
                                )
                                # The process group still gets collected if the server is stuck.
                                while (message := await connection.read()) is not None:
                                    if message.get("id") == 5:
                                        break
                finally:
                    await stop_process(process)
