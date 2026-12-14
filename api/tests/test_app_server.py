import json

import pytest
from fastapi.testclient import TestClient
from openai import OpenAI

from api.main import create_app


def messages(text):
    return [{"role": "user", "content": text}]


def test_app_server_resumes_despite_usage_replayed_from_previous_turn(settings, calls):
    (settings.data_dir.parent / "app-server-config.json").write_text(
        json.dumps({"replay_resume_usage": True})
    )
    with (
        TestClient(create_app(settings)) as http,
        OpenAI(
            base_url="http://testserver/v1", api_key="unused", http_client=http, max_retries=0
        ) as sdk,
    ):
        first = sdk.chat.completions.create(model="codex", messages=messages("Start"))
        cid = first.model_extra["conversation_id"]
        with sdk.chat.completions.create(
            model="codex",
            messages=messages("RECALL"),
            stream=True,
            stream_options={"include_usage": True},
            extra_body={"conversation_id": cid},
        ) as response:
            chunks = list(response)
        assert "".join(c.choices[0].delta.content or "" for c in chunks if c.choices) == (
            "Start | RECALL"
        )
        assert chunks[-2].choices[0].finish_reason == "stop"
        assert chunks[-1].usage.prompt_tokens == 12
        history = http.get(f"/v1/conversations/{cid}").json()
        assert not history["last_turn_incomplete"]
        assert len(history["messages"]) == 4
    original, continued = calls()
    assert continued["resumed"]
    assert continued["thread"] == original["thread"]


def test_sdk_switches_backends_in_both_directions(settings, calls):
    with (
        TestClient(create_app(settings)) as http,
        OpenAI(
            base_url="http://testserver/v1", api_key="unused", http_client=http, max_retries=0
        ) as sdk,
    ):
        first = sdk.chat.completions.create(model="codex", messages=messages("My name is Ana"))
        cid = first.model_extra["conversation_id"]
        with sdk.chat.completions.create(
            model="codex",
            messages=messages("RECALL"),
            stream=True,
            extra_body={"conversation_id": cid, "codex_backend": "exec"},
        ) as stream:
            chunks = list(stream)
        assert all(chunk.model_extra["conversation_id"] == cid for chunk in chunks)
        assert "My name is Ana" in "".join(c.choices[0].delta.content or "" for c in chunks)
        third = sdk.chat.completions.create(
            model="explicit-model",
            messages=messages("RECALL"),
            reasoning_effort="high",
            extra_body={"conversation_id": cid, "codex_backend": "app-server"},
        )
        assert third.model_extra["conversation_id"] == cid
        assert third.choices[0].message.content == "My name is Ana | RECALL | RECALL"
        history = http.get(f"/v1/conversations/{cid}").json()
        assert len(history["messages"]) == 6
        assert not history["last_turn_incomplete"]
        assert "codex_backend" not in history
    runs = calls()
    assert [run["backend"] for run in runs] == ["app-server", "exec", "app-server"]
    assert [run["resumed"] for run in runs] == [False, True, True]
    assert len({run["thread"] for run in runs}) == 1
    assert len({run["pid"] for run in runs}) == 3
    assert runs[-1]["model"] == "explicit-model"
    assert runs[-1]["effort"] == "high"


@pytest.mark.parametrize("backend", [None, "unknown", "", True])
def test_invalid_backend_is_rejected_before_streaming(settings, calls, backend):
    with TestClient(create_app(settings)) as http:
        response = http.post(
            "/v1/chat/completions",
            json={
                "stream": True,
                "codex_backend": backend,
                "messages": messages("Hi"),
            },
        )
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "invalid_request"
        assert "codex_backend" in response.json()["error"]["message"]
        assert http.get("/v1/conversations").json()["data"] == []
    assert not calls()
    assert not list(settings.data_dir.parent.glob("catalog-*.json"))


@pytest.mark.parametrize(
    "unsafe",
    [
        {"config": {"mcp_servers": {"other": {"command": "private"}}}},
        {"config": {"approval_policy": "on-request"}},
        {"thread": {"sandbox": {"type": "workspaceWrite"}}},
    ],
)
def test_unsafe_effective_configuration_stops_before_generation(settings, calls, unsafe):
    (settings.data_dir.parent / "app-server-config.json").write_text(json.dumps(unsafe))
    with TestClient(create_app(settings)) as http:
        response = http.post("/v1/chat/completions", json={"messages": messages("Hi")})
        assert response.status_code == 502
        assert response.json()["error"]["code"] == "codex_error"
        assert "private" not in response.text
    assert not calls()


def test_nonzero_shutdown_keeps_turn_pending_and_exec_recovers(settings, calls):
    with TestClient(create_app(settings)) as http:
        first = http.post("/v1/chat/completions", json={"messages": messages("Confirmed")})
        cid = first.json()["conversation_id"]
        failed = http.post(
            "/v1/chat/completions",
            json={
                "conversation_id": cid,
                "stream": True,
                "messages": messages("CRASH_AFTER_COMPLETION"),
            },
        )
        assert "Hello! CRASH_AFTER_COMPLETION" in failed.text
        assert '"code": "codex_error"' in failed.text
        assert '"finish_reason": "stop"' not in failed.text
        assert failed.text.endswith("data: [DONE]\n\n")
        history = http.get(f"/v1/conversations/{cid}").json()
        assert history["last_turn_incomplete"]
        assert len(history["messages"]) == 2

        recovered = http.post(
            "/v1/chat/completions",
            json={
                "conversation_id": cid,
                "codex_backend": "exec",
                "messages": messages("RECALL"),
            },
        )
        assert recovered.json()["choices"][0]["message"]["content"] == "Confirmed | RECALL"
    original, failed, recovered = calls()
    assert original["thread"] == failed["thread"]
    assert recovered["thread"] != original["thread"]
    assert [run["backend"] for run in (original, failed, recovered)] == [
        "app-server",
        "app-server",
        "exec",
    ]
