"""Per-turn MCP broker and authoritative execution events."""

import asyncio
import base64
import hashlib
import json
import shutil
import tempfile
from contextlib import asynccontextmanager, suppress
from pathlib import Path

import anyio

from api.codex_common import Activity
from api.files import FileError, Files
from api.python_sandbox import Sandbox, SandboxError


class PythonTurn:
    def __init__(self, manager, cid):
        self.manager, self.cid = manager, cid
        self.events = asyncio.Queue()
        self.artifacts = []
        self.calls = 0
        self.tasks = set()
        self.fatal = False
        self.socket_path = ""

    async def handle(self, reader, writer):
        task = asyncio.current_task()
        self.tasks.add(task)
        try:
            request = json.loads(await reader.readline())
            if not isinstance(request, dict) or set(request) != {"code"}:
                raise ValueError("Invalid tool arguments")
            code = request["code"]
            if not isinstance(code, str) or not code.strip() or len(code.encode()) > 32768:
                raise ValueError("Invalid Python code")
            self.calls += 1
            if self.calls > 3:
                result = {"status": "failed", "error": "Python call limit reached (3 per turn)"}
            else:
                result = await self.execute(code)
        except asyncio.CancelledError:
            writer.close()
            self.tasks.discard(task)
            raise
        except (ValueError, KeyError, TypeError):
            result = {"status": "failed", "error": "Invalid Python arguments"}
        except Exception:
            self.fatal = True
            result = {"status": "failed", "error": "Python execution infrastructure unavailable"}
        try:
            writer.write((json.dumps(result) + "\n").encode())
            await writer.drain()
        except (OSError, ConnectionError):
            pass
        finally:
            writer.close()
            with suppress(OSError):
                await writer.wait_closed()
            self.tasks.discard(task)

    async def execute(self, code):
        manager = self.manager
        async with manager.semaphore:
            rid = manager.files.begin_run(self.cid)
            await self.events.put(
                Activity(
                    {
                        "type": "item.started",
                        "item": {
                            "id": rid,
                            "type": "python_execution",
                            "code": code,
                            "status": "in_progress",
                        },
                    }
                )
            )
            try:
                manager.files.touch(self.cid)
                inputs = []
                for item in manager.files.list(self.cid):
                    metadata, data = manager.files.read(self.cid, item["id"])
                    inputs.append({**metadata, "data": base64.b64encode(data).decode()})
                outcome = await manager.sandbox.run(code, inputs)
                outputs = outcome.pop("outputs")
                artifacts = []
                if outcome["status"] == "completed":
                    try:
                        artifacts = manager.files.import_outputs(self.cid, outputs)
                    except FileError as exc:
                        outcome.update(status="failed", stderr=str(exc), error=exc.code)
                result = {"id": rid, **outcome, "artifacts": artifacts}
                self.artifacts.extend(artifacts)
                manager.files.finish_run(rid, outcome["status"], json.dumps(result))
                await self.events.put(
                    Activity(
                        {"type": "item.completed", "item": {"type": "python_execution", **result}}
                    )
                )
                return result
            except asyncio.CancelledError:
                manager.files.finish_run(rid, "interrupted")
                raise
            except Exception:
                manager.files.finish_run(rid, "infrastructure_error")
                await self.events.put(
                    Activity(
                        {
                            "type": "item.completed",
                            "item": {
                                "id": rid,
                                "type": "python_execution",
                                "status": "failed",
                                "error": "Python infrastructure unavailable",
                            },
                        }
                    )
                )
                raise


class PythonTools:
    def __init__(self, files: Files, sandbox: Sandbox):
        self.files, self.sandbox = files, sandbox
        self.semaphore = asyncio.Semaphore(2)
        suffix = hashlib.sha256(str(files.storage.path).encode()).hexdigest()[:10]
        self.socket_prefix = "cda-" + suffix + "-"

    def recover(self):
        for path in Path("/tmp").glob(self.socket_prefix + "*"):
            if path.is_symlink():
                path.unlink()
            elif path.is_dir():
                shutil.rmtree(path)

    @asynccontextmanager
    async def turn(self, cid):
        session = PythonTurn(self, cid)
        # Short private paths also work on macOS, where AF_UNIX paths are limited.
        with tempfile.TemporaryDirectory(prefix=self.socket_prefix, dir="/tmp") as directory:
            session.socket_path = str(Path(directory) / "python.sock")
            server = await asyncio.start_unix_server(
                session.handle, path=session.socket_path, limit=256 * 1024
            )
            try:
                yield session
            finally:
                with anyio.CancelScope(shield=True):
                    server.close()
                    tasks = list(session.tasks)
                    for task in tasks:
                        task.cancel()
                    await asyncio.gather(*tasks, return_exceptions=True)
                    await server.wait_closed()
        if session.fatal:
            raise SandboxError("Python execution infrastructure unavailable")
