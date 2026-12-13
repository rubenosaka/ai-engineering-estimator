import hashlib
import re
from functools import lru_cache
from pathlib import Path

import structlog
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from app.schemas.estimation import EstimationRequest

log = structlog.get_logger()

PROMPTS_ROOT = Path(__file__).resolve().parent
_VERSION_NAME = re.compile(r"^v[0-9]+$")
_TEMPLATE_NAMES = ("system.j2", "user.j2", "examples.j2")


class UnknownPromptVersion(Exception):
    def __init__(self, version: str) -> None:
        self.version = version
        super().__init__(version)


def render_estimation_prompt(
    request: EstimationRequest,
    version: str = "v1",
) -> tuple[str, str]:
    _ensure_version(version)
    environment = _environment(version)
    context = _context(request)
    system = environment.get_template("system.j2").render(context)
    user = environment.get_template("user.j2").render(context)
    digest = hashlib.sha256(f"{system}\n{user}".encode()).hexdigest()
    log.info(
        "estimation_prompt_rendered",
        prompt_version=version,
        prompt_sha256=digest,
    )
    return system, user


def _ensure_version(version: str) -> None:
    if _VERSION_NAME.fullmatch(version) is None:
        raise UnknownPromptVersion(version)
    version_dir = (PROMPTS_ROOT / "estimation" / version).resolve()
    root = (PROMPTS_ROOT / "estimation").resolve()
    missing = any(not (version_dir / name).is_file() for name in _TEMPLATE_NAMES)
    if version_dir.parent != root or missing:
        raise UnknownPromptVersion(version)


@lru_cache
def _environment(version: str) -> Environment:
    directory = PROMPTS_ROOT / "estimation" / version
    return Environment(
        loader=FileSystemLoader(directory),
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
        autoescape=False,
    )


def _context(request: EstimationRequest) -> dict[str, object]:
    references = None
    if request.reference_projects:
        references = [project.model_dump(mode="json") for project in request.reference_projects]
    return {
        "description": request.description,
        "project_type": request.project_type.value,
        "detail_level": request.detail_level.value,
        "output_format": request.output_format.value,
        "reference_projects": references,
    }
