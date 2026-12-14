"""Persistent catalog of approved public MCPs and its administration routes."""

import json
import secrets
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, FastAPI, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.security import APIKeyHeader
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from api.documentation import ErrorResponse
from api.remote_mcp import RemoteError, probe

EXAMPLE = {"id": "5b2ae29a-be54-4510-9e45-0711d4b0d7b6", "name": "Microsoft Learn"}
ADMIN_EXAMPLE = {
    **EXAMPLE,
    "transport": "streamable-http",
    "url": "https://learn.microsoft.com/api/mcp",
    "tools": ["microsoft_docs_search"],
}
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]


class McpError(Exception):
    def __init__(self, status: int, code: str, message: str, param: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.param = param


class McpSummary(BaseModel):
    id: UUID
    name: str


class McpConnection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=1, max_length=2048, description="Public Streamable HTTP URL.")


class McpSave(McpConnection):
    name: Name
    tools: list[str] = Field(min_length=1, max_length=256, description="Approved tool names.")


class McpProbe(BaseModel):
    name: str
    tools: list[str]


class McpEntry(McpSummary):
    transport: Literal["streamable-http"] = "streamable-http"
    url: str
    tools: list[str]


class McpList(BaseModel):
    servers: list[McpSummary]


class McpAdminList(BaseModel):
    servers: list[McpEntry]


class McpStore:
    def __init__(self, path: Path):
        self.path = path
        with closing(self.connect()) as db, db:
            db.execute(
                """CREATE TABLE IF NOT EXISTS mcp_servers (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, url TEXT NOT NULL, tools TEXT NOT NULL
                )"""
            )
        path.chmod(0o600)

    def connect(self):
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def entry(row: sqlite3.Row) -> McpEntry:
        return McpEntry(
            id=row["id"], name=row["name"], url=row["url"], tools=json.loads(row["tools"])
        )

    def entries(self) -> list[McpEntry]:
        with closing(self.connect()) as db:
            return [
                self.entry(row)
                for row in db.execute("SELECT * FROM mcp_servers ORDER BY name COLLATE NOCASE, id")
            ]

    def selected(self, ids: list[UUID]) -> list[McpEntry]:
        if not ids:
            return []
        unique = list(dict.fromkeys(str(entry_id) for entry_id in ids))
        placeholders = ",".join("?" for _ in unique)
        with closing(self.connect()) as db:
            entries = {
                row["id"]: self.entry(row)
                for row in db.execute(
                    f"SELECT * FROM mcp_servers WHERE id IN ({placeholders})", unique
                )
            }
        if len(entries) != len(unique):
            raise McpError(404, "mcp_not_found", "An MCP server was not found", "mcp_ids")
        return [entries[entry_id] for entry_id in unique]

    def save(self, body: McpSave, entry_id: UUID | None) -> McpEntry:
        entry = McpEntry(**body.model_dump(), id=entry_id or uuid4())
        values = (entry.name, entry.url, json.dumps(entry.tools), str(entry.id))
        with closing(self.connect()) as db, db:
            if entry_id is None:
                db.execute("INSERT INTO mcp_servers(name,url,tools,id) VALUES (?,?,?,?)", values)
            elif not db.execute(
                "UPDATE mcp_servers SET name=?,url=?,tools=? WHERE id=?", values
            ).rowcount:
                raise McpError(404, "mcp_not_found", "MCP server not found")
        return entry

    def delete(self, entry_id: UUID) -> None:
        with closing(self.connect()) as db, db:
            if not db.execute("DELETE FROM mcp_servers WHERE id=?", (str(entry_id),)).rowcount:
                raise McpError(404, "mcp_not_found", "MCP server not found")


async def test_connection(url: str) -> McpProbe:
    try:
        return McpProbe.model_validate(await probe(url))
    except RemoteError as exc:
        raise McpError(400, "mcp_connection_failed", str(exc), "url") from None


def register_mcps(app: FastAPI, store: McpStore, key: str | None) -> None:
    router = APIRouter(
        prefix="/v1/mcps",
        tags=["Public MCP servers"],
        responses={"4XX": {"model": ErrorResponse}, "5XX": {"model": ErrorResponse}},
    )
    header = APIKeyHeader(name="X-MCP-Admin-Key", auto_error=False)

    def authorize(
        response: Response,
        supplied: Annotated[str | None, Depends(header)],
    ) -> None:
        if key is None:
            raise McpError(503, "mcp_admin_disabled", "MCP administration is not configured")
        if not supplied or not secrets.compare_digest(supplied.encode(), key.encode()):
            raise McpError(401, "mcp_admin_key_invalid", "Invalid MCP administration key")
        response.headers["Cache-Control"] = "no-store"

    admin = [Depends(authorize)]

    @router.get(
        "",
        responses={
            200: {
                "content": {
                    "application/json": {
                        "example": {"servers": [EXAMPLE]},
                    }
                }
            }
        },
    )
    def list_mcps() -> McpList:
        return McpList(
            servers=[McpSummary(id=entry.id, name=entry.name) for entry in store.entries()]
        )

    @router.get(
        "/admin",
        dependencies=admin,
        responses={
            200: {
                "content": {
                    "application/json": {
                        "example": {"servers": [ADMIN_EXAMPLE]},
                    }
                }
            }
        },
    )
    def list_managed_mcps() -> McpAdminList:
        return McpAdminList(servers=store.entries())

    @router.post("/probe", dependencies=admin, summary="Discover tools at a public MCP URL")
    async def probe_mcp(body: McpConnection) -> McpProbe:
        return await test_connection(body.url)

    async def save(body: McpSave, entry_id: UUID | None) -> McpEntry:
        available = await test_connection(body.url)
        if len(set(body.tools)) != len(body.tools) or not set(body.tools) <= set(available.tools):
            raise McpError(400, "mcp_tools_invalid", "Select distinct tools advertised by the MCP")
        return await run_in_threadpool(store.save, body, entry_id)

    @router.post("", dependencies=admin, status_code=201)
    async def add_mcp(body: McpSave) -> McpEntry:
        return await save(body, None)

    @router.put("/{entry_id}", dependencies=admin)
    async def update_mcp(entry_id: UUID, body: McpSave) -> McpEntry:
        return await save(body, entry_id)

    @router.delete("/{entry_id}", dependencies=admin, status_code=204)
    def delete_mcp(entry_id: UUID):
        store.delete(entry_id)

    app.include_router(router)
