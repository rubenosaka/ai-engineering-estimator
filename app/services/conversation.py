from app.metadata import update_metadata
from app.prompts.loader import render_conversational_prompt
from app.schemas.estimation import (
    DetailLevel,
    OutputFormat,
    ProjectType,
    SessionEstimationResponse,
    TokenUsageResponse,
)
from app.services.estimation import generate_from_messages
from app.services.llm import ChatMessage, LanguageModel
from app.sessions import Session


def estimate_in_session(
    *,
    session: Session,
    transcript: str,
    project_type: ProjectType,
    detail_level: DetailLevel,
    output_format: OutputFormat,
    language_model: LanguageModel,
    prompt_version: str = "v1",
) -> SessionEstimationResponse:
    system, user = render_conversational_prompt(
        description=transcript,
        project_type=project_type,
        detail_level=detail_level,
        output_format=output_format,
        metadata=session.metadata,
        version=prompt_version,
    )
    messages = session.history.to_messages_list(system)
    messages.append(ChatMessage(role="user", content=user))
    estimation = generate_from_messages(messages, language_model)
    session.history.append(user=user, assistant=estimation.text)
    session.metadata = update_metadata(
        previous=session.metadata,
        transcript=transcript,
        estimation=estimation.text,
        language_model=language_model,
    )
    return SessionEstimationResponse(
        text=estimation.text,
        prompt_version=prompt_version,
        model=estimation.model,
        provider=estimation.provider,
        usage=TokenUsageResponse.model_validate(estimation.usage.model_dump()),
        session_id=session.session_id,
        project_metadata=session.metadata,
    )
