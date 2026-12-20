"""Extracción local de texto desde adjuntos PDF y Word.

El servicio lee el archivo, saca el texto y lo concatena a la transcripción.
Así el wrapper del modelo sigue recibiendo texto, con independencia del
proveedor, y el mismo texto podrá trocearse más adelante para retrieval.
"""

import io
from pathlib import PurePosixPath

import structlog

log = structlog.get_logger()

_SUPPORTED_EXTS = {".pdf", ".docx"}


class AttachmentExtractionError(Exception):
    def __init__(self, filename: str, message: str) -> None:
        super().__init__(message)
        self.filename = filename
        self.message = message


class UnsupportedAttachmentError(AttachmentExtractionError):
    pass


def extract_text(*, filename: str, content: bytes, max_chars: int) -> str:
    extension = PurePosixPath(filename).suffix.lower()
    if extension not in _SUPPORTED_EXTS:
        raise UnsupportedAttachmentError(
            filename,
            f"Unsupported attachment extension {extension!r}",
        )
    try:
        if extension == ".pdf":
            text = _extract_pdf(content)
        else:
            text = _extract_docx(content)
    except AttachmentExtractionError:
        raise
    except Exception as exc:
        raise AttachmentExtractionError(
            filename,
            f"Failed to extract text from {filename}",
        ) from exc

    text = text.strip()
    if not text:
        log.info("attachment_extracted_empty", filename=filename)
        return ""
    if len(text) > max_chars:
        log.info(
            "attachment_truncated",
            filename=filename,
            original_chars=len(text),
            kept_chars=max_chars,
        )
        return text[:max_chars]
    return text


def enrich_transcript(*, transcript: str, attachments: list[tuple[str, str]]) -> str:
    if not attachments:
        return transcript
    parts = [transcript.strip()]
    for filename, text in attachments:
        if not text:
            continue
        parts.append(f"--- attachment: {filename} ---\n{text}\n--- end attachment ---")
    return "\n\n".join(parts)


def _extract_pdf(content: bytes) -> str:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(content))
    parts: list[str] = []
    for page in reader.pages:
        text = page.extract_text() or ""
        if text.strip():
            parts.append(text)
    return "\n\n".join(parts)


def _extract_docx(content: bytes) -> str:
    from docx import Document

    document = Document(io.BytesIO(content))
    paragraphs = [paragraph.text for paragraph in document.paragraphs if paragraph.text.strip()]
    return "\n".join(paragraphs)
