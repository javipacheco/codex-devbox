"""Offline sandbox self-test; never calls Codex."""

import argparse
import asyncio
import tempfile
from pathlib import Path

from api.config import Settings
from api.python_sandbox import Sandbox


def main():
    parser = argparse.ArgumentParser(
        description="Validate the Linux Python sandbox without inference"
    )
    parser.add_argument("--runtime", required=True, type=Path)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="cda-selftest-") as temporary:
        settings = Settings(data_dir=Path(temporary), python_runtime=args.runtime.resolve())
        asyncio.run(Sandbox(settings).check())
    print("Python sandbox self-test passed (no model calls).")


if __name__ == "__main__":
    main()
