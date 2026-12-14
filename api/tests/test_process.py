import asyncio
import json
import os
from contextlib import aclosing
from time import monotonic

import pytest
from fastapi.testclient import TestClient

from api.codex import CodexRunner
from api.codex_common import CodexError
from api.main import create_app
from api.schemas import Message


def assert_stopped(pid):
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_timeout_stops_process_and_retains_recoverable_id(settings, calls):
    settings = settings.model_copy(update={"timeout_seconds": 0.75})
    start = monotonic()
    with TestClient(create_app(settings)) as http:
        r = http.post(
            "/v1/chat/completions", json={"messages": [{"role": "user", "content": "HANG"}]}
        )
        assert r.status_code == 504
        cid = r.headers["X-Conversation-ID"]
        row = http.get(f"/v1/conversations/{cid}").json()
        assert row["messages"] == [] and row["last_turn_incomplete"]
    assert monotonic() - start < 3
    assert calls()[-1]["interrupted"]
    assert_stopped(calls()[-1]["pid"])


async def test_runner_cancellation_reaps_process(settings, calls):
    settings.workspace.mkdir(parents=True)
    runner = CodexRunner(settings)

    async def consume():
        async with aclosing(
            runner.stream(
                [Message(role="user", content="HANG")], thread_id=None, model=None, effort=None
            )
        ) as events:
            async for _ in events:
                pass

    task = asyncio.create_task(consume())
    async with asyncio.timeout(3):
        while not calls():  # noqa: ASYNC110 — wait for external process fixture
            await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert_stopped(calls()[0]["pid"])


@pytest.mark.parametrize("stream", [False, True])
async def test_http_disconnect_cancels_cli(settings, calls, stream):
    app = create_app(settings)
    body = json.dumps(
        {"messages": [{"role": "user", "content": "HANG"}], "stream": stream}
    ).encode()
    delivered = False
    disconnected = asyncio.Event()
    sent = []

    async def receive():
        nonlocal delivered
        if not delivered:
            delivered = True
            return {"type": "http.request", "body": body, "more_body": False}
        if disconnected.is_set():
            return {"type": "http.disconnect"}
        await disconnected.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        sent.append(message)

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
    async with asyncio.timeout(3):
        while not calls():  # noqa: ASYNC110 — wait for external process fixture
            await asyncio.sleep(0.01)
    disconnected.set()
    await asyncio.wait_for(task, 3)
    assert calls()[0]["interrupted"]
    assert_stopped(calls()[0]["pid"])
    rows = await app.state.storage.list_conversations(20, 0)
    row = await app.state.storage.get(rows["data"][0]["id"])
    assert row["pending"] and row["messages"] == []


async def test_missing_executable(settings):
    settings = settings.model_copy(update={"codex_bin": "/not-installed/codex"})
    settings.workspace.mkdir(parents=True)
    async with aclosing(
        CodexRunner(settings).stream(
            [Message(role="user", content="hi")], thread_id=None, model=None, effort=None
        )
    ) as events:
        with pytest.raises(CodexError, match="Could not start"):
            await anext(events)


async def test_cancelled_storage_write_finishes_before_lock_can_be_released(settings):
    import threading

    from api.storage import Storage

    storage = Storage(settings.database)
    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()

    def write():
        started.set()
        release.wait(timeout=3)
        finished.set()

    task = asyncio.create_task(storage._write(write))
    await asyncio.to_thread(started.wait, 3)
    task.cancel()
    await asyncio.sleep(0.01)
    assert not task.done()
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert finished.is_set()


async def test_broken_stream_send_closes_suspended_iterator(settings, calls):
    app = create_app(settings)
    body = json.dumps(
        {"messages": [{"role": "user", "content": "TEXT_THEN_HANG"}], "stream": True}
    ).encode()
    delivered = False
    never = asyncio.Event()

    async def receive():
        nonlocal delivered
        if not delivered:
            delivered = True
            return {"type": "http.request", "body": body, "more_body": False}
        await never.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.body" and b"TEXT_THEN_HANG" in message["body"]:
            raise OSError("Client connection lost")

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
    with pytest.raises((OSError, ExceptionGroup)):
        await asyncio.wait_for(app(scope, receive, send), 3)
    assert_stopped(calls()[0]["pid"])
    assert app.state.service.locks.entries == {}
