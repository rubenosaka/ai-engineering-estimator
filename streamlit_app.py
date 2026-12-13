import json
import os
import urllib.error
import urllib.parse
import urllib.request
from time import perf_counter

import streamlit as st
from pydantic import ValidationError

from app.schemas.estimation import (
    DetailLevel,
    EstimationRequest,
    OutputFormat,
    ProjectType,
    ReferenceProject,
)

FAILURE = "No se pudo generar la estimación. Revisa el proveedor y la API key en el archivo .env."
UNREACHABLE = (
    "No se alcanza el servicio de estimación. Arranca la API y revisa la URL del servicio."
)
INVALID_FORM = (
    "Revisa el formulario. La descripción necesita entre 20 y 2000 caracteres "
    "y un proyecto de referencia, si lo rellenas, tiene que estar completo."
)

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


def _error_message(error: urllib.error.HTTPError) -> str:
    raw = error.read().decode()
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError:
        return FAILURE
    detail = payload.get("detail", FAILURE)
    if detail == "Estimation failed":
        return FAILURE
    if detail == "Unknown prompt version":
        return "La versión del prompt no existe."
    if isinstance(detail, str):
        return detail
    return INVALID_FORM


def _post_estimate(
    api_base: str,
    payload: dict[str, object],
    prompt_version: str,
) -> dict[str, object]:
    query = urllib.parse.urlencode({"prompt_version": prompt_version})
    url = f"{api_base.rstrip('/')}/api/v1/estimate?{query}"
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=120) as response:
        body = json.loads(response.read().decode())
    if not isinstance(body, dict):
        raise urllib.error.URLError("invalid response")
    return body


def _render_sidebar() -> str:
    with st.sidebar:
        st.header("Servicio")
        api_base = st.text_input(
            "URL del servicio",
            os.getenv("ESTIMATOR_API_URL", "http://localhost:8000"),
        )
        st.caption("El prompt vive en plantillas versionadas del servicio, no en este formulario.")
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


def _render_form() -> tuple[EstimationRequest, str] | None:
    with st.form("estimate"):
        description = st.text_area(
            "Descripción del proyecto",
            height=180,
            max_chars=2000,
            placeholder="Qué hay que construir, para quién y qué queda fuera.",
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
        st.caption("Proyecto de referencia, opcional")
        reference_name = st.text_input("Nombre")
        reference_summary = st.text_area("Resumen", height=80)
        reference_hours = st.number_input(
            "Horas estimadas",
            min_value=0,
            max_value=100_000,
            value=0,
            step=1,
        )
        submitted = st.form_submit_button("Estimar")
    if not submitted:
        return None
    reference_projects = None
    try:
        if reference_name.strip() or reference_summary.strip() or reference_hours:
            reference_projects = [
                ReferenceProject(
                    name=reference_name.strip(),
                    summary=reference_summary.strip(),
                    estimated_hours=int(reference_hours),
                )
            ]
        request = EstimationRequest(
            description=description.strip(),
            project_type=project_type,
            detail_level=detail_level,
            output_format=output_format,
            reference_projects=reference_projects,
        )
    except ValidationError:
        st.error(INVALID_FORM)
        return None
    return request, prompt_version


def _run_estimate(api_base: str, pending: tuple[EstimationRequest, str]) -> bool:
    request, prompt_version = pending
    started = perf_counter()
    try:
        with st.spinner("Generando la estimación..."):
            body = _post_estimate(
                api_base,
                request.model_dump(mode="json", exclude_none=True),
                prompt_version,
            )
    except urllib.error.HTTPError as error:
        st.error(_error_message(error))
        return False
    except (urllib.error.URLError, TimeoutError):
        st.error(UNREACHABLE)
        return False
    body["elapsed_s"] = perf_counter() - started
    st.session_state.last_call = body
    return True


def _render_result() -> None:
    call = st.session_state.get("last_call")
    if not call:
        return
    st.subheader("Estimación")
    st.caption(f"Prompt {call['prompt_version']} · {call['provider']} · {call['model']}")
    st.markdown(call["text"])


st.set_page_config(page_title="Estimador de software")
st.title("Estimador de software")
st.caption(
    "Describe el encargo. La estimación usa el tipo de proyecto, "
    "el detalle y el formato que elijas."
)

api_base = _render_sidebar()
pending = _render_form()
if pending is not None and _run_estimate(api_base, pending):
    st.rerun()
_render_result()
