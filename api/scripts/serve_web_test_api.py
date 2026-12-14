"""Local synthetic API for browser tests, with a simulated Codex subprocess."""

import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import uvicorn
from pydantic import SecretStr

from api import mcp_routes
from api.config import Settings
from api.main import create_app
from api.remote_mcp import RemoteError


async def synthetic_mcp(url: str) -> dict:
    if url != "https://docs.example.com/mcp":
        raise RemoteError("Unknown synthetic MCP")
    return {"name": "Public Docs", "tools": ["lookup", "fetch"]}


if __name__ == "__main__":
    with TemporaryDirectory(prefix="devbox-web-tests-") as data:
        root = Path(data)
        fixture = Path(__file__).resolve().parents[1] / "tests/fake_codex.py"
        executable = root / "codex-fixture"
        executable.write_text(f"#!{sys.executable}\nROOT = {str(root)!r}\n" + fixture.read_text())
        executable.chmod(0o700)
        (root / "app-server-config.json").write_text('{"replay_resume_usage": true}')
        settings = Settings(
            codex_bin=str(executable),
            data_dir=root / "data",
            python_enabled=False,
            mcp_admin_key=SecretStr("local-web-test-key"),
            cors_origins=("http://127.0.0.1:13000", "http://localhost:13000"),
        )
        mcp_routes.probe = synthetic_mcp
        uvicorn.run(create_app(settings), host="127.0.0.1", port=18000, access_log=False)
