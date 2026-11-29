from collections.abc import Iterator

from anthropic import Anthropic, AnthropicError

from app.services.llm import ChatMessage, Completion, LanguageModelError, StreamUpdate, TokenUsage
from app.services.providers.messages import to_anthropic_messages

MAX_TOKENS = 4000


def _usage(usage: object) -> TokenUsage:
    cached_tokens = int(getattr(usage, "cache_read_input_tokens", 0) or 0)
    cache_write_tokens = int(getattr(usage, "cache_creation_input_tokens", 0) or 0)
    input_tokens = int(getattr(usage, "input_tokens", 0) or 0) + cached_tokens + cache_write_tokens
    output_tokens = int(getattr(usage, "output_tokens", 0) or 0)
    return TokenUsage(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        total_tokens=input_tokens + output_tokens,
        cached_tokens=cached_tokens,
        cache_write_tokens=cache_write_tokens,
    )


class AnthropicLanguageModel:
    def __init__(self, api_key: str, model: str) -> None:
        self._client = Anthropic(api_key=api_key)
        self._model = model

    def complete(self, messages: list[ChatMessage]) -> Completion:
        system, dialogue = to_anthropic_messages(messages)
        try:
            response = self._client.messages.create(
                model=self._model,
                max_tokens=MAX_TOKENS,
                system=system,
                messages=dialogue,
            )
        except AnthropicError as exc:
            raise LanguageModelError(type(exc).__name__) from None

        return Completion(
            content=response.content[0].text,
            model=response.model,
            provider="anthropic",
            usage=_usage(response.usage),
        )

    def stream(self, messages: list[ChatMessage]) -> Iterator[StreamUpdate]:
        system, dialogue = to_anthropic_messages(messages)
        try:
            with self._client.messages.stream(
                model=self._model,
                max_tokens=MAX_TOKENS,
                system=system,
                messages=dialogue,
            ) as response:
                for text in response.text_stream:
                    if text:
                        yield StreamUpdate(text=text)
                final = response.get_final_message()
                yield StreamUpdate(model=final.model, usage=_usage(final.usage))
        except AnthropicError as exc:
            raise LanguageModelError(type(exc).__name__) from None
