import json

from fastapi.testclient import TestClient

from api.documentation import CompletionChunk, CompletionResponse, ErrorResponse
from api.main import create_app
from api.schemas import CompletionRequest


def frames(text):
    assert text.endswith("data: [DONE]\n\n")
    return [
        json.loads(line[6:])
        for line in text.splitlines()
        if line.startswith("data: ") and line != "data: [DONE]"
    ]


def test_openapi_documents_request_responses_and_all_schema_references(settings, calls):
    with TestClient(create_app(settings)) as client:
        assert client.get("/docs").status_code == 200
        schema = client.get("/openapi.json").json()
        assert client.get("/openapi.json").json() == schema  # Cached schema keeps SSE components.
        operation = schema["paths"]["/v1/chat/completions"]["post"]
        description = operation["description"]
        for term in (
            "codex_event",
            "turn.started",
            "item.started",
            "item.updated",
            "item.completed",
            "choices: []",
            "not a standard",
            "[DONE]",
        ):
            assert term.lower() in description.lower()
        responses = operation["responses"]
        assert "422" not in responses
        assert {"200", "400", "404", "499", "500", "502", "503", "504"} <= responses.keys()
        content = responses["200"]["content"]
        assert content["application/json"]["schema"]["$ref"].endswith("/CompletionResponse")
        assert content["text/event-stream"]["schema"]["type"] == "string"
        assert content["text/event-stream"]["x-sse-data-schema"]["$ref"].endswith(
            "/CompletionChunk"
        )
        assert responses["200"]["headers"]["X-Conversation-ID"]["schema"]["format"] == "uuid"
        backend = schema["components"]["schemas"]["CompletionRequest"]["properties"][
            "codex_backend"
        ]
        assert backend["default"] == "app-server"
        assert backend["enum"] == ["app-server", "exec"]
        properties = schema["components"]["schemas"]["StreamOptions"]["properties"]
        assert properties["include_events"]["default"] is False
        assert "Custom extension" in properties["include_events"]["description"]
        assert "CompletionChunk" in schema["components"]["schemas"]
        assert "codex_event" in schema["components"]["schemas"]["CompletionChunk"]["properties"]

        def resolve_references(value):
            if isinstance(value, dict):
                if "$ref" in value:
                    assert value["$ref"].startswith("#/")
                    node = schema
                    for segment in value["$ref"][2:].split("/"):
                        node = node[segment.replace("~1", "/").replace("~0", "~")]
                for child in value.values():
                    resolve_references(child)
            elif isinstance(value, list):
                for child in value:
                    resolve_references(child)

        resolve_references(schema)
        assert calls() == []  # Documentation never invokes the model.


def test_documented_examples_are_valid_and_match_runtime_contract(settings):
    with TestClient(create_app(settings)) as client:
        schema = client.get("/openapi.json").json()
        operation = schema["paths"]["/v1/chat/completions"]["post"]
        for example in operation["requestBody"]["content"]["application/json"]["examples"].values():
            CompletionRequest.model_validate(example["value"])
        content = operation["responses"]["200"]["content"]
        CompletionResponse.model_validate(content["application/json"]["example"])
        for example in content["text/event-stream"]["examples"].values():
            for frame in frames(example["value"]):
                if "error" in frame:
                    ErrorResponse.model_validate(frame)
                else:
                    CompletionChunk.model_validate(frame)
        activity = frames(content["text/event-stream"]["examples"]["web_activity"]["value"])
        assert all(frame["usage"] is None for frame in activity[:-1])
        assert activity[-1]["usage"]["total_tokens"] == 35

        full = client.post(
            "/v1/chat/completions",
            json={
                "messages": [{"role": "user", "content": "WEB"}],
            },
        )
        CompletionResponse.model_validate(full.json())
        stream = client.post(
            "/v1/chat/completions",
            json={
                "messages": [{"role": "user", "content": "WEB"}],
                "stream": True,
                "stream_options": {"include_events": True, "include_usage": True},
            },
        )
        for frame in frames(stream.text):
            CompletionChunk.model_validate(frame)
        failure = client.post(
            "/v1/chat/completions",
            json={
                "messages": [{"role": "user", "content": "FAIL"}],
                "stream": True,
            },
        )
        for frame in frames(failure.text):
            if "error" in frame:
                ErrorResponse.model_validate(frame)
            else:
                CompletionChunk.model_validate(frame)
        invalid = client.post("/v1/chat/completions", json={"unsupported": True})
        assert invalid.status_code == 400
        ErrorResponse.model_validate(invalid.json())


def test_get_response_schemas_examples_and_actual_payloads(settings):
    from api.documentation import (
        ConversationListResponse,
        ConversationResponse,
        HealthResponse,
        ModelListResponse,
        ModelResponse,
    )

    routes = {
        "/health": HealthResponse,
        "/v1/models": ModelListResponse,
        "/v1/models/{model}": ModelResponse,
        "/v1/conversations": ConversationListResponse,
        "/v1/conversations/{conversation_id}": ConversationResponse,
    }
    with TestClient(create_app(settings)) as client:
        schema = client.get("/openapi.json").json()
        for path, model in routes.items():
            operation = schema["paths"][path]["get"]
            assert "422" not in operation["responses"]
            content = operation["responses"]["200"]["content"]["application/json"]
            assert content["schema"] == {"$ref": f"#/components/schemas/{model.__name__}"}
            assert schema["components"]["schemas"][model.__name__]["type"] == "object"
            model.model_validate(content["example"])
        HealthResponse.model_validate(client.get("/health").json())
        ModelListResponse.model_validate(client.get("/v1/models").json())
        ModelResponse.model_validate(client.get("/v1/models/codex").json())
        page = client.get("/v1/conversations").json()
        ConversationListResponse.model_validate(page)
        assert page["data"] == []
        cid = client.post(
            "/v1/chat/completions",
            json={
                "messages": [{"role": "user", "content": "Hello"}],
            },
        ).json()["conversation_id"]
        page = client.get("/v1/conversations?limit=1&offset=0").json()
        ConversationListResponse.model_validate(page)
        assert page["data"][0]["id"] == cid
        assert page["data"][0]["title"] == "Hello"
        assert "messages" not in page["data"][0]
        detail = client.get(f"/v1/conversations/{cid}").json()
        ConversationResponse.model_validate(detail)
        assert detail["title"] == "Hello"
        assert len(detail["messages"]) == 2
        assert "thread_id" not in detail
        invalid = client.get("/v1/conversations?limit=0")
        assert invalid.status_code == 400
        ErrorResponse.model_validate(invalid.json())
        missing = client.get("/v1/conversations/00000000-0000-4000-8000-000000000000")
        assert missing.status_code == 404
        ErrorResponse.model_validate(missing.json())
