from collections.abc import Iterator
from time import perf_counter

import streamlit as st

from app.config import get_settings
from app.context.examples import ESTIMATION_EXAMPLES
from app.services.estimation import stream_estimation
from app.services.llm import LanguageModel, LanguageModelError, TokenUsage
from app.services.prompt import build_system_prompt
from app.services.providers.factory import build_language_model

SYSTEM_PROMPT = build_system_prompt(ESTIMATION_EXAMPLES)
FAILURE = "No se pudo generar la estimación. Revisa el proveedor y la API key en el archivo .env."


def _load_language_model() -> LanguageModel | None:
    try:
        return build_language_model(get_settings())
    except LanguageModelError:
        return None


def _iter_estimation(
    transcription: str,
    language_model: LanguageModel | None,
    captured: dict[str, object],
) -> Iterator[str]:
    if language_model is None:
        yield FAILURE
        return
    started = perf_counter()
    model_name = get_settings().LLM_MODEL
    usage: TokenUsage | None = None
    try:
        for update in stream_estimation(transcription, language_model):
            if update.model:
                model_name = update.model
            if update.usage is not None:
                usage = update.usage
            if update.text:
                yield update.text
    except LanguageModelError:
        yield FAILURE
        return
    captured["model"] = model_name
    captured["input_tokens"] = usage.input_tokens if usage else 0
    captured["output_tokens"] = usage.output_tokens if usage else 0
    captured["elapsed_s"] = perf_counter() - started


def _render_sidebar() -> None:
    metrics = st.session_state.get("last_metrics")
    with st.sidebar:
        st.header("Contexto CAG")
        st.text_area("System prompt activo", SYSTEM_PROMPT, height=280, disabled=True)
        st.subheader("Ejemplos inyectados")
        for index, example in enumerate(ESTIMATION_EXAMPLES, start=1):
            with st.expander(f"Ejemplo {index}"):
                st.markdown(example.meeting_summary)
                st.markdown(example.estimation)
        st.subheader("Última llamada")
        if not metrics:
            st.caption("Aún no hay ninguna llamada en esta sesión.")
            return
        st.markdown(f"**Modelo:** `{metrics['model']}`")
        left, right = st.columns(2)
        left.metric("Tokens de entrada", metrics["input_tokens"])
        right.metric("Tokens de salida", metrics["output_tokens"])
        st.metric("Tiempo de respuesta", f"{metrics['elapsed_s']:.2f} s")


def _render_chat(language_model: LanguageModel | None) -> bool:
    if "messages" not in st.session_state:
        st.session_state.messages = []
    for message in st.session_state.messages:
        with st.chat_message(message["role"]):
            st.markdown(message["content"])
    prompt = st.chat_input("Pega aquí la transcripción de la reunión")
    if prompt is None or not prompt.strip():
        return False
    transcription = prompt.strip()
    st.session_state.messages.append({"role": "user", "content": transcription})
    with st.chat_message("user"):
        st.markdown(transcription)
    captured: dict[str, object] = {}
    with st.chat_message("assistant"):
        response = st.write_stream(_iter_estimation(transcription, language_model, captured))
    answer = response if isinstance(response, str) else "".join(str(part) for part in response)
    st.session_state.messages.append({"role": "assistant", "content": answer})
    if captured:
        st.session_state.last_metrics = captured
    return True


st.set_page_config(page_title="Estimador de software")
st.title("Estimador de software")
st.caption("Pega la transcripción de una reunión. La estimación aparece a medida que se genera.")

model = _load_language_model()
if model is None:
    st.error(FAILURE)

_render_sidebar()
if _render_chat(model):
    st.rerun()
