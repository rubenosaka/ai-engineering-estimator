import os
from time import perf_counter

import httpx
import streamlit as st
from pydantic import ValidationError

from app.schemas.estimation import (
    DetailLevel,
    OutputFormat,
    ProjectType,
)
from app.sessions import ProjectMetadata

FAILURE = "No se pudo generar la estimación. Revisa el proveedor y la API key en el archivo .env."
UNREACHABLE = (
    "No se alcanza el servicio de estimación. Arranca la API y revisa la URL del servicio."
)
INVALID_FORM = "Revisa el formulario. La transcripción no puede estar vacía."

PROJECT_TYPE_LABELS = {
    ProjectType.MOBILE_APP: "Aplicación móvil",
    ProjectType.WEB_SAAS: "SaaS web",
    ProjectType.INTERNAL_TOOL: "Herramienta interna",
    ProjectType.DATA_PIPELINE: "Pipeline de datos",
}
DETAIL_LABELS = {
    DetailLevel.SUMMARY: "Resumen",
    DetailLevel.MEDIUM: "Medio",
    DetailLevel.DETAILED: "Detallado",
}
FORMAT_LABELS = {
    OutputFormat.PHASES_TABLE: "Tabla de fases",
    OutputFormat.LINE_ITEMS: "Partidas",
    OutputFormat.NARRATIVE: "Narrativa",
}


def _error_message(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return FAILURE
    detail = payload.get("detail", FAILURE)
    if detail == "Estimation failed":
        return FAILURE
    if detail == "Unknown prompt version":
        return "La versión del prompt no existe."
    if detail == "Session not found":
        return "La sesión ya no existe. Empieza una conversación nueva."
    if detail == "Unsupported attachment":
        return "Solo se admiten adjuntos PDF o Word (.docx)."
    if detail == "Attachment extraction failed":
        return "No se pudo leer uno de los adjuntos."
    if isinstance(detail, str):
        return detail
    return INVALID_FORM


def _create_session(api_base: str) -> str:
    response = httpx.post(f"{api_base.rstrip('/')}/sessions", timeout=30)
    response.raise_for_status()
    session_id = response.json()["session_id"]
    if not isinstance(session_id, str):
        raise httpx.HTTPError("invalid session")
    return session_id


def _post_estimate(
    api_base: str,
    session_id: str,
    data: dict[str, str],
    files: list[tuple[str, tuple[str, bytes, str]]],
    prompt_version: str,
) -> dict[str, object]:
    url = f"{api_base.rstrip('/')}/sessions/{session_id}/estimate"
    response = httpx.post(
        url,
        params={"prompt_version": prompt_version},
        data=data,
        files=files or None,
        timeout=120,
    )
    response.raise_for_status()
    body = response.json()
    if not isinstance(body, dict):
        raise httpx.HTTPError("invalid response")
    return body


def _store_session(session_id: str) -> None:
    st.session_state.session_id = session_id
    st.session_state.turns = []
    st.session_state.project_metadata = ProjectMetadata().model_dump()
    st.session_state.last_call = None


def _ensure_session(api_base: str) -> str | None:
    session_id = st.session_state.get("session_id")
    if isinstance(session_id, str) and session_id:
        return session_id
    try:
        session_id = _create_session(api_base)
    except httpx.HTTPError:
        st.error(UNREACHABLE)
        return None
    _store_session(session_id)
    return session_id


def _reset_conversation(api_base: str) -> None:
    try:
        session_id = _create_session(api_base)
    except httpx.HTTPError:
        st.error(UNREACHABLE)
        return
    _store_session(session_id)


def _render_sidebar() -> str:
    with st.sidebar:
        st.header("Servicio")
        api_base = st.text_input(
            "URL del servicio",
            os.getenv("ESTIMATOR_API_URL", "http://localhost:8000"),
        )
        st.caption("El prompt vive en plantillas versionadas del servicio, no en este formulario.")
        session_id = st.session_state.get("session_id")
        if session_id:
            st.markdown(f"**Sesión:** `{session_id}`")
        if st.button("Nueva conversación"):
            _reset_conversation(api_base)
            st.rerun()
        st.subheader("project_metadata")
        metadata = st.session_state.get("project_metadata") or ProjectMetadata().model_dump()
        st.json(metadata)
        call = st.session_state.get("last_call")
        st.subheader("Última llamada")
        if not call:
            st.caption("Aún no hay ninguna llamada en esta sesión.")
            return api_base
        usage = call["usage"]
        st.markdown(f"**Modelo:** `{call['model']}`")
        st.markdown(f"**Prompt:** `{call['prompt_version']}`")
        left, right = st.columns(2)
        left.metric("Tokens de entrada", usage["input_tokens"])
        right.metric("Tokens de salida", usage["output_tokens"])
        st.metric("Tiempo de respuesta", f"{call['elapsed_s']:.2f} s")
        return api_base


def _render_form() -> tuple[dict[str, str], list[tuple[str, tuple[str, bytes, str]]], str] | None:
    with st.form("estimate"):
        transcript = st.text_area(
            "Transcripción",
            height=180,
            placeholder="Qué hay que construir, qué cambia respecto al turno anterior y qué queda fuera.",
        )
        project_column, detail_column, format_column = st.columns(3)
        project_type = project_column.selectbox(
            "Tipo de proyecto",
            options=list(ProjectType),
            format_func=PROJECT_TYPE_LABELS.get,
        )
        detail_level = detail_column.selectbox(
            "Nivel de detalle",
            options=list(DetailLevel),
            index=1,
            format_func=DETAIL_LABELS.get,
        )
        output_format = format_column.selectbox(
            "Formato de salida",
            options=list(OutputFormat),
            format_func=FORMAT_LABELS.get,
        )
        prompt_version = st.selectbox("Versión del prompt", ["v1", "v2"])
        uploads = st.file_uploader(
            "Adjuntos PDF o Word",
            type=["pdf", "docx"],
            accept_multiple_files=True,
        )
        submitted = st.form_submit_button("Estimar")
    if not submitted:
        return None
    if not transcript.strip():
        st.error(INVALID_FORM)
        return None
    files: list[tuple[str, tuple[str, bytes, str]]] = []
    for upload in uploads or []:
        mime = upload.type or "application/octet-stream"
        files.append(("attachments", (upload.name, upload.getvalue(), mime)))
    data = {
        "transcript": transcript.strip(),
        "project_type": project_type.value,
        "detail_level": detail_level.value,
        "output_format": output_format.value,
    }
    return data, files, prompt_version


def _run_estimate(
    api_base: str,
    session_id: str,
    pending: tuple[dict[str, str], list[tuple[str, tuple[str, bytes, str]]], str],
) -> bool:
    data, files, prompt_version = pending
    started = perf_counter()
    try:
        with st.spinner("Generando la estimación..."):
            body = _post_estimate(api_base, session_id, data, files, prompt_version)
    except httpx.HTTPStatusError as error:
        st.error(_error_message(error.response))
        return False
    except httpx.HTTPError:
        st.error(UNREACHABLE)
        return False
    body["elapsed_s"] = perf_counter() - started
    st.session_state.last_call = body
    metadata = body.get("project_metadata")
    if isinstance(metadata, dict):
        try:
            st.session_state.project_metadata = ProjectMetadata.model_validate(
                metadata
            ).model_dump()
        except ValidationError:
            st.session_state.project_metadata = metadata
    turns = list(st.session_state.get("turns") or [])
    turns.append({"transcript": data["transcript"], "estimation": body["text"]})
    st.session_state.turns = turns
    return True


def _render_turns() -> None:
    turns = st.session_state.get("turns") or []
    if not turns:
        return
    st.subheader("Conversación")
    for index, turn in enumerate(turns, start=1):
        st.markdown(f"**Turno {index}**")
        st.caption(turn["transcript"])
        st.markdown(turn["estimation"])


st.set_page_config(page_title="Estimador de software")
st.title("Estimador de software")
st.caption(
    "Refina el alcance a lo largo de varios turnos. "
    "La sesión recuerda el proyecto y acepta adjuntos PDF o Word."
)

api_base = _render_sidebar()
had_session = bool(st.session_state.get("session_id"))
session_id = _ensure_session(api_base)
if session_id and not had_session:
    st.rerun()
pending = _render_form()
if session_id and pending is not None and _run_estimate(api_base, session_id, pending):
    st.rerun()
_render_turns()
