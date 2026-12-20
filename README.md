# Estimador CAG

Servicio FastAPI que recibe un encargo tipado y devuelve una estimación de software. El prompt vive en plantillas Jinja versionadas. Los ejemplos de referencia van dentro de cada versión del prompt. No hay base de datos ni retrieval.

El enunciado de la sesión 1 está en [exercice.md](exercice.md). La carpeta `solved/` es una referencia aparte y no forma parte de este servicio.

## Requisitos

- Python 3.12, gestionado por [uv](https://docs.astral.sh/uv/)
- Docker, si se arranca con Compose
- Una API key de OpenAI o de Anthropic

## Arranque local

```powershell
uv sync
copy .env.example .env
uv run uvicorn app.main:app --reload
```

En otra terminal, el formulario:

```powershell
uv run streamlit run streamlit_app.py
```

Rellena en `.env` la clave del proveedor indicado por `LLM_PROVIDER`.

- OpenAI: `LLM_PROVIDER=openai` y `LLM_MODEL=gpt-4o-mini`
- Anthropic: `LLM_PROVIDER=anthropic` y `LLM_MODEL=claude-haiku-4-5`

- Salud: http://localhost:8000/health
- Swagger: http://localhost:8000/docs
- Formulario: http://localhost:8501
- Estimación transaccional: `POST /api/v1/estimate`
- Sesión: `POST /sessions`
- Estimación conversacional: `POST /sessions/{session_id}/estimate`

Cuerpo:

```json
{
  "description": "Una clínica quiere una aplicación para reservar citas y avisar a los tutores.",
  "project_type": "mobile_app",
  "detail_level": "medium",
  "output_format": "phases_table"
}
```

La query `prompt_version` elige la plantilla. Por defecto es `v1`. `v2` usa un tono más conservador y estima en rangos. Un campo opcional `reference_projects` añade proyectos similares al mensaje de usuario.

Si el formulario no corre en la misma máquina que la API, define `ESTIMATOR_API_URL` o cambia la URL en la barra lateral.

## Docker

```powershell
docker compose up --build
```

`.env` no entra en la imagen. Compose lo inyecta al arrancar el contenedor. El formulario se arranca en local, fuera de Compose.

## Pruebas

```powershell
uv run pytest
```

Las pruebas del endpoint usan un modelo falso. Las de `tests/prompts` renderizan las plantillas y no llaman a OpenAI ni a Anthropic.

## Prompts

Las plantillas están en `app/prompts/estimation/v1` y `app/prompts/estimation/v2`. Cada versión tiene `system.j2`, `user.j2` y `examples.j2`. Una versión nueva es un directorio `vN` junto a los anteriores; el endpoint la acepta con `?prompt_version=vN`.

## Sesión 5 — Memoria conversacional y adjuntos

`POST /sessions` crea una sesión vacía y devuelve un `session_id`. `POST /sessions/{session_id}/estimate` recibe `multipart/form-data` con `transcript`, los campos tipados del formulario y adjuntos opcionales. `GET /sessions/{session_id}` muestra el `project_metadata` y el tamaño del historial.

El historial y los hechos del proyecto viven separados. `ConversationHistory` guarda los últimos `MAX_CONVERSATION_TURNS` pares user+assistant. El system prompt se regenera en cada turno e incluye un bloque `<project_metadata>`. Si la sesión acaba de nacer, ese bloque está vacío.

Los adjuntos siguen el camino B: el servicio extrae el texto con `pypdf` y `python-docx` y lo concatena a la transcripción con el separador `--- attachment: filename ---`. Así el modelo sigue recibiendo texto, el wrapper no queda atado a la Files API de un proveedor y el mismo texto podrá trocearse más adelante.

Tras cada estimación, una segunda llamada al mismo `LanguageModel` extrae `project_metadata` en JSON. Se eligió el extractor frente a una heurística porque el usuario puede parafrasear el nombre, el equipo o el alcance. Si esa llamada falla, se conserva la metadata anterior.

La memoria vive en un diccionario del proceso. Un reinicio la borra; en esta fase no hace falta Redis ni base de datos.

```powershell
uv run pytest tests/test_sessions.py
```
