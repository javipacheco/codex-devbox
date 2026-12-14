import asyncio
import json
import sqlite3
from collections.abc import Callable
from contextlib import closing, suppress
from pathlib import Path
from time import time

import anyio


class ConversationNotFound(Exception):
    pass


class Storage:
    """One short SQLite transaction per operation; never hold one during inference."""

    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        with closing(self._connect()) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute(
                """CREATE TABLE IF NOT EXISTS conversations (
                    id TEXT PRIMARY KEY, created INTEGER NOT NULL, updated INTEGER NOT NULL,
                    model TEXT NOT NULL, thread_id TEXT, pending INTEGER NOT NULL DEFAULT 0,
                    messages TEXT NOT NULL DEFAULT '[]'
                )"""
            )
            db.commit()
        path.chmod(0o600)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.path, timeout=5)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    async def _write(operation: Callable[[], None]) -> None:
        # A cancelled to_thread call keeps running. Wait for writes before releasing
        # the conversation lock, so a late commit cannot overwrite the next turn.
        task = asyncio.create_task(asyncio.to_thread(operation))
        try:
            await asyncio.shield(task)
        except asyncio.CancelledError:
            with anyio.CancelScope(shield=True):
                with suppress(Exception):
                    await task
            raise

    async def create(self, conversation_id: str, model: str) -> None:
        def write():
            now = int(time())
            with closing(self._connect()) as db, db:
                db.execute(
                    "INSERT INTO conversations (id,created,updated,model) VALUES (?,?,?,?)",
                    (conversation_id, now, now, model),
                )

        await self._write(write)

    async def get(self, conversation_id: str) -> dict:
        def read():
            with closing(self._connect()) as db:
                row = db.execute(
                    "SELECT * FROM conversations WHERE id=?", (conversation_id,)
                ).fetchone()
            if row is None:
                raise ConversationNotFound
            result = dict(row)
            result["messages"] = json.loads(result["messages"])
            return result

        return await asyncio.to_thread(read)

    async def list_conversations(self, limit: int, offset: int) -> dict:
        def read():
            with closing(self._connect()) as db:
                rows = db.execute(
                    "SELECT id,created,updated,model,pending, "
                    "(SELECT json_extract(message.value, '$.content') "
                    " FROM json_each(conversations.messages) AS message "
                    " WHERE json_extract(message.value, '$.role') = 'user' "
                    " ORDER BY message.key LIMIT 1) AS first_user "
                    "FROM conversations "
                    "ORDER BY created DESC,id DESC LIMIT ? OFFSET ?",
                    (limit + 1, offset),
                ).fetchall()
            return {
                "object": "list",
                "data": [self.public(dict(row)) for row in rows[:limit]],
                "has_more": len(rows) > limit,
                "limit": limit,
                "offset": offset,
            }

        return await asyncio.to_thread(read)

    async def begin(self, conversation_id: str) -> None:
        def write():
            with closing(self._connect()) as db, db:
                db.execute("UPDATE conversations SET pending=1 WHERE id=?", (conversation_id,))

        await self._write(write)

    async def commit(
        self, conversation_id: str, thread_id: str, model: str, messages: list[dict]
    ) -> None:
        def write():
            with closing(self._connect()) as db, db:
                db.execute(
                    "UPDATE conversations SET thread_id=?,model=?,messages=?,pending=0,updated=? "
                    "WHERE id=?",
                    (
                        thread_id,
                        model,
                        json.dumps(messages, ensure_ascii=False),
                        int(time()),
                        conversation_id,
                    ),
                )

        await self._write(write)

    @staticmethod
    def public(row: dict) -> dict:
        result = {key: row[key] for key in ("id", "created", "updated", "model")}
        result["object"] = "conversation"
        result["last_turn_incomplete"] = bool(row["pending"])
        first_user = row.get("first_user")
        if "messages" in row:
            result["messages"] = row["messages"]
            first_user = next(
                (message["content"] for message in row["messages"] if message["role"] == "user"),
                None,
            )
        result["title"] = " ".join((first_user or "").split())[:80].rstrip() or None
        return result
