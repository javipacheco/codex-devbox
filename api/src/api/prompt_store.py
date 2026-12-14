import json
import re
import shutil
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from threading import RLock
from uuid import UUID, uuid4

from api.schemas import MAX_MESSAGE_LENGTH, MAX_MESSAGES, CompletionRequest, Message

PLACEHOLDER = re.compile(r"\{\{([A-Za-z_][A-Za-z0-9_]*)\}\}")
VERSION_FILE = re.compile(r"([1-9][0-9]*)\.md")


class PromptError(Exception):
    def __init__(self, status: int, code: str, message: str, param: str | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.param = param


def _write(path: Path, content: str) -> None:
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        try:
            file.write(content)
            file.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


class PromptStore:
    """File-backed library shared by synchronous routes and chat resolution."""

    def __init__(self, root: Path):
        self.root = root
        self.lock = RLock()
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        for directory in self.root.glob(".deleted-*"):
            shutil.rmtree(directory, ignore_errors=True)

    @contextmanager
    def _operation(self):
        with self.lock:
            try:
                yield
            except (OSError, UnicodeError, json.JSONDecodeError) as exc:
                raise PromptError(
                    503, "prompt_storage_unavailable", "Prompt storage unavailable"
                ) from exc

    @staticmethod
    def _read(path: Path, kind: str) -> dict:
        if not path.is_file():
            raise PromptError(404, f"{kind}_not_found", f"{kind.title()} not found")
        return {"id": path.parent.name, **json.loads(path.read_text(encoding="utf-8"))}

    @staticmethod
    def _directories(path: Path):
        return sorted(
            directory
            for directory in path.iterdir()
            if directory.is_dir() and not directory.name.startswith(".")
        )

    def projects(self) -> list[dict]:
        with self._operation():
            return [
                self._read(path / "project.json", "project")
                for path in self._directories(self.root)
            ]

    def create_project(self, name: str) -> dict:
        with self._operation(), TemporaryDirectory(dir=self.root, prefix=".new-") as directory:
            path = Path(directory)
            _write(path / "project.json", json.dumps({"name": name}))
            project = self.root / str(uuid4())
            path.rename(project)
            return self._read(project / "project.json", "project")

    def project(self, project_id: UUID) -> dict:
        with self._operation():
            path = self.root / str(project_id)
            project = self._read(path / "project.json", "project")
            project["prompts"] = [
                self._read(prompt / "prompt.json", "prompt") for prompt in self._directories(path)
            ]
            return project

    def delete_project(self, project_id: UUID) -> None:
        with self._operation():
            path = self.root / str(project_id)
            self._read(path / "project.json", "project")
            deleted = self.root / f".deleted-{project_id}"
            path.rename(deleted)
        shutil.rmtree(deleted, ignore_errors=True)

    def rename_project(self, project_id: UUID, name: str) -> dict:
        with self._operation():
            path = self.root / str(project_id) / "project.json"
            self._read(path, "project")
            _write(path, json.dumps({"name": name}))
            return self._read(path, "project")

    def rename_prompt(self, project_id: UUID, prompt_id: UUID, name: str) -> dict:
        with self._operation():
            path = self._prompt_path(project_id, prompt_id) / "prompt.json"
            prompt = self._read(path, "prompt")
            _write(path, json.dumps({"name": name, "active_version": prompt["active_version"]}))
            return self.prompt(project_id, prompt_id)

    def delete_prompt(self, project_id: UUID, prompt_id: UUID) -> None:
        with self._operation():
            path = self._prompt_path(project_id, prompt_id)
            self._read(path / "prompt.json", "prompt")
            deleted = self.root / f".deleted-{prompt_id}"
            path.rename(deleted)
        shutil.rmtree(deleted, ignore_errors=True)

    def _prompt_path(self, project_id: UUID, prompt_id: UUID) -> Path:
        path = self.root / str(project_id)
        self._read(path / "project.json", "project")
        return path / str(prompt_id)

    def create_prompt(self, project_id: UUID, name: str, markdown: str) -> dict:
        with self._operation():
            prompt = self._prompt_path(project_id, uuid4())
            with TemporaryDirectory(dir=prompt.parent, prefix=".new-") as directory:
                path = Path(directory)
                _write(path / "1.md", markdown)
                _write(path / "prompt.json", json.dumps({"name": name, "active_version": 1}))
                path.rename(prompt)
            return self._read(prompt / "prompt.json", "prompt") | {"versions": [1]}

    @staticmethod
    def _versions(path: Path) -> list[int]:
        return sorted(
            int(match[1])
            for item in path.iterdir()
            if (match := VERSION_FILE.fullmatch(item.name)) and item.is_file()
        )

    def prompt(self, project_id: UUID, prompt_id: UUID) -> dict:
        with self._operation():
            path = self._prompt_path(project_id, prompt_id)
            return self._read(path / "prompt.json", "prompt") | {"versions": self._versions(path)}

    @staticmethod
    def _version(path: Path, version: int) -> dict:
        file = path / f"{version}.md"
        if not file.is_file():
            raise PromptError(404, "version_not_found", "Prompt version not found")
        markdown = file.read_bytes().decode("utf-8")
        return {
            "version": version,
            "markdown": markdown,
            "parameters": list(dict.fromkeys(PLACEHOLDER.findall(markdown))),
        }

    def version(self, project_id: UUID, prompt_id: UUID, version: int | None = None) -> dict:
        with self._operation():
            path = self._prompt_path(project_id, prompt_id)
            prompt = self._read(path / "prompt.json", "prompt")
            return self._version(path, prompt["active_version"] if version is None else version)

    def create_version(self, project_id: UUID, prompt_id: UUID, markdown: str) -> dict:
        with self._operation():
            path = self._prompt_path(project_id, prompt_id)
            self._read(path / "prompt.json", "prompt")
            version = max(self._versions(path)) + 1
            _write(path / f"{version}.md", markdown)
            return self._version(path, version)

    def activate(self, project_id: UUID, prompt_id: UUID, version: int) -> dict:
        with self._operation():
            path = self._prompt_path(project_id, prompt_id)
            prompt = self._read(path / "prompt.json", "prompt")
            active = self._version(path, version)
            _write(
                path / "prompt.json",
                json.dumps({"name": prompt["name"], "active_version": version}),
            )
            return active

    def _active(self, prompt_id: UUID) -> dict:
        with self._operation():
            for project in self._directories(self.root):
                path = project / str(prompt_id)
                if (path / "prompt.json").is_file():
                    prompt = self._read(path / "prompt.json", "prompt")
                    return self._version(path, prompt["active_version"])
        raise PromptError(404, "prompt_not_found", "Prompt not found", "prompt_id")

    def expand(self, body: CompletionRequest) -> CompletionRequest:
        if body.prompt_id is None:
            if body.prompt_parameters is not None:
                raise PromptError(
                    400,
                    "invalid_prompt_parameters",
                    "prompt_parameters requires prompt_id",
                    "prompt_parameters",
                )
            return body
        if body.conversation_id is not None:
            raise PromptError(
                400,
                "prompt_on_continuation",
                "prompt_id is only allowed on the first request",
                "prompt_id",
            )
        active = self._active(body.prompt_id)
        parameters = body.prompt_parameters or {}
        if parameters.keys() != set(active["parameters"]):
            raise PromptError(
                400,
                "invalid_prompt_parameters",
                "Supply exactly the parameters of the active version",
                "prompt_parameters",
            )
        markdown = active["markdown"]
        length = len(markdown) + sum(
            len(parameters[match[1]]) - len(match[0]) for match in PLACEHOLDER.finditer(markdown)
        )
        if not 1 <= length <= MAX_MESSAGE_LENGTH or len(body.messages) >= MAX_MESSAGES:
            raise PromptError(
                400,
                "prompt_message_limit",
                "Rendered prompt exceeds the chat message constraints",
                "prompt_id",
            )
        message = Message(
            role="system", content=PLACEHOLDER.sub(lambda match: parameters[match[1]], markdown)
        )
        return body.model_copy(update={"messages": [message, *body.messages]})
