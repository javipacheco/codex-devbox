"""Independent static frontend service. No API imports or private data access."""

import os
from pathlib import Path
from urllib.parse import urlsplit

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, JSONResponse


def create_app(dist: Path | None = None) -> FastAPI:
    root = (dist or Path(__file__).resolve().parents[1] / "dist").resolve()
    if not (root / "index.html").is_file():
        raise RuntimeError("Frontend build missing")
    base = os.environ.get("CODEX_WEB_API_BASE_URL", "http://localhost:8000/v1").rstrip("/")
    url = urlsplit(base)
    if (
        url.scheme not in ("http", "https")
        or not url.hostname
        or url.username
        or url.password
        or url.query
        or url.fragment
        or not url.path.endswith("/v1")
        or any(char.isspace() or ord(char) < 32 for char in base)
        or any(char in base for char in "?#\\")
    ):
        raise ValueError("Set an absolute API URL ending in /v1 without credentials or query")
    _ = url.port
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.get("/config.json")
    def config():
        return JSONResponse({"api_base_url": base}, headers={"Cache-Control": "no-store"})

    @app.get("/{path:path}")
    def frontend(path: str):
        target = (root / path).resolve()
        if not target.is_relative_to(root):
            raise HTTPException(404, "Not found")
        if not target.is_file():
            if path.startswith("assets/") or "." in Path(path).name:
                raise HTTPException(404, "Not found")
            target = root / "index.html"
        cache = (
            "public, max-age=31536000, immutable"
            if target.parent == root / "assets"
            else "no-store"
        )
        return FileResponse(
            target,
            headers={
                "Cache-Control": cache,
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": "no-referrer",
                "Content-Security-Policy": (
                    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                    "connect-src http: https:; img-src 'self' data:; object-src 'none'; "
                    "base-uri 'none'; frame-ancestors 'none'"
                ),
            },
        )

    return app


if __name__ == "__main__":
    uvicorn.run(
        create_app(),
        host=os.environ.get("CODEX_WEB_HOST", "0.0.0.0"),
        port=int(os.environ.get("CODEX_WEB_PORT", "3000")),
        access_log=False,
    )
