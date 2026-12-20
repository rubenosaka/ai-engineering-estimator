from collections.abc import Iterator
from typing import Literal, Protocol

from pydantic import BaseModel, Field


class ChatMessage(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class TokenUsage(BaseModel):
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    total_tokens: int = Field(ge=0)
    cached_tokens: int = Field(ge=0, default=0)
    cache_write_tokens: int = Field(ge=0, default=0)


class Completion(BaseModel):
    content: str
    model: str
    provider: str
    usage: TokenUsage


class StreamUpdate(BaseModel):
    text: str = ""
    model: str | None = None
    usage: TokenUsage | None = None


class LanguageModel(Protocol):
    def complete(self, messages: list[ChatMessage]) -> Completion: ...

    def stream(self, messages: list[ChatMessage]) -> Iterator[StreamUpdate]: ...


class LanguageModelError(Exception):
    pass
