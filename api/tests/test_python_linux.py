"""Opt-in real isolation checks. Never invokes Codex or a model."""

import asyncio
import base64
import os
import sys
from pathlib import Path

import pytest

from api.config import Settings
from api.python_sandbox import Sandbox

pytestmark = pytest.mark.skipif(
    sys.platform != "linux" or os.environ.get("CODEX_DEVBOX_TEST_SANDBOX") != "1",
    reason="Requires Linux, installed sandbox runtime and explicit offline isolation opt-in",
)


@pytest.fixture
def sandbox(tmp_path):
    runtime = Path(os.environ["CODEX_DEVBOX_TEST_RUNTIME"])
    return Sandbox(
        Settings(
            data_dir=tmp_path,
            python_runtime=runtime,
            python_bwrap=os.environ.get("CODEX_DEVBOX_TEST_BWRAP", "/usr/bin/bwrap"),
        )
    )


async def test_real_preflight(sandbox):
    await sandbox.check()


async def test_real_analysis_plot_and_saved_script(sandbox):
    fid = "file-" + "a" * 32
    inputs = [
        {"id": fid, "name": "data.csv", "data": base64.b64encode(b"x,y\n1,2\n3,4\n").decode()}
    ]
    result = await sandbox.run(
        f"df=pd.read_csv('/input/{fid}/data.csv')\nprint(df.y.sum())\nplt.plot(df.x,df.y)\nplt.savefig('/work/out/chart.png')\nopen('/work/out/reuse.py','w').write('print(123)')",
        inputs,
    )
    assert result["status"] == "completed", result
    assert result["stdout"].strip() == "6"
    assert any(
        o["name"] == "chart.png" and base64.b64decode(o["data"]).startswith(b"\x89PNG")
        for o in result["outputs"]
    )
    script = next(o for o in result["outputs"] if o["name"] == "reuse.py")
    result = await sandbox.run(
        f"import runpy\nrunpy.run_path('/input/{fid}/reuse.py')", [{**script, "id": fid}]
    )
    assert result["stdout"].strip() == "123"


async def test_real_private_inputs_and_syscall_boundaries(sandbox, tmp_path):
    secret = tmp_path / "outside-secret.txt"
    secret.write_text("synthetic-secret")
    fid = "file-" + "b" * 32
    code = f"""
import os, socket, subprocess, sys
assert not os.path.exists({str(secret)!r})
assert not os.path.exists('/home/codex/.codex/auth.json')
assert not os.path.exists('/proc/1/root')
assert 'FAKE_SECRET' not in os.environ
try:
    open('/dev/unbounded','w').write('x')
except OSError:
    pass
else:
    raise AssertionError('/dev is writable')
for operation in [lambda: os.fork(), lambda: socket.socket(),
                  lambda: subprocess.run([sys.executable,'-c','print(1)'])]:
    try:
        operation()
    except OSError:
        pass
    else:
        raise AssertionError('Forbidden syscall succeeded')
try:
    open('/input/{fid}/data.txt','w').write('modified')
except OSError:
    pass
else:
    raise AssertionError('Input was writable')
print('isolated')
"""
    result = await sandbox.run(
        code, [{"id": fid, "name": "data.txt", "data": base64.b64encode(b"input").decode()}]
    )
    assert result["status"] == "completed", result
    assert result["stdout"].strip() == "isolated"


async def test_real_stdout_errors_and_symlinks(sandbox):
    result = await sandbox.run("print('x'*100000)\nraise ValueError('synthetic')", [])
    assert result["status"] == "failed"
    assert result["stdout_truncated"] and len(result["stdout"]) == 16384
    assert "synthetic" in result["stderr"]
    result = await sandbox.run("import os\nos.symlink('/runner.py','/work/out/leak.txt')", [])
    assert result["status"] == "failed" and result["outputs"] == []


async def test_real_memory_cpu_disk_and_wall_limits(sandbox):
    result = await sandbox.run("a=bytearray(2*1024**3)", [])
    assert result["status"] == "failed" and "MemoryError" in result["stderr"]
    result = await sandbox.run("while True: pass", [])
    assert result["status"] == "failed"
    result = await sandbox.run(
        "for i in range(10):\n open(f'/work/{i}.bin','wb').write(b'x'*(9*1024*1024))", []
    )
    assert result["status"] == "failed"
    result = await sandbox.run("import time\ntime.sleep(60)", [])
    assert result["status"] == "failed" and "timed out" in result["stderr"]


async def test_real_cancellation_reaps_processes(sandbox, monkeypatch):
    started = asyncio.Event()
    processes = []
    original = asyncio.create_subprocess_exec

    async def spawn(*args, **kwargs):
        process = await original(*args, **kwargs)
        processes.append(process)
        started.set()
        return process

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    task = asyncio.create_task(sandbox.run("import time\ntime.sleep(60)", []))
    await started.wait()
    await asyncio.sleep(0.2)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert processes[0].returncode is not None
    assert list(sandbox.settings.data_dir.iterdir()) == []
