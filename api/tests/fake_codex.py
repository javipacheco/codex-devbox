"""Offline CLI fixture. Its private copy receives a ROOT constant from conftest."""

import json
import os
import subprocess
import sys
import time
import tomllib
from pathlib import Path
from uuid import uuid4

root = Path(ROOT)  # noqa: F821
args = sys.argv[1:]
app_server = "app-server" in args and "--strict-config" in args
turn_id = str(uuid4())
thread = None
turn_params = {}
resumed = False


def write_json(message):
    print(json.dumps(message), flush=True)


def save(path, data):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data))
    temporary.replace(path)


if app_server:
    options = root / "app-server-config.json"
    overrides = json.loads(options.read_text()) if options.exists() else {}
    config = {}
    for i, flag in enumerate(args):
        if flag == "-c":
            config.update(tomllib.loads(args[i + 1]))
    config["features"] = {args[i + 1]: False for i, flag in enumerate(args) if flag == "--disable"}
    config.update(overrides.get("config", {}))
    previous_usage = None
    for line in sys.stdin:
        request = json.loads(line)
        method = request["method"]
        if method == "initialized":
            continue
        params = request["params"]
        if method == "initialize":
            result = {}
        elif method == "config/read":
            result = {"config": config}
        elif method in ("thread/start", "thread/resume"):
            resumed = method == "thread/resume"
            thread = params["threadId"] if resumed else str(uuid4())
            assert params.get("excludeTurns", False) == resumed
            assert params["cwd"] == os.getcwd()
            assert params["sandbox"] == "read-only"
            assert params["approvalPolicy"] == "never"
            result = {
                "thread": {"id": thread},
                "approvalPolicy": "never",
                "sandbox": {"type": "readOnly"},
                "cwd": os.getcwd(),
                "modelProvider": "openai",
                **overrides.get("thread", {}),
            }
            if resumed and overrides.get("replay_resume_usage"):
                previous_usage = {
                    "method": "thread/tokenUsage/updated",
                    "params": {
                        "threadId": thread,
                        "turnId": str(uuid4()),
                        "tokenUsage": {"total": {"inputTokens": 999, "outputTokens": 99}},
                    },
                }
        else:
            assert method == "turn/start"
            assert params["threadId"] == thread
            assert params["cwd"] == os.getcwd()
            assert params["sandboxPolicy"] == {"type": "readOnly"}
            assert params["approvalPolicy"] == "never"
            assert len(params["input"]) == 1 and params["input"][0]["type"] == "text"
            turn_params = params
            prompt = params["input"][0]["text"]
            write_json({"id": request["id"], "result": {"turn": {"id": turn_id}}})
            if previous_usage:
                write_json(previous_usage)
            break
        write_json({"id": request["id"], "result": result})
        if method == "thread/resume" and previous_usage:
            write_json(previous_usage)
    else:
        sys.exit(0)
elif "app-server" in args:
    control = root / "catalog.json"
    options = json.loads(control.read_text()) if control.exists() else {}
    path = root / f"catalog-{uuid4()}.json"
    log = {"pid": os.getpid(), "args": args, "requests": []}
    for line in sys.stdin:
        request = json.loads(line)
        log["requests"].append(request)
        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(log))
        temporary.replace(path)
        if "id" not in request:
            continue
        mode = options.get("mode")
        if mode == "hang":
            time.sleep(60)
        if mode == "invalid":
            print("invalid-json", flush=True)
            continue
        if mode == "exit":
            sys.exit(1)
        method = request["method"]
        if method == "initialize":
            result = {}
        elif method == "model/list":
            pages = options.get(
                "pages",
                [
                    [{"model": "default-model", "isDefault": True}, {"model": "configured-model"}],
                    [
                        {"model": "explicit-model"},
                        {"model": "other-model"},
                        {"model": "default-model"},
                        {"model": "hidden-model", "hidden": True},
                    ],
                ],
            )
            page = int(request["params"].get("cursor", "0"))
            result = {
                "data": pages[page],
                "nextCursor": str(page + 1) if page + 1 < len(pages) else None,
            }
        else:
            result = {"config": {"model": options.get("configured_model")}}
        response = {"id": request["id"], "result": result}
        if mode == "error":
            response = {"id": request["id"], "error": {"message": "private error"}}
        print(json.dumps(response), flush=True)
    sys.exit(0)

if not app_server:
    prompt = sys.stdin.read()
    resumed = "resume" in args
    thread = args[-2] if resumed else str(uuid4())
assert prompt.startswith("<api_instructions>\n")
assert prompt.endswith("\n</conversation_messages>")
for tag in ("api_instructions", "conversation_messages"):
    assert prompt.count("<" + tag + ">") == prompt.count("</" + tag + ">") == 1
instructions = prompt.split("<api_instructions>\n", 1)[1].split("\n</api_instructions>", 1)[0]
messages = json.loads(
    prompt.split("<conversation_messages>\n", 1)[1].rsplit("\n</conversation_messages>", 1)[0]
)
last = messages[-1]["content"]
call_path = root / f"call-{uuid4()}.json"
call = {
    "args": args,
    "backend": "app-server" if app_server else "exec",
    "resumed": resumed,
    "model": turn_params.get("model")
    if app_server
    else (args[args.index("--model") + 1] if "--model" in args else None),
    "effort": turn_params.get("effort"),
    "messages": messages,
    "instructions": instructions,
    "prompt": prompt,
    "thread": thread,
    "pid": os.getpid(),
    "cwd": os.getcwd(),
    "started": time.monotonic(),
    "secret_inherited": "FAKE_SECRET" in os.environ,
}
save(call_path, call)
if last == "SLOW":
    time.sleep(0.25)
if last in ("FAIL", "AUTH_ERROR"):
    print("private stderr including a token", file=sys.stderr)
    sys.exit(1)
if last == "BAD_JSON":
    print("not-json")
    sys.exit(0)


def notify(method, **params):
    write_json({"method": method, "params": {"threadId": thread, **params}})


answer_prefix = ""


def emit(event):
    global answer_prefix
    if not app_server:
        write_json(event)
        return
    kind = event["type"]
    if kind == "thread.started":
        return
    if kind == "turn.started":
        notify("turn/started", turn={"id": turn_id, "status": "inProgress"})
    elif kind == "turn.failed":
        notify("turn/completed", turn={"id": turn_id, "status": "failed", "error": event["error"]})
    elif kind == "turn.completed":
        usage = event["usage"]
        notify(
            "thread/tokenUsage/updated",
            turnId=turn_id,
            tokenUsage={
                "total": {
                    "inputTokens": usage["input_tokens"],
                    "outputTokens": usage["output_tokens"],
                    "cachedInputTokens": usage["cached_input_tokens"],
                }
            },
        )
        notify("turn/completed", turn={"id": turn_id, "status": "completed", "items": []})
    else:
        item = event["item"].copy()
        if item["type"] == "web_search":
            # The App Server protocol supplies web item start and completion.
            if kind == "item.updated":
                return
            item["type"] = "webSearch"
            if item["action"]["type"] == "find_in_page":
                item["action"]["type"] = "findInPage"
        elif item["type"] == "agent_message":
            item["type"] = "agentMessage"
            delta = item["text"][len(answer_prefix) :]
            if delta:
                notify("item/agentMessage/delta", turnId=turn_id, itemId=item["id"], delta=delta)
                answer_prefix = item["text"]
            if kind == "item.updated":
                return
        notify(kind.replace(".", "/"), turnId=turn_id, item=item)


def wait_for_interrupt():
    if not app_server:
        time.sleep(60)
        return
    interrupt = json.loads(sys.stdin.readline())
    assert interrupt["method"] == "turn/interrupt"
    assert interrupt["params"] == {"threadId": thread, "turnId": turn_id}
    call["interrupted"] = True
    save(call_path, call)
    write_json({"id": interrupt["id"], "result": {}})
    notify("turn/completed", turn={"id": turn_id, "status": "interrupted"})
    sys.stdin.read()
    sys.exit(0)


emit({"type": "thread.started", "thread_id": str(uuid4()) if last == "WRONG_THREAD" else thread})
emit({"type": "turn.started"})
if app_server and last.startswith("PUBLIC_MCP"):
    name, server = next(
        (name, server) for name, server in config["mcp_servers"].items() if name.startswith("mcp_")
    )
    tool = "unapproved" if last == "PUBLIC_MCP_DENIED" else server["enabled_tools"][0]
    item = {
        "type": "mcpToolCall",
        "id": "public-tool",
        "server": name,
        "tool": tool,
        "status": "inProgress",
        "arguments": {"query": "synthetic private arguments"},
    }
    notify("item/started", turnId=turn_id, item=item)
    if last.startswith("PUBLIC_MCP_WAIT"):
        time.sleep(1)
    item["status"] = "completed"
    item["result"] = {"content": [{"text": "synthetic private result"}]}
    if last == "PUBLIC_MCP_ERROR":
        item["status"] = "failed"
        item["error"] = {"message": "synthetic private MCP error"}
    notify("item/completed", turnId=turn_id, item=item)
if last == "HANG":
    wait_for_interrupt()
if last == "WRONG_THREAD" and app_server:
    thread = str(uuid4())
if last == "TURN_FAILED":
    emit({"type": "turn.failed", "error": {"message": "private provider detail"}})
    sys.exit(0)
emit({"type": "item.completed", "item": {"id": "reason", "type": "reasoning", "text": "private"}})
state = root / f"thread-{thread}.json"
history = json.loads(state.read_text()) if state.exists() else []
history += messages
state.write_text(json.dumps(history))
if last in ("WEB", "WEB_WAIT", "WEB_FAIL"):
    emit(
        {
            "type": "item.started",
            "item": {
                "id": "search-1",
                "type": "web_search",
                "query": "FastAPI releases",
                "action": {"type": "search", "queries": ["FastAPI releases"]},
                "results": [{"text": "private search payload"}],
                "headers": {"Authorization": "private credential"},
            },
        }
    )
    if last == "WEB_WAIT":
        deadline = time.monotonic() + 5
        while not (root / "release-search").exists():
            if time.monotonic() > deadline:
                sys.exit(1)
            time.sleep(0.01)
    if last == "WEB_FAIL":
        emit({"type": "turn.failed", "error": {"message": "private tool error"}})
        sys.exit(1)
    emit(
        {
            "type": "item.updated",
            "item": {
                "id": "search-1",
                "type": "web_search",
                "query": "FastAPI releases",
                "action": {
                    "type": "open_page",
                    "url": "https://fastapi.tiangolo.com/release-notes/",
                },
            },
        }
    )
    emit(
        {
            "type": "item.completed",
            "item": {
                "id": "search-1",
                "type": "web_search",
                "query": "FastAPI releases",
                "action": {
                    "type": "find_in_page",
                    "url": "https://fastapi.tiangolo.com/release-notes/",
                    "pattern": "release",
                    "text": "private page content",
                },
            },
        }
    )
    for tool in ("command_execution", "mcp_tool_call", "file_change"):
        emit(
            {
                "type": "item.completed",
                "item": {
                    "id": "unrelated",
                    "type": tool,
                    "command": "private command",
                    "aggregated_output": "private output",
                    "result": "private result",
                },
            }
        )

python_result = None
if last.startswith("PYTHON"):
    config = next(tomllib.loads(a) for a in args if a.startswith("mcp_servers={python="))
    bridge = config["mcp_servers"]["python"]
    child = subprocess.Popen(
        [bridge["command"], *bridge["args"]],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )

    def rpc(i, method, params):
        child.stdin.write(
            json.dumps({"jsonrpc": "2.0", "id": i, "method": method, "params": params}) + "\n"
        )
        child.stdin.flush()
        return json.loads(child.stdout.readline())["result"]

    rpc(1, "initialize", {"protocolVersion": "2024-11-05"})
    assert rpc(2, "tools/list", {})["tools"][0]["name"] == "run_python"
    repeats = 4 if last == "PYTHON_LIMIT" else 1
    for i in range(repeats):
        python_result = rpc(
            3 + i, "tools/call", {"name": "run_python", "arguments": {"code": "print(6 * 7)"}}
        )["structuredContent"]
    child.stdin.close()
    child.wait()
    if last == "PYTHON_FAILCHAT":
        sys.exit(1)

answer = "Hello! " + last
if last.startswith("PUBLIC_MCP_WAIT"):
    answer = (
        "Available endpoints:\n\n"
        "| Method | Endpoint | Purpose |\n"
        "| --- | --- | --- |\n"
        "| POST | `/responses` | Generate a response |\n"
        "| GET | `/models` | List models |"
    )

if python_result is not None:
    answer = json.dumps(python_result)
if last == "RECALL":
    answer = " | ".join(m["content"] for m in history if m["role"] == "user")
if last == "DELTA":
    emit(
        {
            "type": "item.updated",
            "item": {"id": "answer", "type": "agent_message", "text": "Hello! "},
        }
    )
if last == "LONG":
    answer = "x" * 20_000
if last == "INCOMPLETE":
    sys.exit(0)
emit({"type": "item.completed", "item": {"id": "answer", "type": "agent_message", "text": answer}})
if last == "TEXT_THEN_HANG":
    wait_for_interrupt()
if last == "CRASH_AFTER_TEXT":
    sys.exit(1)
emit(
    {
        "type": "turn.completed",
        "usage": {"input_tokens": 12, "output_tokens": 4, "cached_input_tokens": 3},
    }
)
call["finished"] = time.monotonic()
save(call_path, call)

if app_server:
    sys.stdin.read()
    if last == "CRASH_AFTER_COMPLETION":
        sys.exit(1)
