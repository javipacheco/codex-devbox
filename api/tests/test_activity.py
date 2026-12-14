import asyncio
import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from openai import OpenAI
from pydantic import ValidationError

from api.codex import CodexRunner
from api.config import Settings
from api.main import create_app


def request(text="WEB", **extra):
    return {
        "model": "codex",
        "stream": True,
        "messages": [{"role": "user", "content": text}],
        **extra,
    }


def decode(response):
    return [
        json.loads(line[6:])
        for line in response.text.splitlines()
        if line.startswith("data: ") and line != "data: [DONE]"
    ]


@pytest.mark.parametrize("backend", ["app-server", "exec"])
def test_activity_opt_in_and_sdk_compatibility(settings, calls, caplog, backend):
    with (
        TestClient(create_app(settings)) as http,
        OpenAI(
            base_url="http://testserver/v1", api_key="unused", http_client=http, max_retries=0
        ) as sdk,
    ):
        with sdk.chat.completions.create(
            model="codex",
            messages=[{"role": "user", "content": "WEB"}],
            stream=True,
            extra_body={
                "codex_backend": backend,
                "stream_options": {"include_events": True, "include_usage": True},
            },
        ) as stream:
            chunks = list(stream)
        activity = [c.model_extra["codex_event"] for c in chunks if "codex_event" in c.model_extra]
        assert [e["type"] for e in activity] == [
            "turn.started",
            "item.started",
            *(["item.updated"] if backend == "exec" else []),
            "item.completed",
        ]
        assert activity[1]["item"] == {
            "id": "search-1",
            "type": "web_search",
            "query": "FastAPI releases",
            "action": {"type": "search", "queries": ["FastAPI releases"]},
        }
        if backend == "exec":
            assert activity[2]["item"]["action"]["type"] == "open_page"
        assert activity[-1]["item"]["action"]["type"] == "find_in_page"
        assert activity[-1]["item"]["action"]["pattern"] == "release"
        assert all(
            not c.choices and c.usage is None for c in chunks if "codex_event" in c.model_extra
        )
        assert chunks[-1].usage.total_tokens == 16
        assert chunks[-2].choices[0].finish_reason == "stop"
        assert (
            "".join(c.choices[0].delta.content or "" for c in chunks if c.choices) == "Hello! WEB"
        )
        cid = chunks[0].model_extra["conversation_id"]
        assert all(c.model_extra["conversation_id"] == cid for c in chunks)
        assert "private" not in str([c.model_dump() for c in chunks])
        history = http.get(f"/v1/conversations/{cid}").json()
        assert len(history["messages"]) == 2
        assert "codex_event" not in str(history)
        assert "FastAPI releases" not in caplog.text
        assert 'web_search="live"' in calls()[0]["args"]


@pytest.mark.parametrize("options", [None, {"include_events": False}])
def test_standard_stream_omits_activity(settings, options):
    with TestClient(create_app(settings)) as http:
        body = request()
        if options is not None:
            body["stream_options"] = options
        response = http.post("/v1/chat/completions", json=body)
        assert response.is_success
        chunks = decode(response)
        assert all("codex_event" not in c and c["choices"] for c in chunks)
        assert "private" not in response.text


def test_non_streaming_ignores_activity_and_options_require_stream(settings):
    with TestClient(create_app(settings)) as http:
        response = http.post("/v1/chat/completions", json=request(stream=False))
        assert response.is_success
        assert response.json()["choices"][0]["message"]["content"] == "Hello! WEB"
        assert "codex_event" not in response.text
        assert (
            http.post(
                "/v1/chat/completions",
                json=request(stream=False, stream_options={"include_events": True}),
            ).status_code
            == 400
        )


def test_failure_after_tool_event_does_not_confirm_turn(settings):
    with TestClient(create_app(settings)) as http:
        response = http.post(
            "/v1/chat/completions",
            json=request("WEB_FAIL", stream_options={"include_events": True}),
        )
        events = decode(response)
        assert events[-2]["codex_event"]["type"] == "item.started"
        assert events[-1]["error"]["code"] == "codex_error"
        assert not any(
            c.get("finish_reason") == "stop" for e in events for c in e.get("choices", [])
        )
        assert "private" not in response.text
        cid = response.headers["X-Conversation-ID"]
        history = http.get(f"/v1/conversations/{cid}").json()
        assert history["last_turn_incomplete"] and history["messages"] == []


@pytest.mark.parametrize("mode", ["live", "cached", "disabled"])
def test_only_web_search_is_configurable(settings, mode):
    runner = CodexRunner(settings.model_copy(update={"web_search": mode}))
    for thread in [None, str(uuid4())]:
        args = runner.command(thread, None, None)
        assert f'web_search="{mode}"' in args
        assert 'sandbox_mode="read-only"' in args
        assert args[args.index("-a") + 1] == "never"
        assert "mcp_servers={}" in args
        disabled = [args[i + 1] for i, value in enumerate(args) if value == "--disable"]
        assert set(disabled) >= {
            "shell_tool",
            "apps",
            "plugins",
            "hooks",
            "view_image",
            "multi_agent",
        }
        assert "--dangerously-bypass-approvals-and-sandbox" not in args


def test_web_search_environment_validation(monkeypatch):
    monkeypatch.setenv("CODEX_DEVBOX_WEB_SEARCH", "disabled")
    assert Settings.from_env().web_search == "disabled"
    monkeypatch.setenv("CODEX_DEVBOX_WEB_SEARCH", "arbitrary-shell")
    with pytest.raises(ValidationError):
        Settings.from_env()


async def test_web_event_is_sent_before_search_finishes(settings):
    app = create_app(settings)
    body = json.dumps(request("WEB_WAIT", stream_options={"include_events": True})).encode()
    delivered = False
    never = asyncio.Event()
    sent = []

    async def receive():
        nonlocal delivered
        if not delivered:
            delivered = True
            return {"type": "http.request", "body": body, "more_body": False}
        await never.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)
        if message["type"] == "http.response.body" and b'"codex_event"' in message["body"]:
            event = json.loads(message["body"].decode().removeprefix("data: "))["codex_event"]
            if event["type"] == "item.started":
                assert not any(b'"finish_reason": "stop"' in m.get("body", b"") for m in sent)
                (settings.data_dir.parent / "release-search").touch()

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/v1/chat/completions",
        "raw_path": b"/v1/chat/completions",
        "query_string": b"",
        "headers": [(b"content-type", b"application/json")],
        "client": ("127.0.0.1", 1234),
        "server": ("127.0.0.1", 8000),
    }
    await asyncio.wait_for(app(scope, receive, send), 5)
    assert (settings.data_dir.parent / "release-search").exists()
    assert any(b"[DONE]" in m.get("body", b"") for m in sent)
