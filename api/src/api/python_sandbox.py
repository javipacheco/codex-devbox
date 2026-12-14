"""Linux-only Python sandbox; fail closed, never fall back to host execution."""

import asyncio
import base64
import json
import re
import sys
import tempfile
from pathlib import Path

from api.codex_common import stop_process
from api.config import Settings

MAX_REPLY = 15 * 1024 * 1024


class SandboxError(Exception):
    pass


class Sandbox:
    def __init__(self, settings: Settings):
        self.settings = settings

    async def run(self, code: str, inputs: list[dict]) -> dict:
        if not (self.settings.python_runtime / "pyvenv.cfg").is_file():  # noqa: ASYNC240
            raise SandboxError("A dedicated Python virtual environment is required")
        if sys.platform != "linux":
            raise SandboxError("Python sandbox requires Linux")
        with tempfile.TemporaryDirectory(
            prefix="python-input-", dir=self.settings.data_dir
        ) as temporary:
            root = Path(temporary)
            for item in inputs:
                if not re.fullmatch(r"file-[a-f0-9]{32}", item["id"]):
                    raise SandboxError("Invalid sandbox input ID")
                from api.files import Files

                Files.filename(item["name"], output=True)
                folder = root / item["id"]
                folder.mkdir(mode=0o700)
                (folder / item["name"]).write_bytes(base64.b64decode(item["data"], validate=True))
            return await self._run(code, root)

    async def _run(self, code: str, inputs: Path) -> dict:
        runtime = self.settings.python_runtime
        command = [
            self.settings.python_bwrap,
            "--die-with-parent",
            "--new-session",
            "--unshare-all",
            "--cap-drop",
            "ALL",
            "--clearenv",
            "--ro-bind",
            "/usr/lib",
            "/usr/lib",
            "--ro-bind",
            "/lib",
            "/lib",
        ]
        executable = Path("/usr/bin/python3").resolve()  # noqa: ASYNC240 — fixed runtime
        command += [
            "--ro-bind",
            str(executable),
            str(executable),
            "--symlink",
            executable.name,
            "/usr/bin/python3",
        ]
        if Path("/usr/share/fonts").exists():  # noqa: ASYNC240 — fixed font data
            command += ["--ro-bind", "/usr/share/fonts", "/usr/share/fonts"]
        if Path("/lib64").exists():  # noqa: ASYNC240 — fixed runtime mounts
            command += ["--ro-bind", "/lib64", "/lib64"]
        if Path("/etc/fonts").exists():  # noqa: ASYNC240 — fixed runtime mounts
            command += ["--ro-bind", "/etc/fonts", "/etc/fonts"]
        command += [
            "--ro-bind",
            str(runtime),
            "/runtime",
            "--ro-bind",
            str(Path(__file__).with_name("python_worker.py")),
            "/runner.py",
            "--dev",
            "/dev",
            "--size",
            str(64 * 1024 * 1024),
            "--tmpfs",
            "/work",
            "--size",
            str(16 * 1024 * 1024),
            "--tmpfs",
            "/tmp",
            "--ro-bind",
            str(inputs),
            "/input",
            "--chdir",
            "/work",
            "--setenv",
            "HOME",
            "/tmp",
            "--setenv",
            "MPLCONFIGDIR",
            "/tmp/matplotlib",
            "--setenv",
            "OPENBLAS_NUM_THREADS",
            "1",
            "--setenv",
            "OMP_NUM_THREADS",
            "1",
            "--setenv",
            "MKL_NUM_THREADS",
            "1",
            "--setenv",
            "PYTHONDONTWRITEBYTECODE",
            "1",
            "--remount-ro",
            "/dev",
            "--remount-ro",
            "/",
            "--",
            "/runtime/bin/python",
            "-I",
            "/runner.py",
        ]
        try:
            process = await asyncio.create_subprocess_exec(
                *command,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
                env={"PATH": "/usr/bin:/bin"},
                start_new_session=True,
            )
        except OSError:
            raise SandboxError("Could not start Python sandbox") from None
        try:
            payload = json.dumps({"code": code}).encode()
            async with asyncio.timeout(30):

                async def write():
                    process.stdin.write(payload)
                    await process.stdin.drain()
                    process.stdin.close()

                async def read():
                    data = bytearray()
                    while block := await process.stdout.read(65536):
                        data.extend(block)
                        if len(data) > MAX_REPLY:
                            raise SandboxError("Sandbox reply exceeds limit")
                    return data

                _, data = await asyncio.gather(write(), read())
                await process.wait()
            if process.returncode:
                raise SandboxError("Python sandbox failed")
            result = json.loads(data)
            if result.get("infrastructure_error"):
                raise SandboxError("Python security filter unavailable")
            if result["status"] not in ("completed", "failed"):
                raise ValueError("Invalid sandbox status")
            for field in ("stdout", "stderr"):
                if not isinstance(result[field], str) or len(result[field].encode()) > 65536:
                    raise ValueError("Invalid sandbox output")
            return result
        except TimeoutError:
            return {
                "status": "failed",
                "stdout": "",
                "stderr": "Python execution timed out",
                "stdout_truncated": False,
                "stderr_truncated": False,
                "duration_ms": 30000,
                "exit_code": None,
                "outputs": [],
            }
        except (ValueError, KeyError, TypeError, OSError):
            raise SandboxError("Invalid Python sandbox response") from None
        finally:
            await stop_process(process)

    async def check(self):
        probe = """
import os, socket, subprocess
assert not os.path.exists('/home/codex/.codex/auth.json')
assert not os.path.exists('/proc/1/environ')
attempts = [lambda: socket.socket(), lambda: os.fork(),
            lambda: subprocess.run(['/usr/bin/true'])]
for attempt in attempts:
    try:
        attempt()
    except (OSError, PermissionError):
        pass
    else:
        raise AssertionError('Isolation check failed')
try:
    open('/input/forbidden', 'w')
except OSError:
    pass
else:
    raise AssertionError('Inputs are writable')
plt.plot([1, 2], [3, 4])
plt.savefig('/work/out/check.png')
print('sandbox-ok')
"""
        result = await self.run(probe, [])
        if (
            result["status"] != "completed"
            or result["stdout"].strip() != "sandbox-ok"
            or not result["outputs"]
        ):
            raise SandboxError("Python sandbox self-test failed")
        if not base64.b64decode(result["outputs"][0]["data"]).startswith(b"\x89PNG"):
            raise SandboxError("Python graphics self-test failed")
