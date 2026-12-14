"""Conversation file routes; intentionally distinct from OpenAI's Files API."""

from typing import Annotated
from uuid import UUID, uuid4

from fastapi import Body, HTTPException, Query, Request
from fastapi.responses import Response

from api.documentation import ConversationResponse, ErrorResponse
from api.files import FILE_LIMIT, Files
from api.schemas import Artifact, CreateConversation, DeletedFile, FileList

ERRORS = {
    code: {"model": ErrorResponse, "description": message}
    for code, message in {
        400: "Invalid request or unsupported file name.",
        404: "Conversation or file not found.",
        410: "File expired; upload it again.",
        413: "File, conversation or global quota exceeded.",
        503: "Private storage or Python unavailable.",
    }.items()
}
ERRORS["4XX"] = {
    "model": ErrorResponse,
    "description": "Other client errors; validation uses HTTP 400.",
}


def register_files(app, storage, files: Files, catalog, settings, until_disconnect):
    def enabled():
        if not settings.python_enabled:
            raise HTTPException(503, "Python and conversation files are disabled")

    @app.post(
        "/v1/conversations",
        response_model=ConversationResponse,
        responses=ERRORS,
        summary="Create an empty conversation",
        description=(
            "Custom endpoint. Resolves the model without generating a "
            "response. Use the ID to upload files before chatting."
        ),
    )
    async def create_conversation(
        request: Request, body: Annotated[CreateConversation | None, Body()] = None
    ):
        model = await until_disconnect(request, catalog.resolve(body.model if body else "codex"))
        cid = str(uuid4())
        await storage.create(cid, model)
        return storage.public(await storage.get(cid))

    @app.post(
        "/v1/conversations/{conversation_id}/files",
        response_model=Artifact,
        responses=ERRORS,
        summary="Upload a conversation input file",
        description=(
            "Custom file API, not OpenAI Files. Send the raw file as "
            "application/octet-stream and supply filename as a query "
            "parameter. Allows CSV, JSON, TXT and PY, at most 10 MiB. No "
            "inference. Files are immutable and expire after 24 hours of "
            "inactivity."
        ),
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {
                    "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
                },
            }
        },
    )
    async def upload(
        conversation_id: UUID,
        request: Request,
        filename: Annotated[
            str, Query(description="Safe ASCII filename including csv, json, txt or py extension.")
        ],
    ):
        enabled()
        cid = str(conversation_id)
        await storage.get(cid)
        files.filename(filename)
        data = bytearray()
        async for part in request.stream():
            if len(data) + len(part) > FILE_LIMIT:
                raise HTTPException(413, "File exceeds 10 MiB")
            data.extend(part)
        return files.add(cid, [(filename, bytes(data))])[0]

    @app.get(
        "/v1/conversations/{conversation_id}/files",
        response_model=FileList,
        responses=ERRORS,
        summary="List active conversation files",
        description=(
            "Returns active uploads and generated artifacts. Listing does not "
            "extend retention. No inference."
        ),
    )
    async def list_files(conversation_id: UUID):
        enabled()
        cid = str(conversation_id)
        await storage.get(cid)
        return {"object": "list", "data": files.list(cid)}

    @app.get(
        "/v1/conversations/{conversation_id}/files/{file_id}/content",
        response_class=Response,
        responses={
            **ERRORS,
            200: {
                "description": "File attachment; never executed or rendered by the server.",
                "content": {
                    "application/octet-stream": {"schema": {"type": "string", "format": "binary"}}
                },
            },
        },
        summary="Download a conversation file",
    )
    async def download(conversation_id: UUID, file_id: str):
        enabled()
        cid = str(conversation_id)
        await storage.get(cid)
        metadata, data = files.read(cid, file_id, touch=True)
        return Response(
            data,
            media_type=metadata["media_type"],
            headers={
                "Content-Disposition": f'attachment; filename="{metadata["name"]}"',
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "no-store",
            },
        )

    @app.delete(
        "/v1/conversations/{conversation_id}/files/{file_id}",
        response_model=DeletedFile,
        responses=ERRORS,
        summary="Delete a conversation file",
        description="Permanently removes the file contents; conversation text remains unchanged.",
    )
    async def delete(conversation_id: UUID, file_id: str):
        enabled()
        cid = str(conversation_id)
        await storage.get(cid)
        files.delete(cid, file_id)
        return {"id": file_id, "object": "conversation.file", "deleted": True}
