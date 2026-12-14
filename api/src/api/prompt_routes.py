from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, FastAPI, Path, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from api.documentation import ErrorResponse
from api.prompt_store import PromptStore
from api.schemas import MAX_MESSAGE_LENGTH

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
Markdown = Annotated[str, Field(min_length=1, max_length=MAX_MESSAGE_LENGTH)]
VersionNumber = Annotated[int, Field(ge=1)]
VersionPath = Annotated[int, Path(ge=1)]


class ProjectInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Name


class PromptVersionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    markdown: Markdown


class PromptInput(PromptVersionInput):
    name: Name


class ActiveVersionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Annotated[int, Field(strict=True, ge=1)]


class ProjectSummary(BaseModel):
    id: UUID
    name: str


class ProjectList(BaseModel):
    projects: list[ProjectSummary]


class PromptSummary(BaseModel):
    id: UUID
    name: str
    active_version: VersionNumber


class ProjectDetail(ProjectSummary):
    prompts: list[PromptSummary]


class PromptDetail(PromptSummary):
    versions: list[VersionNumber]


class PromptVersion(BaseModel):
    version: VersionNumber
    markdown: str
    parameters: list[str] = Field(description="Placeholder names in order of first appearance.")


PROJECT_PATH = "/{project_id}"
PROMPTS_PATH = PROJECT_PATH + "/prompts"
PROMPT_PATH = PROMPTS_PATH + "/{prompt_id}"
VERSIONS_PATH = PROMPT_PATH + "/versions"
ACTIVE_PATH = PROMPT_PATH + "/active-version"
PROJECT = {"id": "11096738-c355-447c-823c-db74c8d1dca2", "name": "Support"}
PROMPT = {
    "id": "5b2ae29a-be54-4510-9e45-0711d4b0d7b6",
    "name": "Support assistant",
    "active_version": 1,
}
VERSION = {
    "version": 1,
    "markdown": "Answer support questions in {{language}}.",
    "parameters": ["language"],
}


def example(payload: dict) -> dict:
    return {200: {"content": {"application/json": {"example": payload}}}}


def register_prompts(app: FastAPI, store: PromptStore) -> None:
    router = APIRouter(
        prefix="/v1/prompt-projects",
        tags=["Prompt library"],
        responses={
            "4XX": {"model": ErrorResponse, "description": "Other client errors."},
            400: {"model": ErrorResponse, "description": "Invalid request."},
            404: {"model": ErrorResponse, "description": "Project, prompt or version not found."},
            503: {"model": ErrorResponse, "description": "Prompt storage unavailable."},
        },
    )

    @router.get("", responses=example({"projects": [PROJECT]}))
    def list_prompt_projects() -> ProjectList:
        return ProjectList(projects=store.projects())

    @router.post("", status_code=201, response_model=ProjectSummary)
    def create_prompt_project(body: ProjectInput):
        return store.create_project(body.name)

    @router.get(
        PROJECT_PATH,
        response_model=ProjectDetail,
        responses=example(PROJECT | {"prompts": [PROMPT]}),
    )
    def get_prompt_project(project_id: UUID):
        return store.project(project_id)

    @router.patch(PROJECT_PATH, response_model=ProjectSummary, summary="Rename a project")
    def rename_prompt_project(project_id: UUID, body: ProjectInput):
        return store.rename_project(project_id, body.name)

    @router.patch(PROMPT_PATH, response_model=PromptDetail, summary="Rename a prompt")
    def rename_prompt(project_id: UUID, prompt_id: UUID, body: ProjectInput):
        return store.rename_prompt(project_id, prompt_id, body.name)

    @router.delete(PROMPT_PATH, status_code=204, summary="Delete a prompt and all its versions")
    def delete_prompt(project_id: UUID, prompt_id: UUID) -> Response:
        store.delete_prompt(project_id, prompt_id)
        return Response(status_code=204)

    @router.delete(PROJECT_PATH, status_code=204)
    def delete_prompt_project(project_id: UUID) -> Response:
        store.delete_project(project_id)
        return Response(status_code=204)

    @router.post(PROMPTS_PATH, status_code=201, response_model=PromptDetail)
    def create_prompt(project_id: UUID, body: PromptInput):
        return store.create_prompt(project_id, body.name, body.markdown)

    @router.get(
        PROMPT_PATH, response_model=PromptDetail, responses=example(PROMPT | {"versions": [1]})
    )
    def get_prompt(project_id: UUID, prompt_id: UUID):
        return store.prompt(project_id, prompt_id)

    @router.post(VERSIONS_PATH, status_code=201, response_model=PromptVersion)
    def create_prompt_version(project_id: UUID, prompt_id: UUID, body: PromptVersionInput):
        return store.create_version(project_id, prompt_id, body.markdown)

    @router.get(
        VERSIONS_PATH + "/{version}", response_model=PromptVersion, responses=example(VERSION)
    )
    def get_prompt_version(project_id: UUID, prompt_id: UUID, version: VersionPath):
        return store.version(project_id, prompt_id, version)

    @router.get(ACTIVE_PATH, response_model=PromptVersion, responses=example(VERSION))
    def get_active_prompt_version(project_id: UUID, prompt_id: UUID):
        return store.version(project_id, prompt_id)

    @router.put(ACTIVE_PATH, response_model=PromptVersion)
    def set_active_prompt_version(project_id: UUID, prompt_id: UUID, body: ActiveVersionInput):
        return store.activate(project_id, prompt_id, body.version)

    app.include_router(router)
