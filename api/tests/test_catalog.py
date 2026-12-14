import asyncio
import json
import os

import pytest
from fastapi.testclient import TestClient
from openai import NotFoundError, OpenAI

from api.catalog import ModelCatalog, ModelSelectionError
from api.main import create_app


def payload(**extra):
    return {"messages": [{"role": "user", "content": "Hi"}], **extra}


def configure(settings, **options):
    (settings.data_dir.parent / "catalog.json").write_text(json.dumps(options))


def catalogs(settings):
    return [json.loads(p.read_text()) for p in settings.data_dir.parent.glob("catalog-*.json")]


def stopped(settings):
    for row in catalogs(settings):
        with pytest.raises(ProcessLookupError):
            os.kill(row["pid"], 0)


async def test_pages_cache_and_concurrent_refresh(settings, calls, monkeypatch):
    create_app(settings)
    catalog = ModelCatalog(settings)
    snapshots = await asyncio.gather(*(catalog.get() for _ in range(12)))
    assert all(s is snapshots[0] for s in snapshots)
    assert snapshots[0].models == (
        "default-model",
        "configured-model",
        "explicit-model",
        "other-model",
    )
    requests = catalogs(settings)[0]["requests"]
    assert [r["method"] for r in requests] == [
        "initialize",
        "initialized",
        "model/list",
        "model/list",
        "config/read",
    ]
    assert all(
        r["params"]["includeHidden"] is False for r in requests if r["method"] == "model/list"
    )
    catalog._expires = 0
    await asyncio.gather(*(catalog.get() for _ in range(12)))
    assert len(catalogs(settings)) == 2
    assert calls() == []
    stopped(settings)


@pytest.mark.parametrize(
    "environment,configured,requested,expected",
    [
        (None, None, "codex", "default-model"),
        (None, "configured-model", "codex", "configured-model"),
        ("other-model", "configured-model", "codex", "other-model"),
        ("other-model", "configured-model", "explicit-model", "explicit-model"),
    ],
)
def test_priority_and_real_ids(settings, calls, environment, configured, requested, expected):
    configure(settings, configured_model=configured)
    settings = settings.model_copy(update={"model": environment})
    with TestClient(create_app(settings)) as http:
        response = http.post("/v1/chat/completions", json=payload(model=requested)).json()
        assert response["model"] == expected
        cid = response["conversation_id"]
        assert http.get(f"/v1/conversations/{cid}").json()["model"] == expected
        chunks = http.post(
            "/v1/chat/completions", json=payload(model=requested, stream=True, conversation_id=cid)
        ).text
        frames = [json.loads(s[6:]) for s in chunks.splitlines() if s.startswith("data: {")]
        assert all(f["model"] == expected for f in frames)
        for call in calls():
            assert call["model"] == expected
        assert calls()[-1]["resumed"]
    stopped(settings)


@pytest.mark.parametrize("default", [False, True])
def test_rejections_before_conversation_or_sse(settings, calls, default):
    if default:
        configure(settings, configured_model="missing")
    with TestClient(create_app(settings)) as http:
        # Listing remains useful even with an invalid default.
        assert http.get("/v1/models").status_code == 200
        for stream in (False, True):
            response = http.post(
                "/v1/chat/completions",
                json=payload(model="codex" if default else "missing", stream=stream),
            )
            assert response.status_code == (503 if default else 404)
            assert response.headers["content-type"] == "application/json"
            assert response.json()["error"]["param"] == "model"
            assert response.json()["error"]["code"] == (
                "default_model_unavailable" if default else "model_not_found"
            )
        assert http.get("/v1/models/missing").status_code == 404
        assert http.get("/v1/models/hidden-model").status_code == 404
        assert http.get("/v1/conversations").json()["data"] == []
        assert calls() == []
    stopped(settings)


async def test_missing_refresh_and_new_model(settings):
    app = create_app(settings)
    catalog = app.state.catalog
    await catalog.get()
    configure(settings, pages=[[{"model": "new-model", "isDefault": True}]])
    assert await catalog.resolve("new-model") == "new-model"
    assert len(catalogs(settings)) == 2
    results = await asyncio.gather(
        *(catalog.resolve("absent") for _ in range(8)), return_exceptions=True
    )
    assert all(isinstance(r, ModelSelectionError) and r.status == 404 for r in results)
    assert len(catalogs(settings)) == 3
    stopped(settings)


@pytest.mark.parametrize(
    "options",
    [
        {"mode": "invalid"},
        {"mode": "error"},
        {"mode": "exit"},
        {"pages": [[]]},
        {"pages": [[{"model": 2}]]},
        {"pages": [[{"model": "valid"}], [{"model": None}]]},
    ],
)
def test_unavailable_never_partial(settings, calls, options):
    configure(settings, **options)
    with TestClient(create_app(settings)) as http:
        for url in ("/v1/models", "/v1/models/default-model"):
            response = http.get(url)
            assert response.status_code == 503
            assert response.json()["error"]["code"] == "model_catalog_unavailable"
        response = http.post("/v1/chat/completions", json=payload(stream=True))
        assert response.status_code == 503
        assert http.get("/v1/conversations").json()["data"] == []
        assert calls() == []
    stopped(settings)


async def test_timeout_and_cancellation_cleanup(settings, monkeypatch):
    create_app(settings)
    configure(settings, mode="hang")
    monkeypatch.setattr("api.catalog.CATALOG_TIMEOUT_SECONDS", 1)
    with pytest.raises(ModelSelectionError) as error:
        await ModelCatalog(settings).get()
    assert error.value.status == 503
    stopped(settings)
    monkeypatch.setattr("api.catalog.CATALOG_TIMEOUT_SECONDS", 10)
    task = asyncio.create_task(ModelCatalog(settings).get())
    try:
        async with asyncio.timeout(5):
            while len(catalogs(settings)) < 2:  # noqa: ASYNC110 — subprocess startup polling
                await asyncio.sleep(0.01)
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    stopped(settings)


def test_sdk_model_errors_and_resolved_stream(settings):
    with TestClient(create_app(settings)) as http:
        sdk = OpenAI(base_url="http://testserver/v1", api_key="unused", http_client=http)
        assert "default-model" in [m.id for m in sdk.models.list()]
        assert sdk.models.retrieve("default-model").id == "default-model"
        with pytest.raises(NotFoundError) as error:
            sdk.chat.completions.create(
                model="unknown", messages=[{"role": "user", "content": "Hi"}], stream=True
            )
        assert error.value.param == "model"
        chunks = list(
            sdk.chat.completions.create(
                model="codex", messages=[{"role": "user", "content": "Hi"}], stream=True
            )
        )
        assert all(c.model == "default-model" for c in chunks)


@pytest.mark.parametrize(
    "environment,configured,pages",
    [
        ("missing", "configured-model", None),
        (None, "hidden-model", None),
        (None, None, [[{"model": "visible"}]]),
    ],
)
def test_invalid_default_never_falls_back(settings, calls, environment, configured, pages):
    options = {"configured_model": configured}
    if pages is not None:
        options["pages"] = pages
    configure(settings, **options)
    settings = settings.model_copy(update={"model": environment})
    with TestClient(create_app(settings)) as http:
        assert http.get("/v1/models/codex").status_code == 503
        response = http.post("/v1/chat/completions", json=payload())
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "default_model_unavailable"
        assert calls() == []
        assert http.get("/v1/conversations").json()["data"] == []


def test_invalid_continuation_does_not_change_history(settings, calls):
    with TestClient(create_app(settings)) as http:
        cid = http.post("/v1/chat/completions", json=payload()).json()["conversation_id"]
        before = http.get(f"/v1/conversations/{cid}").json()
        for stream in (False, True):
            response = http.post(
                "/v1/chat/completions",
                json=payload(model="missing", conversation_id=cid, stream=stream),
            )
            assert response.status_code == 404
        assert http.get(f"/v1/conversations/{cid}").json() == before
        assert len(calls()) == 1


async def test_expired_catalog_failure_does_not_serve_stale(settings):
    catalog = create_app(settings).state.catalog
    await catalog.get()
    configure(settings, mode="exit")
    catalog._expires = 0
    with pytest.raises(ModelSelectionError) as error:
        await catalog.get()
    assert error.value.code == "model_catalog_unavailable"
    with pytest.raises(ModelSelectionError):
        await catalog.resolve("default-model")
    stopped(settings)


@pytest.mark.parametrize(
    "path,method",
    [
        ("/v1/models", "GET"),
        ("/v1/models/codex", "GET"),
        ("/v1/chat/completions", "POST"),
    ],
)
async def test_disconnect_during_discovery(settings, calls, path, method):
    configure(settings, mode="hang")
    app = create_app(settings)
    disconnected = asyncio.Event()
    delivered = False
    body = json.dumps(payload(stream=True)).encode()
    sent = []

    async def receive():
        nonlocal delivered
        if not delivered:
            delivered = True
            return {"type": "http.request", "body": body, "more_body": False}
        await disconnected.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "headers": [(b"content-type", b"application/json")],
        "client": ("127.0.0.1", 1234),
        "server": ("127.0.0.1", 8000),
    }
    task = asyncio.create_task(app(scope, receive, send))
    async with asyncio.timeout(3):
        while not catalogs(settings):  # noqa: ASYNC110 — subprocess startup polling
            await asyncio.sleep(0.01)
    disconnected.set()
    await asyncio.wait_for(task, 3)
    stopped(settings)
    assert calls() == []
    assert (await app.state.storage.list_conversations(20, 0))["data"] == []
    assert next(m for m in sent if m["type"] == "http.response.start")["status"] == 499
