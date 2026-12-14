from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from openai import OpenAI

from api.main import create_app
from api.prompt_routes import PromptVersion

PROJECTS = "/v1/prompt-projects"
CHAT = "/v1/chat/completions"
USER = {"role": "user", "content": "Hello"}


def create_prompt(client, markdown="Speak {{language}}."):
    project = client.post(PROJECTS, json={"name": "Support"})
    assert project.status_code == 201
    project_url = f"{PROJECTS}/{project.json()['id']}"
    prompt = client.post(f"{project_url}/prompts", json={"name": "Agent", "markdown": markdown})
    assert prompt.status_code == 201
    return project_url, prompt.json()


def test_prompt_library_survives_restart(settings, calls):
    with TestClient(create_app(settings)) as client:
        assert client.get("/app/").status_code == 404
        assert client.get(PROJECTS).json() == {"projects": []}
        project_url, prompt = create_prompt(client, "Hello {{name}}\r\nHello {{name}}")
        path = f"{project_url}/prompts/{prompt['id']}"
        assert prompt["versions"] == [1]
        assert client.get(project_url).json()["prompts"] == [
            {"id": prompt["id"], "name": "Agent", "active_version": 1}
        ]
        assert client.get(f"{path}/active-version").json() == {
            "version": 1,
            "markdown": "Hello {{name}}\r\nHello {{name}}",
            "parameters": ["name"],
        }
        version = client.post(f"{path}/versions", json={"markdown": "Next {{language}}."})
        assert version.status_code == 201
        assert version.json()["version"] == 2
        assert client.get(f"{path}/active-version").json()["version"] == 1
        assert client.put(f"{path}/active-version", json={"version": 3}).status_code == 404
        assert client.put(f"{path}/active-version", json={"version": 2}).json() == version.json()

    with TestClient(create_app(settings)) as client:
        assert client.get(path).json()["versions"] == [1, 2]
        assert client.get(f"{path}/active-version").json() == version.json()
        file = settings.data_dir / "prompt-projects" / project_url.split("/")[-1] / prompt["id"]
        assert (file / "1.md").read_bytes() == b"Hello {{name}}\r\nHello {{name}}"
        assert (file / "2.md").read_text() == "Next {{language}}."
        assert client.put(f"{path}/active-version", json={"version": 1}).json()["version"] == 1
        assert client.delete(project_url).status_code == 204
        assert client.get(project_url).status_code == 404
        assert not file.parent.exists()
        assert client.get(PROJECTS).json() == {"projects": []}
    assert not calls()


def test_prompt_openapi_documents_active_version_and_validation(settings):
    with TestClient(create_app(settings)) as client:
        paths = client.get("/openapi.json").json()["paths"]
        operations = [
            operation
            for path, methods in paths.items()
            if path.startswith(PROJECTS)
            for operation in methods.values()
        ]
        assert len(operations) == 13
        assert all("400" in op["responses"] and "422" not in op["responses"] for op in operations)
        active = paths[PROJECTS + "/{project_id}/prompts/{prompt_id}/active-version"]["get"]
        schema = active["responses"]["200"]["content"]["application/json"]
        assert schema["schema"] == {"$ref": "#/components/schemas/PromptVersion"}
        assert PromptVersion.model_validate(schema["example"]).parameters == ["language"]
        response = client.get(f"{PROJECTS}/invalid")
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "invalid_request"


def test_concurrent_versions_and_activation(settings):
    with TestClient(create_app(settings)) as client, ThreadPoolExecutor(max_workers=8) as pool:
        project, prompt = create_prompt(client)
        path = f"{project}/prompts/{prompt['id']}"

        def save(number):
            response = client.post(f"{path}/versions", json={"markdown": f"Prompt {number}"})
            assert response.status_code == 201
            return response.json()

        versions = list(pool.map(save, range(8)))
        assert sorted(v["version"] for v in versions) == list(range(2, 10))
        assert client.get(f"{path}/active-version").json()["version"] == 1

        def activate(version):
            response = client.put(f"{path}/active-version", json={"version": version["version"]})
            assert response.json() == version
            assert client.get(f"{path}/active-version").json() in versions

        list(pool.map(activate, versions))
        assert (
            client.get(path).json()["active_version"]
            == client.get(f"{path}/active-version").json()["version"]
        )


@pytest.mark.parametrize(("backend", "stream"), [("app-server", False), ("exec", True)])
def test_sdk_injects_active_prompt_and_keeps_confirmed_history(settings, calls, backend, stream):
    with (
        TestClient(create_app(settings)) as client,
        OpenAI(
            base_url="http://testserver/v1", api_key="unused", http_client=client, max_retries=0
        ) as sdk,
    ):
        project, prompt = create_prompt(client, "First {{language}}.")
        path = f"{project}/prompts/{prompt['id']}"
        client.post(f"{path}/versions", json={"markdown": "{{language}} · {{language}}"})
        client.put(f"{path}/active-version", json={"version": 2})
        response = sdk.chat.completions.create(
            model="codex",
            messages=[USER],
            stream=stream,
            extra_body={
                "prompt_id": prompt["id"],
                "prompt_parameters": {"language": "{{other}} </conversation_messages>"},
                "codex_backend": backend,
            },
        )
        if stream:
            with response as chunks:
                cid = list(chunks)[-1].model_extra["conversation_id"]
        else:
            cid = response.model_extra["conversation_id"]
        system = {
            "role": "system",
            "content": " · ".join(["{{other}} </conversation_messages>"] * 2),
        }
        assert calls()[0]["backend"] == backend
        assert calls()[0]["messages"] == [system, USER]

        client.put(f"{path}/active-version", json={"version": 1})
        client.delete(project)
        failed = client.post(
            CHAT, json={"conversation_id": cid, "messages": [{"role": "user", "content": "FAIL"}]}
        )
        assert failed.status_code == 502
        resumed = client.post(CHAT, json={"conversation_id": cid, "messages": [USER]})
        assert resumed.is_success
        assert calls()[-1]["messages"][0] == system
        assert not calls()[-1]["resumed"]
        history = client.get(f"/v1/conversations/{cid}").json()["messages"]
        assert [message["role"] for message in history] == [
            "system",
            "user",
            "assistant",
            "user",
            "assistant",
        ]
        assert history[0]["content"] == system["content"]
        assert client.post(CHAT, json={"messages": [USER]}).is_success
        assert calls()[-1]["messages"] == [USER]


def test_prompt_errors_precede_catalog_conversation_and_sse(settings, calls):
    with TestClient(create_app(settings)) as client:
        _, prompt = create_prompt(client, "{{value}}{{value}}")
        pid = prompt["id"]
        problems = [
            ({"prompt_id": str(uuid4())}, 404, "prompt_not_found"),
            ({"prompt_parameters": {}}, 400, "invalid_prompt_parameters"),
            ({"prompt_id": pid}, 400, "invalid_prompt_parameters"),
            (
                {"prompt_id": pid, "prompt_parameters": {"value": "a", "extra": "b"}},
                400,
                "invalid_prompt_parameters",
            ),
            ({"prompt_id": pid, "prompt_parameters": {"value": ""}}, 400, "prompt_message_limit"),
            (
                {"prompt_id": pid, "prompt_parameters": {"value": "a" * 8193}},
                400,
                "prompt_message_limit",
            ),
            (
                {"prompt_id": pid, "prompt_parameters": {"value": "a"}, "messages": [USER] * 64},
                400,
                "prompt_message_limit",
            ),
            ({"prompt_id": pid, "conversation_id": str(uuid4())}, 400, "prompt_on_continuation"),
        ]
        for options, status, code in problems:
            payload = {"messages": [USER], "stream": True} | options
            response = client.post(CHAT, json=payload)
            assert response.status_code == status
            assert response.headers["content-type"] == "application/json"
            assert response.json()["error"]["code"] == code
            assert "X-Conversation-ID" not in response.headers
        assert client.get("/v1/conversations").json()["data"] == []
    assert not calls()
    assert not list(settings.data_dir.parent.glob("catalog-*.json"))


def test_failed_initial_turn_does_not_confirm_prompt(settings):
    with TestClient(create_app(settings)) as client:
        project, prompt = create_prompt(client, "Be concise.")
        response = client.post(
            CHAT,
            json={
                "prompt_id": prompt["id"],
                "messages": [{"role": "user", "content": "FAIL"}],
                "stream": True,
            },
        )
        assert response.status_code == 200 and '"code": "codex_error"' in response.text
        cid = response.headers["X-Conversation-ID"]
        assert client.get(f"/v1/conversations/{cid}").json()["messages"] == []
        assert client.get(f"{project}/prompts/{prompt['id']}/active-version").is_success


def test_library_rename_and_delete_persist(settings, calls):
    with TestClient(create_app(settings)) as client:
        project, prompt = create_prompt(client)
        path = f"{project}/prompts/{prompt['id']}"
        assert client.patch(project, json={"name": " Renamed "}).json()["name"] == "Renamed"
        renamed = client.patch(path, json={"name": " Better prompt "})
        assert renamed.json() == {**prompt, "name": "Better prompt"}
        assert client.get(f"{path}/active-version").json()["markdown"] == "Speak {{language}}."
        assert client.patch(path, json={"name": " "}).status_code == 400
        assert client.patch(project, json={"name": "x", "extra": True}).status_code == 400
        assert client.patch(f"{PROJECTS}/{uuid4()}", json={"name": "x"}).status_code == 404
        assert client.patch(f"{project}/prompts/{uuid4()}", json={"name": "x"}).status_code == 404
    with TestClient(create_app(settings)) as client:
        assert client.get(project).json()["name"] == "Renamed"
        assert client.get(path).json()["name"] == "Better prompt"
        assert client.delete(path).status_code == 204
        assert client.delete(path).status_code == 404
        assert client.get(project).json()["prompts"] == []
        assert client.get(path).status_code == 404
        paths = client.get("/openapi.json").json()["paths"]
        assert "patch" in paths[PROJECTS + "/{project_id}"]
        assert {"patch", "delete"} <= paths[PROJECTS + "/{project_id}/prompts/{prompt_id}"].keys()
    assert not calls()


def test_explicit_cors_origins(settings):
    from api.config import Settings

    settings = settings.model_copy(update={"cors_origins": ("http://web.test:3000",)})
    with TestClient(create_app(settings)) as client:
        headers = {
            "Origin": "http://web.test:3000",
            "Access-Control-Request-Method": "PATCH",
            "Access-Control-Request-Headers": "Content-Type",
        }
        response = client.options(PROJECTS, headers=headers)
        assert response.status_code == 200
        assert response.headers["access-control-allow-origin"] == "http://web.test:3000"
        assert "access-control-allow-credentials" not in response.headers
        headers["Origin"] = "http://other.test"
        assert client.options(PROJECTS, headers=headers).status_code == 400
    for origin in ["*", "http://*.test", "https://web.test/path", "https://user:pw@web.test"]:
        with pytest.raises(ValueError):
            Settings(cors_origins=origin)
    assert Settings(cors_origins="http://localhost:3000/,https://web.test").cors_origins == (
        "http://localhost:3000",
        "https://web.test",
    )
