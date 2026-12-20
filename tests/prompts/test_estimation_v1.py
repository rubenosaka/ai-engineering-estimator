import pytest
from structlog.testing import capture_logs

from app.prompts.loader import UnknownPromptVersion, render_estimation_prompt
from app.schemas.estimation import (
    DetailLevel,
    EstimationRequest,
    OutputFormat,
    ProjectType,
    ReferenceProject,
)

DESCRIPTION = (
    "El cliente marca como <prioridad> el aviso por SMS y no quiere una app nativa extra."
)
FORMAT_KEYWORD = "confidence_pct"
DETAILED_INSTRUCTION = "Lista las asunciones de cada fase antes de cerrar sus horas."
V2_TONE = "Da siempre un rango de horas y el principal riesgo de desviación."


def _request(**overrides: object) -> EstimationRequest:
    data: dict[str, object] = {
        "description": DESCRIPTION,
        "project_type": ProjectType.MOBILE_APP,
        "detail_level": DetailLevel.MEDIUM,
        "output_format": OutputFormat.PHASES_TABLE,
    }
    data.update(overrides)
    return EstimationRequest.model_validate(data)


def test_empty_project_metadata_leaves_the_system_block_empty() -> None:
    system, _ = render_estimation_prompt(_request())

    assert "<project_metadata>\n</project_metadata>" in system
    assert "Nombre:" not in system


def test_user_prompt_contains_the_description_literally() -> None:
    system, user = render_estimation_prompt(_request())

    assert f"<project_description>\n{DESCRIPTION}\n</project_description>" in user
    assert DESCRIPTION not in system
    assert "&lt;prioridad&gt;" not in user


def test_output_format_changes_the_system_instructions() -> None:
    table_system, _ = render_estimation_prompt(_request(output_format=OutputFormat.PHASES_TABLE))
    narrative_system, _ = render_estimation_prompt(_request(output_format=OutputFormat.NARRATIVE))

    assert FORMAT_KEYWORD in table_system
    assert FORMAT_KEYWORD not in narrative_system


def test_detail_level_adds_per_phase_assumptions_only_when_detailed() -> None:
    detailed_system, _ = render_estimation_prompt(_request(detail_level=DetailLevel.DETAILED))
    summary_system, _ = render_estimation_prompt(_request(detail_level=DetailLevel.SUMMARY))

    assert DETAILED_INSTRUCTION in detailed_system
    assert DETAILED_INSTRUCTION not in summary_system


def test_reference_projects_are_listed_only_when_present() -> None:
    _, without_references = render_estimation_prompt(_request())
    _, with_references = render_estimation_prompt(
        _request(
            reference_projects=[
                ReferenceProject(
                    name="Clínica Norte",
                    summary="App de citas para tres veterinarios.",
                    estimated_hours=90,
                )
            ]
        )
    )

    assert "Proyectos de referencia:" not in without_references
    assert "Clínica Norte" in with_references
    assert "90 h" in with_references


def test_v2_changes_the_tone_and_keeps_the_description_block() -> None:
    v1_system, _ = render_estimation_prompt(_request(), version="v1")
    v2_system, v2_user = render_estimation_prompt(_request(), version="v2")

    assert V2_TONE not in v1_system
    assert V2_TONE in v2_system
    assert v1_system != v2_system
    assert f"<project_description>\n{DESCRIPTION}\n</project_description>" in v2_user
    assert v2_user.startswith("Revisa este encargo y estima en rangos.")


def test_render_logs_version_and_content_hash() -> None:
    longer = DESCRIPTION + " También quieren un informe mensual."
    with capture_logs() as logs:
        render_estimation_prompt(_request())
        render_estimation_prompt(_request(description=longer), version="v2")

    assert [entry["event"] for entry in logs] == [
        "estimation_prompt_rendered",
        "estimation_prompt_rendered",
    ]
    assert logs[0]["prompt_version"] == "v1"
    assert logs[1]["prompt_version"] == "v2"
    assert logs[0]["prompt_sha256"] != logs[1]["prompt_sha256"]
    assert len(logs[0]["prompt_sha256"]) == 64


def test_unknown_prompt_version_is_rejected() -> None:
    with pytest.raises(UnknownPromptVersion):
        render_estimation_prompt(_request(), version="v9")
    with pytest.raises(UnknownPromptVersion):
        render_estimation_prompt(_request(), version="../v1")
