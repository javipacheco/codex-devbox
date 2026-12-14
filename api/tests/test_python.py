import asyncio
import base64
import json
from contextlib import closing

import pytest
from fastapi.testclient import TestClient
from openai import OpenAI

from api.documentation import CompletionChunk
from api.files import FILE_LIMIT, FileError
from api.main import create_app
from api.python_sandbox import Sandbox, SandboxError


def payload(text="PYTHON", **extra):
    return {"messages": [{"role": "user", "content": text}], **extra}


@pytest.fixture
def python_app(settings, monkeypatch):
    seen = []

    async def check(self):
        pass

    async def run(self, code, inputs):
        seen.append((code, inputs))
        return {
            "status": "completed",
            "stdout": "42\n",
            "stderr": "",
            "stdout_truncated": False,
            "stderr_truncated": False,
            "duration_ms": 1,
            "exit_code": 0,
            "outputs": [{"name": "answer.txt", "data": base64.b64encode(b"42").decode()}],
        }

    monkeypatch.setattr(Sandbox, "check", check)
    monkeypatch.setattr(Sandbox, "run", run)
    app = create_app(settings.model_copy(update={"python_enabled": True}))
    return app, seen


@pytest.mark.parametrize("backend", ["app-server", "exec"])
def test_python_mcp_sdk_and_artifacts(python_app, backend):
    app, seen = python_app
    with TestClient(app) as http:
        sdk = OpenAI(base_url="http://testserver/v1", api_key="unused", http_client=http)
        cid = http.post("/v1/conversations", json={}).json()["id"]
        upload = http.post(
            f"/v1/conversations/{cid}/files?filename=data.csv",
            content=b"x\n1\n2\n",
            headers={"Content-Type": "application/octet-stream"},
        )
        assert upload.status_code == 200
        first = sdk.chat.completions.create(
            model="codex",
            messages=[{"role": "user", "content": "PYTHON"}],
            extra_body={"conversation_id": cid, "codex_backend": backend},
        )
        artifact = first.model_extra["artifacts"][0]
        assert http.get(artifact["url"]).content == b"42"
        assert seen[0][0] == "print(6 * 7)"
        assert seen[0][1][0]["name"] == "data.csv"
        for include in (False, True):
            chunks = list(
                sdk.chat.completions.create(
                    model="codex",
                    messages=[{"role": "user", "content": "PYTHON"}],
                    stream=True,
                    extra_body={
                        "conversation_id": cid,
                        "codex_backend": backend,
                        "stream_options": {"include_events": include},
                    },
                )
            )
            events = [
                c.model_extra.get("codex_event") for c in chunks if c.model_extra.get("codex_event")
            ]
            python = [e for e in events if e.get("item", {}).get("type") == "python_execution"]
            assert len(python) == (2 if include else 0)
            if include:
                assert python[0]["item"]["code"] == "print(6 * 7)"
                assert python[-1]["item"]["stdout"] == "42\n"
                assert python[0]["item"]["id"] == python[-1]["item"]["id"]
            assert chunks[-1].model_extra["artifacts"]
            for chunk in chunks:
                CompletionChunk.model_validate(chunk.model_dump())


def test_files_isolation_expiry_and_restart(python_app):
    app, _ = python_app
    with TestClient(app) as http:
        cid = http.post("/v1/conversations").json()["id"]
        other = http.post("/v1/conversations").json()["id"]
        response = http.post(
            f"/v1/conversations/{cid}/files?filename=script.py", content=b"print(42)"
        )
        item = response.json()
        assert http.get(item["url"]).content == b"print(42)"
        assert http.get(item["url"].replace(cid, other)).status_code == 404
        assert (
            http.post(
                f"/v1/conversations/{cid}/files?filename=../auth.json", content=b"no"
            ).status_code
            == 400
        )
        assert (
            http.post(
                f"/v1/conversations/{cid}/files?filename=big.txt", content=b"x" * (FILE_LIMIT + 1)
            ).status_code
            == 413
        )
        with closing(app.state.storage._connect()) as db, db:
            db.execute("UPDATE conversation_files SET expires=0 WHERE id=?", (item["id"],))
        assert http.get(item["url"]).status_code == 410
        assert http.get(f"/v1/conversations/{cid}/files").json()["data"] == []
        rid = app.state.files.begin_run(cid)
        app.state.files.cleanup(recover=True)
        with closing(app.state.storage._connect()) as db:
            assert (
                db.execute("SELECT state FROM python_runs WHERE id=?", (rid,)).fetchone()[0]
                == "interrupted"
            )


def test_quota_symlink_and_delete(python_app, tmp_path, monkeypatch):
    app, _ = python_app
    with TestClient(app) as http:
        cid = http.post("/v1/conversations").json()["id"]
        file = app.state.files.add(cid, [("safe.txt", b"safe")])[0]
        target = tmp_path / "secret.txt"
        target.write_text("secret")
        path = app.state.files.root / file["id"]
        path.unlink()
        path.symlink_to(target)
        assert http.get(file["url"]).status_code == 503
        path.unlink()
        path.write_bytes(b"safe")
        monkeypatch.setattr("api.files.CONVERSATION_LIMIT", 5)
        assert (
            http.post(
                f"/v1/conversations/{cid}/files?filename=new.txt", content=b"too much"
            ).status_code
            == 413
        )
        assert http.delete(f"/v1/conversations/{cid}/files/{file['id']}").status_code == 200
        assert http.get(file["url"]).status_code == 404


def test_artifacts_survive_failed_chat_and_call_limit(python_app):
    app, seen = python_app
    with TestClient(app) as http:
        failed = http.post("/v1/chat/completions", json=payload("PYTHON_FAILCHAT"))
        assert failed.status_code == 502
        cid = failed.headers["X-Conversation-ID"]
        assert http.get(f"/v1/conversations/{cid}").json()["messages"] == []
        assert len(http.get(f"/v1/conversations/{cid}/files").json()["data"]) == 1
        before = len(seen)
        result = http.post("/v1/chat/completions", json=payload("PYTHON_LIMIT"))
        assert result.status_code == 200
        assert len(seen) - before == 3
        assert "call limit" in result.json()["choices"][0]["message"]["content"]


def test_disabled_and_fail_closed(settings, monkeypatch):
    with TestClient(create_app(settings)) as http:
        cid = http.post("/v1/conversations").json()["id"]
        assert http.get(f"/v1/conversations/{cid}/files").status_code == 503

    async def unavailable(self):
        raise SandboxError("unavailable")

    monkeypatch.setattr(Sandbox, "check", unavailable)
    with (
        pytest.raises(SandboxError),
        TestClient(create_app(settings.model_copy(update={"python_enabled": True}))),
    ):
        pass


async def test_broker_cancellation_journals_and_releases(python_app, monkeypatch):
    app, _ = python_app
    manager = app.state.python
    cid = "synthetic"
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def waiting(code, inputs):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    monkeypatch.setattr(manager.sandbox, "run", waiting)
    async with manager.turn(cid) as session:
        reader, writer = await asyncio.open_unix_connection(session.socket_path)
        writer.write(b'{"code":"print(42)"}\n')
        await writer.drain()
        await asyncio.wait_for(started.wait(), 3)
    assert cancelled.is_set()
    assert await reader.read() == b""
    writer.close()
    await writer.wait_closed()
    with closing(app.state.storage._connect()) as db:
        assert db.execute("SELECT state FROM python_runs").fetchone()[0] == "interrupted"
    assert manager.semaphore._value == 2


def test_invalid_python_result_fails_turn(python_app, monkeypatch):
    app, _ = python_app

    async def broken(code, inputs):
        raise SandboxError("private failure")

    monkeypatch.setattr(app.state.python.sandbox, "run", broken)
    with TestClient(app) as http:
        result = http.post("/v1/chat/completions", json=payload())
        assert result.status_code == 503
        assert "private failure" not in result.text


def test_global_count_quotas_and_atomic_outputs(python_app, monkeypatch):
    app, _ = python_app
    files = app.state.files
    files.add("one", [("x.txt", b"1234")])
    monkeypatch.setattr("api.files.GLOBAL_LIMIT", 5)
    with pytest.raises(FileError) as error:
        files.add("other", [("y.txt", b"12")])
    assert error.value.status == 413
    assert files.list("other") == []
    monkeypatch.setattr("api.files.GLOBAL_LIMIT", 100000)
    files.add("many", [(f"{i}.txt", b"x") for i in range(32)])
    with pytest.raises(FileError) as error:
        files.add("many", [("overflow.txt", b"x")])
    assert error.value.status == 413
    with pytest.raises(FileError):
        files.import_outputs(
            "other", [{"name": "ok.txt", "data": "eA=="}, {"name": "../bad.py", "data": "eA=="}]
        )
    assert files.list("other") == []


async def test_two_execution_slots(python_app, monkeypatch):
    app, _ = python_app
    manager = app.state.python
    release = asyncio.Event()
    two = asyncio.Event()
    active = maximum = count = 0

    async def run(code, inputs):
        nonlocal active, maximum, count
        active += 1
        count += 1
        maximum = max(maximum, active)
        if count == 2:
            two.set()
        await release.wait()
        active -= 1
        return {"status": "completed", "outputs": [], "stdout": "", "stderr": ""}

    monkeypatch.setattr(manager.sandbox, "run", run)
    async with manager.turn("one") as a, manager.turn("two") as b, manager.turn("three") as c:
        tasks = [asyncio.create_task(s.execute("print(1)")) for s in (a, b, c)]
        await asyncio.wait_for(two.wait(), 3)
        assert active == count == 2
        release.set()
        await asyncio.gather(*tasks)
    assert maximum == 2 and count == 3


def test_python_error_returned_to_model_not_http_failure(python_app, monkeypatch):
    app, _ = python_app

    async def run(code, inputs):
        return {
            "status": "failed",
            "outputs": [],
            "stdout": "",
            "stderr": "ValueError: synthetic",
            "exit_code": 1,
        }

    monkeypatch.setattr(app.state.python.sandbox, "run", run)
    with TestClient(app) as http:
        result = http.post("/v1/chat/completions", json=payload())
        assert result.status_code == 200
        assert "ValueError: synthetic" in result.json()["choices"][0]["message"]["content"]
        assert "artifacts" not in result.json()


@pytest.mark.parametrize("stream", [False, True])
async def test_http_disconnect_cancels_python(python_app, monkeypatch, stream):
    import httpx

    app, _ = python_app
    started = asyncio.Event()
    cancelled = asyncio.Event()

    async def waiting(code, inputs):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    monkeypatch.setattr(app.state.python.sandbox, "run", waiting)
    disconnected = asyncio.Event()
    delivered = False
    body = json.dumps(payload(stream=stream)).encode()

    async def receive():
        nonlocal delivered
        if not delivered:
            delivered = True
            return {"type": "http.request", "body": body, "more_body": False}
        await disconnected.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        pass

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
    task = asyncio.create_task(app(scope, receive, send))
    await asyncio.wait_for(started.wait(), 3)
    disconnected.set()
    await asyncio.wait_for(task, 3)
    assert cancelled.is_set()
    assert app.state.service.locks.entries == {}
    with closing(app.state.storage._connect()) as db:
        assert db.execute("SELECT state FROM python_runs").fetchone()[0] == "interrupted"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        row = (await client.get("/v1/conversations")).json()["data"][0]
        assert (await client.get("/v1/conversations/" + row["id"])).json()["messages"] == []


def test_python_openapi_contract(python_app):
    app, _ = python_app
    with TestClient(app) as http:
        schema = http.get("/openapi.json").json()
        for path, methods in schema["paths"].items():
            if "/files" in path or path == "/v1/conversations":
                for method, operation in methods.items():
                    if method in ("get", "post", "delete"):
                        assert "422" not in operation["responses"]
        models = schema["components"]["schemas"]
        assert "PythonExecutionItem" in models and "Artifact" in models
        assert "artifacts" in models["CompletionResponse"]["properties"]
        assert "artifacts" in models["CompletionChunk"]["properties"]
        example = schema["paths"]["/v1/chat/completions"]["post"]["responses"]["200"]["content"][
            "text/event-stream"
        ]["examples"]["python_execution"]["value"]
        for line in example.splitlines():
            if line.startswith("data: {"):
                CompletionChunk.model_validate(json.loads(line[6:]))


def test_python_prompt_requests_download_links_and_expiry(python_app, calls):
    app, _ = python_app
    with TestClient(app) as http:
        response = http.post("/v1/chat/completions", json=payload())
        assert response.status_code == 200
        instructions = calls()[-1]["instructions"]
        for text in (
            "clickable download link",
            "exact artifact url",
            "expires_at",
            "24 hours",
            "expiry can be extended",
        ):
            assert text in instructions
        assert "Never invent URLs or expiry dates" in instructions


def test_public_base_url_reaches_tool_response_and_stream(python_app):
    app, seen = python_app
    app.state.files.public_base_url = "http://public.example:8000"
    with TestClient(app) as http:
        full = http.post("/v1/chat/completions", json=payload()).json()
        artifact = full["artifacts"][0]
        assert artifact["url"].startswith("http://public.example:8000/v1/conversations/")
        assert artifact["url"] in full["choices"][0]["message"]["content"]
        cid = full["conversation_id"]
        assert (
            http.get(f"/v1/conversations/{cid}/files").json()["data"][0]["url"] == artifact["url"]
        )
        stream = http.post(
            "/v1/chat/completions",
            json=payload(stream=True, stream_options={"include_events": True}),
        ).text
        frames = [
            json.loads(line[6:]) for line in stream.splitlines() if line.startswith("data: {")
        ]
        completed = next(
            f["codex_event"]["item"]
            for f in frames
            if f.get("codex_event", {}).get("type") == "item.completed"
        )
        final = next(
            f for f in frames if f["choices"] and f["choices"][0]["finish_reason"] == "stop"
        )
        assert completed["artifacts"][0]["url"] == final["artifacts"][0]["url"]
        assert final["artifacts"][0]["url"].startswith("http://public.example:8000/")


def test_public_base_url_updates_existing_references(settings):
    from api.files import Files
    from api.storage import Storage

    storage = Storage(settings.database)
    original = Files(storage)
    item = original.add("conversation", [("file.txt", b"x")])[0]
    configured = Files(storage, "https://api.example/prefix")
    assert configured.list("conversation")[0]["url"] == "https://api.example/prefix" + item["url"]


@pytest.mark.parametrize(
    "value",
    [
        "ftp://host",
        "/relative",
        "http://user:password@host",
        "http://host?x=1",
        "http://host#fragment",
        "http://host:99999",
        "http://host/path\n",
        "http://host\\bad",
    ],
)
def test_invalid_public_base_url(settings, value):
    from api.config import Settings

    with pytest.raises(ValueError):
        Settings(public_base_url=value)


def test_public_base_url_environment_normalized(settings, monkeypatch):
    from api.config import Settings

    monkeypatch.setenv("CODEX_DEVBOX_PUBLIC_BASE_URL", "https://api.example/prefix/")
    configured = Settings.from_env()
    assert configured.public_base_url == "https://api.example/prefix"
    with TestClient(
        create_app(
            configured.model_copy(
                update={"data_dir": settings.data_dir, "codex_bin": settings.codex_bin}
            )
        )
    ) as http:
        assert http.get("/health").status_code == 200
