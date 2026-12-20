from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile

from app.attachments import (
    AttachmentExtractionError,
    UnsupportedAttachmentError,
    enrich_transcript,
    extract_text,
)
from app.config import get_settings
from app.prompts.loader import UnknownPromptVersion
from app.schemas.estimation import (
    CreateSessionResponse,
    DetailLevel,
    OutputFormat,
    ProjectType,
    SessionEstimationResponse,
    SessionInfoResponse,
)
from app.services.conversation import estimate_in_session
from app.services.llm import LanguageModel, LanguageModelError
from app.sessions import SessionNotFoundError, create_session, get_session


def create_router(get_language_model: Callable[[], LanguageModel]) -> APIRouter:
    router = APIRouter(tags=["sessions"])
    require_language_model = Depends(get_language_model)

    @router.post("/sessions", response_model=CreateSessionResponse, status_code=201)
    def start_session() -> CreateSessionResponse:
        settings = get_settings()
        session = create_session(max_turns=settings.MAX_CONVERSATION_TURNS)
        return CreateSessionResponse(session_id=session.session_id)

    @router.get("/sessions/{session_id}", response_model=SessionInfoResponse)
    def read_session(session_id: str) -> SessionInfoResponse:
        try:
            session = get_session(session_id)
        except SessionNotFoundError:
            raise HTTPException(status_code=404, detail="Session not found") from None
        return SessionInfoResponse(
            session_id=session.session_id,
            message_count=len(session.history.messages),
            max_turns=session.history.max_turns,
            metadata=session.metadata,
        )

    @router.post("/sessions/{session_id}/estimate", response_model=SessionEstimationResponse)
    async def estimate_session(
        session_id: str,
        transcript: Annotated[str, Form(min_length=1, max_length=80_000)],
        project_type: Annotated[ProjectType, Form()] = ProjectType.WEB_SAAS,
        detail_level: Annotated[DetailLevel, Form()] = DetailLevel.MEDIUM,
        output_format: Annotated[OutputFormat, Form()] = OutputFormat.PHASES_TABLE,
        attachments: Annotated[list[UploadFile] | None, File()] = None,
        prompt_version: Annotated[str, Query()] = "v1",
        language_model: LanguageModel = require_language_model,
    ) -> SessionEstimationResponse:
        try:
            session = get_session(session_id)
        except SessionNotFoundError:
            raise HTTPException(status_code=404, detail="Session not found") from None

        settings = get_settings()
        extracted: list[tuple[str, str]] = []
        for upload in attachments or []:
            if not upload.filename:
                continue
            content = await upload.read()
            try:
                text = extract_text(
                    filename=upload.filename,
                    content=content,
                    max_chars=settings.MAX_ATTACHMENT_CHARS,
                )
            except UnsupportedAttachmentError:
                raise HTTPException(
                    status_code=415,
                    detail="Unsupported attachment",
                ) from None
            except AttachmentExtractionError:
                raise HTTPException(
                    status_code=422,
                    detail="Attachment extraction failed",
                ) from None
            if text:
                extracted.append((upload.filename, text))

        enriched = enrich_transcript(transcript=transcript, attachments=extracted)
        try:
            return estimate_in_session(
                session=session,
                transcript=enriched,
                project_type=project_type,
                detail_level=detail_level,
                output_format=output_format,
                language_model=language_model,
                prompt_version=prompt_version,
            )
        except UnknownPromptVersion:
            raise HTTPException(status_code=400, detail="Unknown prompt version") from None
        except LanguageModelError:
            raise HTTPException(status_code=500, detail="Estimation failed") from None

    return router
