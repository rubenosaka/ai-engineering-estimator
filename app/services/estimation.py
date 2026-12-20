from collections.abc import Iterator

from pydantic import BaseModel

from app.services.llm import ChatMessage, Completion, LanguageModel, StreamUpdate, TokenUsage


class Estimation(BaseModel):
    text: str
    model: str
    provider: str
    usage: TokenUsage


def _messages(system: str, user: str) -> list[ChatMessage]:
    return [
        ChatMessage(role="system", content=system),
        ChatMessage(role="user", content=user),
    ]


def generate_estimation(system: str, user: str, language_model: LanguageModel) -> Estimation:
    return generate_from_messages(_messages(system, user), language_model)


def generate_from_messages(
    messages: list[ChatMessage],
    language_model: LanguageModel,
) -> Estimation:
    completion: Completion = language_model.complete(messages)
    return Estimation(
        text=completion.content,
        model=completion.model,
        provider=completion.provider,
        usage=completion.usage,
    )


def stream_estimation(
    system: str,
    user: str,
    language_model: LanguageModel,
) -> Iterator[StreamUpdate]:
    yield from language_model.stream(_messages(system, user))
