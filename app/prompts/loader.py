import hashlib
import re
from functools import lru_cache
from pathlib import Path

import structlog
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from app.schemas.estimation import DetailLevel, EstimationRequest, OutputFormat, ProjectType
from app.sessions import ProjectMetadata

log = structlog.get_logger()

PROMPTS_ROOT = Path(__file__).resolve().parent
_VERSION_NAME = re.compile(r"^v[0-9]+$")
_TEMPLATE_NAMES = ("system.j2", "user.j2", "examples.j2")
_METADATA_TEMPLATE_NAMES = ("system.j2", "user.j2")


class UnknownPromptVersion(Exception):
    def __init__(self, version: str) -> None:
        self.version = version
        super().__init__(version)


def render_estimation_prompt(
    request: EstimationRequest,
    version: str = "v1",
    metadata: ProjectMetadata | None = None,
) -> tuple[str, str]:
    _ensure_version(version)
    environment = _environment("estimation", version)
    context = _estimation_context(request, metadata or ProjectMetadata())
    system = environment.get_template("system.j2").render(context)
    user = environment.get_template("user.j2").render(context)
    digest = hashlib.sha256(f"{system}\n{user}".encode()).hexdigest()
    log.info(
        "estimation_prompt_rendered",
        prompt_version=version,
        prompt_sha256=digest,
    )
    return system, user


def render_conversational_prompt(
    *,
    description: str,
    project_type: ProjectType,
    detail_level: DetailLevel,
    output_format: OutputFormat,
    metadata: ProjectMetadata,
    version: str = "v1",
) -> tuple[str, str]:
    _ensure_version(version)
    environment = _environment("estimation", version)
    context = {
        "description": description,
        "project_type": project_type.value,
        "detail_level": detail_level.value,
        "output_format": output_format.value,
        "reference_projects": None,
        "metadata": metadata,
        "metadata_is_empty": metadata.is_empty(),
    }
    system = environment.get_template("system.j2").render(context)
    user = environment.get_template("user.j2").render(context)
    digest = hashlib.sha256(f"{system}\n{user}".encode()).hexdigest()
    log.info(
        "estimation_prompt_rendered",
        prompt_version=version,
        prompt_sha256=digest,
    )
    return system, user


def render_metadata_extraction_prompt(
    *,
    transcript: str,
    estimation: str,
    previous: ProjectMetadata,
    version: str = "v1",
) -> tuple[str, str]:
    _ensure_metadata_version(version)
    environment = _environment("metadata_extraction", version)
    context = {
        "transcript": transcript,
        "estimation": estimation,
        "previous": previous,
        "previous_is_empty": previous.is_empty(),
    }
    system = environment.get_template("system.j2").render(context)
    user = environment.get_template("user.j2").render(context)
    return system, user


def _ensure_version(version: str) -> None:
    if _VERSION_NAME.fullmatch(version) is None:
        raise UnknownPromptVersion(version)
    version_dir = (PROMPTS_ROOT / "estimation" / version).resolve()
    root = (PROMPTS_ROOT / "estimation").resolve()
    missing = any(not (version_dir / name).is_file() for name in _TEMPLATE_NAMES)
    if version_dir.parent != root or missing:
        raise UnknownPromptVersion(version)


def _ensure_metadata_version(version: str) -> None:
    if _VERSION_NAME.fullmatch(version) is None:
        raise UnknownPromptVersion(version)
    version_dir = (PROMPTS_ROOT / "metadata_extraction" / version).resolve()
    root = (PROMPTS_ROOT / "metadata_extraction").resolve()
    missing = any(not (version_dir / name).is_file() for name in _METADATA_TEMPLATE_NAMES)
    if version_dir.parent != root or missing:
        raise UnknownPromptVersion(version)


@lru_cache
def _environment(use_case: str, version: str) -> Environment:
    directory = PROMPTS_ROOT / use_case / version
    return Environment(
        loader=FileSystemLoader(directory),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        autoescape=False,
    )


def _estimation_context(
    request: EstimationRequest,
    metadata: ProjectMetadata,
) -> dict[str, object]:
    references = None
    if request.reference_projects:
        references = [project.model_dump(mode="json") for project in request.reference_projects]
    return {
        "description": request.description,
        "project_type": request.project_type.value,
        "detail_level": request.detail_level.value,
        "output_format": request.output_format.value,
        "reference_projects": references,
        "metadata": metadata,
        "metadata_is_empty": metadata.is_empty(),
    }
