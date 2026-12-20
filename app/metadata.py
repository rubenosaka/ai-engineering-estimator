"""Actualiza ProjectMetadata con una segunda llamada al modelo.

Tras cada estimación, el extractor lee el último turno y devuelve un JSON
con los hechos del proyecto. Es más robusto que una heurística ante
paráfrasis, y el coste de un prompt corto es asumible en esta fase.
Si la extracción falla, se conserva la metadata anterior.
"""

import json

import structlog
from pydantic import ValidationError

from app.prompts.loader import render_metadata_extraction_prompt
from app.services.llm import ChatMessage, LanguageModel, LanguageModelError
from app.sessions import ProjectMetadata

log = structlog.get_logger()


def update_metadata(
    *,
    previous: ProjectMetadata,
    transcript: str,
    estimation: str,
    language_model: LanguageModel,
) -> ProjectMetadata:
    system, user = render_metadata_extraction_prompt(
        transcript=transcript,
        estimation=estimation,
        previous=previous,
    )
    try:
        completion = language_model.complete(
            [
                ChatMessage(role="system", content=system),
                ChatMessage(role="user", content=user),
            ]
        )
        extracted = parse_metadata(completion.content)
    except (LanguageModelError, ValidationError, ValueError, json.JSONDecodeError):
        log.warning("metadata_extraction_failed")
        return previous
    merged = previous.merge_with(extracted)
    log.info(
        "metadata_extraction_completed",
        project_name=merged.project_name,
        team_size=merged.assumed_team_size,
        tech_count=len(merged.mentioned_technologies),
    )
    return merged


def parse_metadata(content: str) -> ProjectMetadata:
    text = content.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].startswith("```"):
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise ValueError("metadata is not json")
    payload = json.loads(text[start : end + 1])
    return ProjectMetadata.model_validate(payload)
