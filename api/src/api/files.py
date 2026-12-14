"""Private, immutable conversation files and execution journal (additive SQLite tables)."""

from __future__ import annotations

import base64
import os
import re
import shutil
import stat
from contextlib import closing
from pathlib import Path
from time import time
from uuid import uuid4

from api.storage import Storage

MIB = 1024 * 1024
FILE_LIMIT = 10 * MIB
CONVERSATION_LIMIT = 64 * MIB
GLOBAL_LIMIT = 1024 * MIB
RETENTION = 24 * 3600
INPUT_TYPES = {
    ".csv": "text/csv",
    ".json": "application/json",
    ".txt": "text/plain",
    ".py": "text/plain",
}
OUTPUT_TYPES = {**INPUT_TYPES, ".png": "image/png"}


class FileError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code = status, code


class Files:
    def __init__(self, storage: Storage, public_base_url: str | None = None):
        self.storage = storage
        self.public_base_url = public_base_url or ""
        self.root = storage.path.parent / "files"
        self.root.mkdir(mode=0o700, exist_ok=True)
        with closing(storage._connect()) as db, db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS conversation_files (
                    id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, name TEXT NOT NULL,
                    media_type TEXT NOT NULL, size INTEGER NOT NULL, created INTEGER NOT NULL,
                    expires INTEGER NOT NULL, state TEXT NOT NULL DEFAULT 'active'
                );
                CREATE INDEX IF NOT EXISTS files_conversation
                    ON conversation_files(conversation_id);
                CREATE TABLE IF NOT EXISTS python_runs (
                    id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL,
                    state TEXT NOT NULL, created INTEGER NOT NULL, result TEXT
                );
            """)

    @staticmethod
    def filename(name: str, *, output: bool = False) -> tuple[str, str]:
        allowed = OUTPUT_TYPES if output else INPUT_TYPES
        if (
            not isinstance(name, str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._ -]{0,119}", name)
            or ".." in name
            or Path(name).suffix.lower() not in allowed
        ):
            raise FileError(400, "invalid_file", "Unsupported or unsafe file name")
        return name, allowed[Path(name).suffix.lower()]

    def public(self, row) -> dict:
        return {
            "id": row["id"],
            "object": "conversation.file",
            "name": row["name"],
            "media_type": row["media_type"],
            "size": row["size"],
            "created": row["created"],
            "expires_at": row["expires"],
            "url": self.public_base_url
            + f"/v1/conversations/{row['conversation_id']}/files/{row['id']}/content",
        }

    def cleanup(self, *, recover: bool = False):
        with closing(self.storage._connect()) as db, db:
            db.execute(
                "UPDATE conversation_files SET state='expired' WHERE state='active' AND expires<=?",
                (int(time()),),
            )
            rows = db.execute("SELECT id FROM conversation_files WHERE state!='active'").fetchall()
            for row in rows:
                (self.root / row["id"]).unlink(missing_ok=True)
            if recover:
                db.execute("UPDATE python_runs SET state='interrupted' WHERE state='running'")
                for temporary in self.root.parent.glob("python-input-*"):
                    if temporary.is_symlink():
                        temporary.unlink()
                    elif temporary.is_dir():
                        shutil.rmtree(temporary)
                known = {
                    r[0]
                    for r in db.execute("SELECT id FROM conversation_files WHERE state='active'")
                }
                for path in self.root.iterdir():
                    if path.name not in known and (path.is_file() or path.is_symlink()):
                        path.unlink()

    def touch(self, cid: str):
        with closing(self.storage._connect()) as db, db:
            db.execute(
                (
                    "UPDATE conversation_files SET expires=? WHERE conversation_id=? "
                    "AND state='active' AND expires>?"
                ),
                (int(time()) + RETENTION, cid, int(time())),
            )

    def list(self, cid: str) -> list[dict]:
        self.cleanup()
        with closing(self.storage._connect()) as db:
            rows = db.execute(
                (
                    "SELECT * FROM conversation_files WHERE conversation_id=? AND "
                    "state='active' ORDER BY created,id"
                ),
                (cid,),
            ).fetchall()
        return [self.public(row) for row in rows]

    def read(self, cid: str, fid: str, *, touch: bool = False) -> tuple[dict, bytes]:
        self.cleanup()
        with closing(self.storage._connect()) as db:
            row = db.execute(
                "SELECT * FROM conversation_files WHERE id=? AND conversation_id=?", (fid, cid)
            ).fetchone()
        if row is None or row["state"] == "deleted":
            raise FileError(404, "file_not_found", "File not found")
        if row["state"] == "expired":
            raise FileError(410, "file_expired", "File expired")
        path = self.root / row["id"]
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as stream:
                info = os.fstat(stream.fileno())
                if (
                    not stat.S_ISREG(info.st_mode)
                    or info.st_nlink != 1
                    or info.st_size != row["size"]
                ):
                    raise OSError("Invalid file")
                data = stream.read(FILE_LIMIT + 1)
        except OSError:
            raise FileError(503, "file_storage_error", "Private file unavailable") from None
        if len(data) != row["size"]:
            raise FileError(503, "file_storage_error", "Invalid private file size")
        if touch:
            self.touch(cid)
            metadata = next((f for f in self.list(cid) if f["id"] == fid), None)
            if metadata is None:
                raise FileError(410, "file_expired", "File expired")
            return metadata, data
        return self.public(row), data

    def add(
        self, cid: str, entries: list[tuple[str, bytes]], *, output: bool = False
    ) -> list[dict]:
        self.cleanup()
        prepared = []
        for name, data in entries:
            name, media = self.filename(name, output=output)
            if len(data) > FILE_LIMIT:
                raise FileError(413, "file_quota_exceeded", "File exceeds 10 MiB")
            prepared.append(("file-" + uuid4().hex, name, media, data))
        if output and sum(len(e[3]) for e in prepared) > FILE_LIMIT:
            raise FileError(413, "file_quota_exceeded", "Execution artifacts exceed 10 MiB")
        written = []
        try:
            with closing(self.storage._connect()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                count, used = db.execute(
                    (
                        "SELECT count(*),coalesce(sum(size),0) FROM conversation_files "
                        "WHERE conversation_id=? AND state='active'"
                    ),
                    (cid,),
                ).fetchone()
                total = db.execute(
                    "SELECT coalesce(sum(size),0) FROM conversation_files WHERE state='active'"
                ).fetchone()[0]
                added = sum(len(e[3]) for e in prepared)
                if (
                    count + len(prepared) > 32
                    or used + added > CONVERSATION_LIMIT
                    or total + added > GLOBAL_LIMIT
                ):
                    raise FileError(413, "file_quota_exceeded", "Private file quota exceeded")
                now = int(time())
                for fid, name, media, data in prepared:
                    path = self.root / fid
                    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
                    written.append(path)
                    with os.fdopen(fd, "wb") as stream:
                        stream.write(data)
                    db.execute(
                        "INSERT INTO conversation_files VALUES (?,?,?,?,?,?,?,'active')",
                        (fid, cid, name, media, len(data), now, now + RETENTION),
                    )
                db.execute(
                    (
                        "UPDATE conversation_files SET expires=? WHERE conversation_id=? "
                        "AND state='active'"
                    ),
                    (now + RETENTION, cid),
                )
        except BaseException:
            for path in written:
                path.unlink(missing_ok=True)
            raise
        ids = {e[0] for e in prepared}
        return [f for f in self.list(cid) if f["id"] in ids]

    def delete(self, cid: str, fid: str):
        self.read(cid, fid)
        with closing(self.storage._connect()) as db, db:
            db.execute(
                "UPDATE conversation_files SET state='deleted' WHERE id=? AND conversation_id=?",
                (fid, cid),
            )
        (self.root / fid).unlink(missing_ok=True)

    def begin_run(self, cid: str) -> str:
        rid = "py-" + uuid4().hex
        with closing(self.storage._connect()) as db, db:
            db.execute(
                "INSERT INTO python_runs VALUES (?,?,'running',?,NULL)", (rid, cid, int(time()))
            )
        return rid

    def finish_run(self, rid: str, state: str, result: str | None = None):
        with closing(self.storage._connect()) as db, db:
            db.execute("UPDATE python_runs SET state=?,result=? WHERE id=?", (state, result, rid))

    def import_outputs(self, cid: str, entries: list[dict]) -> list[dict]:
        if not isinstance(entries, list) or len(entries) > 32:
            raise ValueError("Invalid sandbox artifacts")
        result = []
        total = 0
        for item in entries:
            data = base64.b64decode(item["data"], validate=True)
            total += len(data)
            if total > FILE_LIMIT:
                raise FileError(413, "file_quota_exceeded", "Execution artifacts exceed 10 MiB")
            result.append((item["name"], data))
        return self.add(cid, result, output=True)
