import json
import sys
from pathlib import Path

import pytest

from api.config import Settings


@pytest.fixture
def settings(tmp_path):
    fixture = Path(__file__).with_name("fake_codex.py").read_text()
    executable = tmp_path / "codex-fixture"
    executable.write_text(f"#!{sys.executable}\nROOT = {str(tmp_path)!r}\n" + fixture)
    executable.chmod(0o700)
    return Settings(codex_bin=str(executable), data_dir=tmp_path / "data", timeout_seconds=5)


@pytest.fixture
def calls(settings):
    def read():
        rows = [json.loads(p.read_text()) for p in settings.data_dir.parent.glob("call-*.json")]
        return sorted(rows, key=lambda row: row["started"])

    return read
