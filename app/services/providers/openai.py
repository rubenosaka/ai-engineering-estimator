from collections.abc import Iterator

from openai import OpenAI, OpenAIError

from app.services.llm import ChatMessage, Completion, LanguageModelError, StreamUpdate, TokenUsage
from app.services.providers.messages import to_openai_messages

MAX_TOKENS = 4000


def _usage(usage: object | None) -> TokenUsage:
    if usage is None:
        return TokenUsage(input_tokens=0, output_tokens=0, total_tokens=0)
    details = getattr(usage, "prompt_tokens_details", None)
    input_tokens = int(getattr(usage, "prompt_tokens", 0) or 0)
    output_tokens = int(getattr(usage, "completion_tokens", 0) or 0)
    cached_tokens = int(getattr(details, "cached_tokens", 0) or 0) if details else 0
    cache_write_tokens = int(getattr(details, "cache_write_tokens", 0) or 0) if details else 0
    return TokenUsage(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=input_tokens + output_tokens,
        cached_tokens=cached_tokens,
        cache_write_tokens=cache_write_tokens,
    )


class OpenAILanguageModel:
    def __init__(self, api_key: str, model: str) -> None:
        self._client = OpenAI(api_key=api_key)
        self._model = model

    def complete(self, messages: list[ChatMessage]) -> Completion:
        try:
            response = self._client.chat.completions.create(
                model=self._model,
                messages=to_openai_messages(messages),
                max_tokens=MAX_TOKENS,
            )
        except OpenAIError as exc:
            raise LanguageModelError(type(exc).__name__) from None

        content = response.choices[0].message.content or ""
        return Completion(
            content=content,
            model=response.model,
            provider="openai",
            usage=_usage(response.usage),
        )

    def stream(self, messages: list[ChatMessage]) -> Iterator[StreamUpdate]:
        try:
            response = self._client.chat.completions.create(
                model=self._model,
                messages=to_openai_messages(messages),
                max_tokens=MAX_TOKENS,
                stream=True,
                stream_options={"include_usage": True},
            )
        except OpenAIError as exc:
            raise LanguageModelError(type(exc).__name__) from None

        model_name = self._model
        usage: TokenUsage | None = None
        try:
            for chunk in response:
                if getattr(chunk, "model", None):
                    model_name = chunk.model
                if getattr(chunk, "usage", None) is not None:
                    usage = _usage(chunk.usage)
                choices = getattr(chunk, "choices", None) or []
                if not choices:
                    continue
                delta = getattr(choices[0], "delta", None)
                text = getattr(delta, "content", None) or ""
                if text:
                    yield StreamUpdate(text=text)
        except OpenAIError as exc:
            raise LanguageModelError(type(exc).__name__) from None
        yield StreamUpdate(model=model_name, usage=usage)
