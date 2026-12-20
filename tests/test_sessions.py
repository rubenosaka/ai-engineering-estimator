import json
from collections.abc import AsyncIterator

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app, get_language_model
from app.services.llm import ChatMessage, Completion, TokenUsage
from app.sessions import get_session, reset_sessions

FIRST_TRANSCRIPT = (
    "Queremos estimar un CRM llamado Nimbus en React y Postgres para el equipo de ventas."
)
SECOND_TRANSCRIPT = "Añade un módulo de facturación con Stripe sobre el mismo CRM."
BASE_FORM = {
    "project_type": "web_saas",
    "detail_level": "medium",
    "output_format": "phases_table",
}


class SessionFakeModel:
    def __init__(self) -> None:
        self.calls: list[list[ChatMessage]] = []

    def complete(self, messages: list[ChatMessage]) -> Completion:
        self.calls.append(list(messages))
        system = messages[0].content
        latest_user = messages[-1].content
        if system.startswith("Eres un extractor"):
            content = json.dumps(_metadata_for(latest_user))
        elif "videoconsulta" in latest_user:
            content = "Estimación: incluye videoconsulta"
        else:
            content = "Estimación: alcance base"
        return Completion(
            content=content,
            model="fake-model",
            provider="openai",
            usage=TokenUsage(input_tokens=12, output_tokens=8, total_tokens=20),
        )


def _metadata_for(text: str) -> dict[str, object]:
    if "Stripe" in text or "facturación" in text:
        return {
            "project_name": None,
            "assumed_team_size": None,
            "mentioned_technologies": ["Stripe"],
            "agreed_scope": "CRM Nimbus con facturación Stripe.",
        }
    return {
        "project_name": "Nimbus",
        "assumed_team_size": 3,
        "mentioned_technologies": ["React", "Postgres"],
        "agreed_scope": "CRM para el equipo de ventas.",
    }


def _pdf_with_text(text: str) -> bytes:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 20 100 Td ({escaped}) Tj ET"
    objects = [
        "1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n",
        "2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n",
        (
            "3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 400 200] "
            "/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n"
        ),
        f"4 0 obj << /Length {len(stream.encode())} >> stream\n{stream}\nendstream endobj\n",
        "5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n",
    ]
    body = "%PDF-1.1\n"
    offsets = [0]
    for obj in objects:
        offsets.append(len(body.encode()))
        body += obj
    xref_start = len(body.encode())
    xref = ["xref\n", f"0 {len(objects) + 1}\n", "0000000000 65535 f \n"]
    xref.extend(f"{offset:010d} 00000 n \n" for offset in offsets[1:])
    trailer = (
        f"trailer << /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_start}\n%%EOF\n"
    )
    return (body + "".join(xref) + trailer).encode()


@pytest.fixture
async def async_client() -> AsyncIterator[tuple[AsyncClient, SessionFakeModel]]:
    reset_sessions()
    fake = SessionFakeModel()
    app.dependency_overrides[get_language_model] = lambda: fake
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        yield client, fake
    app.dependency_overrides.clear()
    reset_sessions()


def _estimation_calls(fake: SessionFakeModel) -> list[list[ChatMessage]]:
    return [call for call in fake.calls if not call[0].content.startswith("Eres un extractor")]


@pytest.mark.asyncio
async def test_two_turns_update_project_metadata(
    async_client: tuple[AsyncClient, SessionFakeModel],
) -> None:
    client, fake = async_client
    created = await client.post("/sessions")
    assert created.status_code == 201
    session_id = created.json()["session_id"]

    first = await client.post(
        f"/sessions/{session_id}/estimate",
        data={**BASE_FORM, "transcript": FIRST_TRANSCRIPT},
    )
    assert first.status_code == 200, first.text
    first_body = first.json()
    assert first_body["text"]
    assert first_body["prompt_version"] == "v1"
    assert first_body["project_metadata"]["project_name"] == "Nimbus"
    assert first_body["project_metadata"]["mentioned_technologies"] == ["React", "Postgres"]

    second = await client.post(
        f"/sessions/{session_id}/estimate",
        data={**BASE_FORM, "transcript": SECOND_TRANSCRIPT},
    )
    assert second.status_code == 200, second.text
    metadata = second.json()["project_metadata"]
    assert metadata["project_name"] == "Nimbus"
    assert metadata["assumed_team_size"] == 3
    assert metadata["mentioned_technologies"] == ["React", "Postgres", "Stripe"]
    assert "facturación" in metadata["agreed_scope"].lower()

    info = await client.get(f"/sessions/{session_id}")
    assert info.status_code == 200
    assert info.json()["metadata"]["project_name"] == "Nimbus"

    second_estimation = _estimation_calls(fake)[1]
    assert second_estimation[0].role == "system"
    assert "Nimbus" in second_estimation[0].content
    assert any(message.role == "assistant" for message in second_estimation)


@pytest.mark.asyncio
async def test_pdf_attachment_changes_the_estimation(
    async_client: tuple[AsyncClient, SessionFakeModel],
) -> None:
    client, fake = async_client
    session_id = (await client.post("/sessions")).json()["session_id"]
    transcript = "Necesitamos una estimación a partir de la transcripción y del pliego adjunto."

    without_attachment = await client.post(
        f"/sessions/{session_id}/estimate",
        data={**BASE_FORM, "transcript": transcript},
    )
    assert without_attachment.status_code == 200, without_attachment.text
    assert without_attachment.json()["text"] == "Estimación: alcance base"

    other_session = (await client.post("/sessions")).json()["session_id"]
    with_attachment = await client.post(
        f"/sessions/{other_session}/estimate",
        data={**BASE_FORM, "transcript": transcript},
        files=[
            (
                "attachments",
                (
                    "pliego.pdf",
                    _pdf_with_text("El alcance incluye videoconsulta"),
                    "application/pdf",
                ),
            )
        ],
    )
    assert with_attachment.status_code == 200, with_attachment.text
    assert with_attachment.json()["text"] == "Estimación: incluye videoconsulta"
    user_message = _estimation_calls(fake)[-1][-1].content
    assert "--- attachment: pliego.pdf ---" in user_message
    assert "videoconsulta" in user_message


@pytest.mark.asyncio
async def test_eight_turns_never_exceed_the_sliding_window(
    async_client: tuple[AsyncClient, SessionFakeModel],
) -> None:
    client, fake = async_client
    session_id = (await client.post("/sessions")).json()["session_id"]
    max_turns = get_session(session_id).history.max_turns

    for turn in range(8):
        response = await client.post(
            f"/sessions/{session_id}/estimate",
            data={
                **BASE_FORM,
                "transcript": f"Turno {turn}: refinamos el alcance del CRM para el equipo de ventas.",
            },
        )
        assert response.status_code == 200, response.text

    for call in _estimation_calls(fake):
        history_pairs = sum(1 for message in call if message.role == "assistant")
        assert history_pairs <= max_turns
        assert call[0].role == "system"

    session = get_session(session_id)
    assert session.history.turn_count() <= max_turns
    assert len(session.history.messages) <= max_turns * 2
