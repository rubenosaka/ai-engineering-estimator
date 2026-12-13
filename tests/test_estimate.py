from fastapi.testclient import TestClient

from app.main import app, get_language_model
from app.prompts.loader import render_estimation_prompt
from app.schemas.estimation import DetailLevel, EstimationRequest, OutputFormat, ProjectType
from app.services.estimation import stream_estimation
from app.services.llm import ChatMessage, Completion, LanguageModelError, StreamUpdate, TokenUsage

DESCRIPTION = (
    "El cliente marca como <prioridad> el aviso por SMS y no quiere una app nativa extra."
)

PAYLOAD = {
    "description": DESCRIPTION,
    "project_type": "mobile_app",
    "detail_level": "medium",
    "output_format": "phases_table",
}


class FakeLanguageModel:
    def __init__(self) -> None:
        self.messages: list[ChatMessage] = []

    def complete(self, messages: list[ChatMessage]) -> Completion:
        self.messages = messages
        return Completion(
            content="## Estimación: Avisos por SMS\n\n**Total estimado: 90 horas**",
            model="fake-model",
            provider="openai",
            usage=TokenUsage(
                input_tokens=12,
                output_tokens=8,
                total_tokens=20,
                cached_tokens=4,
                cache_write_tokens=1,
            ),
        )


def _request() -> EstimationRequest:
    return EstimationRequest(
        description=DESCRIPTION,
        project_type=ProjectType.MOBILE_APP,
        detail_level=DetailLevel.MEDIUM,
        output_format=OutputFormat.PHASES_TABLE,
    )


def test_estimate_returns_the_model_response(client: TestClient) -> None:
    fake = FakeLanguageModel()
    app.dependency_overrides[get_language_model] = lambda: fake

    response = client.post("/api/v1/estimate", json=PAYLOAD)

    assert response.status_code == 200
    assert response.json() == {
        "text": "## Estimación: Avisos por SMS\n\n**Total estimado: 90 horas**",
        "prompt_version": "v1",
        "model": "fake-model",
        "provider": "openai",
        "usage": {
            "input_tokens": 12,
            "output_tokens": 8,
            "total_tokens": 20,
            "cached_tokens": 4,
            "cache_write_tokens": 1,
        },
    }
    assert [message.role for message in fake.messages] == ["system", "user"]
    assert "confidence_pct" in fake.messages[0].content
    assert DESCRIPTION not in fake.messages[0].content
    description_block = f"<project_description>\n{DESCRIPTION}\n</project_description>"
    assert description_block in fake.messages[1].content
    assert "&lt;prioridad&gt;" not in fake.messages[1].content


def test_estimate_uses_the_requested_prompt_version(client: TestClient) -> None:
    fake = FakeLanguageModel()
    app.dependency_overrides[get_language_model] = lambda: fake

    response = client.post("/api/v1/estimate?prompt_version=v2", json=PAYLOAD)

    assert response.status_code == 200
    assert response.json()["prompt_version"] == "v2"
    tone = "Da siempre un rango de horas y el principal riesgo de desviación."
    assert tone in fake.messages[0].content
    assert fake.messages[1].content.startswith("Revisa este encargo y estima en rangos.")


def test_estimate_passes_reference_projects_to_the_user_message(client: TestClient) -> None:
    fake = FakeLanguageModel()
    app.dependency_overrides[get_language_model] = lambda: fake
    payload = {
        **PAYLOAD,
        "reference_projects": [
            {
                "name": "Clínica Norte",
                "summary": "App de citas para tres veterinarios.",
                "estimated_hours": 90,
            }
        ],
    }

    response = client.post("/api/v1/estimate", json=payload)

    assert response.status_code == 200
    assert "Clínica Norte" in fake.messages[1].content
    assert "Clínica Norte" not in fake.messages[0].content


def test_stream_estimation_uses_the_rendered_prompt_and_yields_deltas() -> None:
    class StreamingModel:
        def __init__(self) -> None:
            self.messages: list[ChatMessage] = []

        def stream(self, messages: list[ChatMessage]) -> list[StreamUpdate]:
            self.messages = messages
            return [
                StreamUpdate(text="## "),
                StreamUpdate(text="Estimación"),
                StreamUpdate(
                    model="fake-model",
                    usage=TokenUsage(input_tokens=3, output_tokens=2, total_tokens=5),
                ),
            ]

    system, user = render_estimation_prompt(_request())
    streaming = StreamingModel()

    updates = list(stream_estimation(system, user, streaming))

    assert "".join(update.text for update in updates) == "## Estimación"
    assert updates[-1].model == "fake-model"
    assert updates[-1].usage is not None
    assert updates[-1].usage.input_tokens == 3
    assert streaming.messages == [
        ChatMessage(role="system", content=system),
        ChatMessage(role="user", content=user),
    ]


def test_estimate_rejects_a_short_description(client: TestClient) -> None:
    app.dependency_overrides[get_language_model] = lambda: FakeLanguageModel()

    response = client.post("/api/v1/estimate", json={**PAYLOAD, "description": "demasiado corta"})

    assert response.status_code == 422


def test_estimate_rejects_an_unknown_prompt_version(client: TestClient) -> None:
    fake = FakeLanguageModel()
    app.dependency_overrides[get_language_model] = lambda: fake

    response = client.post("/api/v1/estimate?prompt_version=../v1", json=PAYLOAD)

    assert response.status_code == 400
    assert response.json()["detail"] == "Unknown prompt version"
    assert fake.messages == []


def test_estimate_hides_provider_errors(client: TestClient) -> None:
    class FailingLanguageModel:
        def complete(self, messages: list[ChatMessage]) -> Completion:
            raise LanguageModelError("secret sk-test should not leak")

    app.dependency_overrides[get_language_model] = lambda: FailingLanguageModel()

    response = client.post("/api/v1/estimate", json=PAYLOAD)

    assert response.status_code == 500
    assert response.json()["detail"] == "Estimation failed"
    assert "sk-test" not in response.text
