"""Read the authenticated Codex catalog without generating a chat turn."""

import asyncio
import json
import re
from dataclasses import dataclass
from time import monotonic

from api.codex_common import MAX_OUTPUT_BYTES, codex_base_command, codex_environment, stop_process
from api.config import Settings
from api.schemas import MODEL_PATTERN

CACHE_SECONDS = 60
CATALOG_TIMEOUT_SECONDS = 10


class ModelSelectionError(Exception):
    def __init__(self, status: int, code: str, message: str, param: str | None = "model"):
        super().__init__(message)
        self.status = status
        self.code = code
        self.param = param


@dataclass(frozen=True)
class Catalog:
    models: tuple[str, ...]
    configured_model: str | None
    default_model: str | None


class ModelCatalog:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._lock = asyncio.Lock()
        self._snapshot: Catalog | None = None
        self._expires = 0.0
        self._failed_until = 0.0

    async def get(self, *, refresh_after: Catalog | None = None) -> Catalog:
        # Read a fresh snapshot without queueing behind a refresh caused by another
        # missing ID. Concurrent misses then share that refresh rather than each
        # obtaining the new snapshot and immediately refreshing it again.
        if refresh_after is None and self._snapshot is not None and monotonic() < self._expires:
            return self._snapshot
        async with self._lock:
            now = monotonic()
            if self._snapshot is not None and now < self._expires:
                if refresh_after is None or self._snapshot is not refresh_after:
                    return self._snapshot
            if now < self._failed_until:
                raise self.unavailable()
            try:
                async with asyncio.timeout(CATALOG_TIMEOUT_SECONDS):
                    snapshot = await self._read()
            except asyncio.CancelledError:
                # Invalidate old data after an interrupted refresh.
                self._snapshot = None
                raise
            except (TimeoutError, OSError, ValueError, KeyError, TypeError, AttributeError):
                self._snapshot = None
                self._failed_until = monotonic() + 1
                raise self.unavailable() from None
            self._snapshot = snapshot
            self._expires = monotonic() + CACHE_SECONDS
            return snapshot

    @staticmethod
    def unavailable() -> ModelSelectionError:
        return ModelSelectionError(
            503, "model_catalog_unavailable", "Codex model catalog unavailable", param=None
        )

    async def resolve(self, requested: str) -> str:
        snapshot = await self.get()
        explicit = requested != "codex"

        def selected(catalog: Catalog) -> str | None:
            if explicit:
                return requested
            return self.settings.model or catalog.configured_model or catalog.default_model

        model = selected(snapshot)
        if model not in snapshot.models:
            snapshot = await self.get(refresh_after=snapshot)
            model = selected(snapshot)
        if model not in snapshot.models:
            if explicit:
                raise ModelSelectionError(404, "model_not_found", "Model not found")
            raise ModelSelectionError(
                503, "default_model_unavailable", "Configured or default Codex model unavailable"
            )
        assert model is not None
        return model

    async def _read(self) -> Catalog:
        process = await asyncio.create_subprocess_exec(
            *codex_base_command(self.settings),
            "app-server",
            "--listen",
            "stdio://",
            cwd=self.settings.workspace,
            env=codex_environment(),
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            start_new_session=True,
            limit=MAX_OUTPUT_BYTES,
        )
        total_bytes = 0

        async def rpc(request_id: int, method: str, params: dict) -> dict:
            nonlocal total_bytes
            assert process.stdin is not None and process.stdout is not None
            process.stdin.write(
                (
                    json.dumps(
                        {
                            "id": request_id,
                            "method": method,
                            "params": params,
                        }
                    )
                    + "\n"
                ).encode()
            )
            await process.stdin.drain()
            while line := await process.stdout.readline():
                total_bytes += len(line)
                if total_bytes > MAX_OUTPUT_BYTES:
                    raise ValueError("Catalog output limit exceeded")
                message = json.loads(line)
                if message.get("id") == request_id and "method" not in message:
                    if "error" in message or not isinstance(message.get("result"), dict):
                        raise ValueError("Catalog RPC failed")
                    return message["result"]
            raise ValueError("Catalog RPC stream ended")

        try:
            await rpc(
                1,
                "initialize",
                {
                    "clientInfo": {"name": "codex-devbox-api", "version": "0.1.0"},
                },
            )
            assert process.stdin is not None
            process.stdin.write(b'{"method":"initialized"}\n')
            await process.stdin.drain()
            models: dict[str, bool] = {}
            cursor = None
            seen_cursors: set[str] = set()
            for request_id in range(2, 102):
                params = {"includeHidden": False, "limit": 100}
                if cursor is not None:
                    params["cursor"] = cursor
                page = await rpc(request_id, "model/list", params)
                if not isinstance(page["data"], list):
                    raise ValueError("Invalid catalog page")
                for entry in page["data"]:
                    if not isinstance(entry, dict):
                        raise ValueError("Invalid catalog entry")
                    if type(entry.get("hidden", False)) is not bool:
                        raise ValueError("Invalid model visibility")
                    if entry.get("hidden", False) is True:
                        continue
                    model = entry["model"]
                    default = entry.get("isDefault", False)
                    if (
                        not isinstance(model, str)
                        or not re.fullmatch(MODEL_PATTERN, model)
                        or type(default) is not bool
                    ):
                        raise ValueError("Invalid catalog model")
                    models[model] = models.get(model, False) or default
                cursor = page["nextCursor"]
                if cursor is None:
                    break
                if not isinstance(cursor, str) or not cursor or cursor in seen_cursors:
                    raise ValueError("Invalid catalog pagination")
                seen_cursors.add(cursor)
            else:
                raise ValueError("Catalog pagination limit exceeded")
            if not models:
                raise ValueError("Empty visible model catalog")
            config = (await rpc(102, "config/read", {"includeLayers": False}))["config"]
            configured = config.get("model")
            if configured is not None and (not isinstance(configured, str) or not configured):
                raise ValueError("Invalid configured model")
            defaults = [model for model, default in models.items() if default]
            return Catalog(tuple(models), configured, defaults[0] if len(defaults) == 1 else None)
        finally:
            await stop_process(process)
