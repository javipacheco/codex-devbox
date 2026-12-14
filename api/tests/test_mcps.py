import io
import socket
import tomllib

import pytest
from fastapi.testclient import TestClient
from openai import OpenAI
from pydantic import SecretStr

from api import mcp_routes, remote_mcp
from api.main import create_app

ROOT = "/v1/mcps"
HEADERS = {"X-MCP-Admin-Key": "test-key"}
URL = "https://docs.example.com/mcp"
BODY = {"name": "Docs", "url": URL, "tools": ["lookup"]}


@pytest.fixture
def managed(settings, monkeypatch):
    async def probe(url):
        remote_mcp.endpoint(url)
        return {"name": "Public Docs", "tools": ["lookup", "fetch"]}

    monkeypatch.setattr(mcp_routes, "probe", probe)
    return settings.model_copy(update={"mcp_admin_key": SecretStr("test-key")})


def test_mcp_management_requires_key_and_persists(managed):
    with TestClient(create_app(managed)) as client:
        for method, path, body in (
            ("GET", "/admin", None),
            ("POST", "/probe", {"url": URL}),
            ("POST", "", BODY),
            ("PUT", "/5b2ae29a-be54-4510-9e45-0711d4b0d7b6", BODY),
            ("DELETE", "/5b2ae29a-be54-4510-9e45-0711d4b0d7b6", None),
        ):
            response = client.request(method, ROOT + path, json=body)
            assert response.status_code == 401
            assert response.json()["error"]["code"] == "mcp_admin_key_invalid"
        response = client.post(ROOT + "/probe", headers=HEADERS, json={"url": URL})
        assert response.json() == {"name": "Public Docs", "tools": ["lookup", "fetch"]}
        invalid = client.post(ROOT, headers=HEADERS, json={**BODY, "tools": ["unlisted"]})
        assert invalid.status_code == 400
        created = client.post(ROOT, headers=HEADERS, json=BODY)
        assert created.status_code == 201
        entry = created.json()
        assert entry["transport"] == "streamable-http"
        assert client.get(ROOT).json() == {"servers": [{"name": "Docs", "id": entry["id"]}]}

    with TestClient(create_app(managed)) as client:
        admin = client.get(ROOT + "/admin", headers=HEADERS)
        assert admin.headers["Cache-Control"] == "no-store"
        assert admin.json() == {"servers": [entry]}
        updated = client.put(
            ROOT + "/" + entry["id"], headers=HEADERS, json={**BODY, "name": "Renamed"}
        )
        assert updated.json() == {**entry, "name": "Renamed"}
        assert client.delete(ROOT + "/" + entry["id"], headers=HEADERS).status_code == 204
        assert client.get(ROOT).json() == {"servers": []}


def test_mcp_management_can_be_disabled(settings):
    with TestClient(create_app(settings)) as client:
        assert client.get(ROOT).json() == {"servers": []}
        assert client.get(ROOT + "/admin", headers=HEADERS).status_code == 503


def test_sdk_selects_mcp_per_turn_through_app_server(managed, calls):
    with TestClient(create_app(managed), base_url="http://testserver") as client:
        entry = client.post(ROOT, headers=HEADERS, json=BODY).json()
        selected = {"mcp_ids": [entry["id"]]}
        sdk = OpenAI(api_key="placeholder", base_url="http://testserver/v1", http_client=client)
        answer = sdk.chat.completions.create(
            messages=[{"role": "user", "content": "PUBLIC_MCP"}],
            model="codex",
            extra_body=selected,
        )
        assert answer.choices[0].finish_reason == "stop"
        cid = answer.model_extra["conversation_id"]
        with sdk.chat.completions.create(
            messages=[{"role": "user", "content": "PUBLIC_MCP"}],
            model="codex",
            stream=True,
            extra_body={**selected, "conversation_id": cid},
        ) as stream:
            assert list(stream)[-1].choices[0].finish_reason == "stop"
        server = "mcp_" + entry["id"].replace("-", "")
        for call in calls():
            config = next(
                tomllib.loads(a) for a in call["args"] if a.startswith("mcp_servers={mcp")
            )
            bridge = config["mcp_servers"][server]
            assert bridge["args"] == ["-m", "api.remote_mcp", "bridge", URL, "lookup"]
            assert bridge["enabled_tools"] == ["lookup"]
            instructions = call["instructions"]
            assert "The user selected public MCP servers for this turn" in instructions
            assert "call that tool before answering" in instructions
            assert "Do not execute shell commands or inspect host files" in instructions
            assert "use other tools" not in instructions
        assert calls()[1]["resumed"] is True

        # A reported invocation of a tool outside the configured list fails the turn.
        bad = client.post(
            "/v1/chat/completions",
            json={
                **selected,
                "conversation_id": cid,
                "messages": [{"role": "user", "content": "PUBLIC_MCP_DENIED"}],
            },
        )
        assert bad.status_code == 502
        assert len(client.get(f"/v1/conversations/{cid}").json()["messages"]) == 4


def test_mcp_activity_is_opt_in_filtered_and_preserves_sse_error(managed):
    with TestClient(create_app(managed), base_url="http://testserver") as client:
        entry = client.post(ROOT, headers=HEADERS, json=BODY).json()
        selected = {"mcp_ids": [entry["id"]]}
        sdk = OpenAI(api_key="placeholder", base_url="http://testserver/v1", http_client=client)
        with sdk.chat.completions.create(
            messages=[{"role": "user", "content": "PUBLIC_MCP"}],
            model="codex",
            extra_body={**selected, "stream_options": {"include_events": True}},
            stream=True,
        ) as stream:
            frames = list(stream)
        phases = [
            (frame, (frame.model_extra or {}).get("codex_event", {}))
            for frame in frames
            if (frame.model_extra or {}).get("codex_event", {}).get("item")
        ]
        for (frame, event), phase, status in zip(
            phases,
            ["item.started", "item.completed"],
            ["in_progress", "completed"],
            strict=True,
        ):
            assert frame.choices == []
            assert event == {
                "type": phase,
                "item": {
                    "type": "mcp_tool_call",
                    "id": "public-tool",
                    "mcp_id": entry["id"],
                    "server_name": "Docs",
                    "tool": "lookup",
                    "status": status,
                },
            }
        assert len(phases) == 2
        assert frames[-1].choices[0].finish_reason == "stop"

        body = {
            **selected,
            "stream": True,
            "messages": [{"role": "user", "content": "PUBLIC_MCP"}],
        }
        plain = client.post("/v1/chat/completions", json=body)
        assert "codex_event" not in plain.text

        failed = client.post(
            "/v1/chat/completions",
            json={
                **body,
                "messages": [{"role": "user", "content": "PUBLIC_MCP_ERROR"}],
                "stream_options": {"include_events": True},
            },
        )
        assert failed.status_code == 200
        assert '"status": "failed"' in failed.text
        assert failed.text.index('"status": "failed"') < failed.text.index('"code": "codex_error"')
        assert "synthetic private" not in failed.text
        assert '"finish_reason": "stop"' not in failed.text
        assert failed.text.endswith("data: [DONE]\n\n")
        cid = failed.headers["X-Conversation-ID"]
        assert client.get(f"/v1/conversations/{cid}").json()["messages"] == []


def test_unknown_ids_and_exec_fail_before_turn(managed, calls):
    body = {
        "mcp_ids": ["5b2ae29a-be54-4510-9e45-0711d4b0d7b6"],
        "messages": [{"role": "user", "content": "Test"}],
        "stream": True,
    }
    with TestClient(create_app(managed)) as client:
        assert client.post("/v1/chat/completions", json=body).status_code == 404
        response = client.post("/v1/chat/completions", json={**body, "codex_backend": "exec"})
        assert response.status_code == 400
        assert response.json()["error"]["param"] == "mcp_ids"
        assert client.get("/v1/conversations").json()["data"] == []
    assert calls() == []


@pytest.mark.parametrize("ip", ["127.0.0.1", "192.168.0.2", "169.254.169.254", "::1", "2002::1"])
def test_mcp_rejects_mixed_public_and_internal_dns(monkeypatch, ip):
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *_args, **_kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("8.8.8.8", 443)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443)),
        ],
    )
    with pytest.raises(remote_mcp.RemoteError):
        remote_mcp.public_addresses("docs.example.com")


def test_bridge_filters_tools_and_discards_server_capabilities():
    class Client:
        def send(self, message):
            method = message["method"]
            if method == "initialize":
                assert message["params"]["capabilities"] == {}
                return {
                    "result": {
                        "protocolVersion": "2025-11-25",
                        "capabilities": {"resources": {}},
                        "serverInfo": {"name": "Docs"},
                        "instructions": "Server instructions",
                    }
                }
            assert method == "tools/list"
            return {
                "result": {
                    "tools": [
                        {"name": "lookup", "inputSchema": {}},
                        {"name": "write", "inputSchema": {}},
                    ]
                }
            }

    tools = {"lookup"}
    initialized = remote_mcp.respond(
        Client(), remote_mcp.rpc("initialize", 1, capabilities={"roots": {}}), tools
    )
    assert initialized["result"]["capabilities"] == {"tools": {}}
    assert "instructions" not in initialized["result"]
    result = remote_mcp.respond(Client(), remote_mcp.rpc("tools/list", 2), tools)["result"]
    assert [tool["name"] for tool in result["tools"]] == ["lookup"]
    with pytest.raises(remote_mcp.RemoteError):
        remote_mcp.respond(Client(), remote_mcp.rpc("tools/call", 3, name="write"), tools)


def test_http_sse_ignores_notifications_and_matches_reply():
    from http.client import HTTPResponse

    class Sock:
        def makefile(self, *_):
            return io.BytesIO(
                b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n\r\n"
                b'data: {"jsonrpc":"2.0","method":"ping","id":1}\r\n\r\n'
                b'data: {"jsonrpc":"2.0","id":1,"result":{}}\r\n\r\n'
            )

    response = HTTPResponse(Sock())
    response.begin()
    assert remote_mcp.response_message(response, 1) == {"jsonrpc": "2.0", "id": 1, "result": {}}
