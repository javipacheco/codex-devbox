import argparse
import os

import uvicorn

from api.config import Settings
from api.main import create_app


def main():
    parser = argparse.ArgumentParser(description="codex-devbox-api HTTP server")
    parser.add_argument("action", nargs="?", choices=["serve"], default="serve")
    parser.parse_args()
    os.umask(0o077)
    settings = Settings.from_env()
    uvicorn.run(
        create_app(settings), host=settings.host, port=settings.port, workers=1, access_log=False
    )


if __name__ == "__main__":
    main()
