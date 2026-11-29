from types import SimpleNamespace
from typing import Self

import pytest
from anthropic import AnthropicError
from openai import OpenAIError

from app.config import Settings
from app.services.llm import ChatMessage, LanguageModelError
from app.services.providers.anthropic import AnthropicLanguageModel
from app.services.providers.factory import build_language_model
from app.services.providers.messages import to_anthropic_messages, to_openai_messages
from app.services.providers.openai import OpenAILanguageModel

MESSAGES = [ChatMessage(role="user", content="reunión")]


def test_openai_messages_keep_system_and_user() -> None:
    messages = [
        ChatMessage(role="system", content="rol"),
        ChatMessage(role="user", content="reunión"),
    ]

    assert to_openai_messages(messages) == [
        {"role": "system", "content": "rol"},
        {"role": "user", "content": "reunión"},
    ]


def test_anthropic_messages_split_the_system_prompt() -> None:
    messages = [
        ChatMessage(role="system", content="rol"),
        ChatMessage(role="user", content="reunión"),
    ]

    system, dialogue = to_anthropic_messages(messages)

    assert system == "rol"
    assert dialogue == [{"role": "user", "content": "reunión"}]


def test_factory_requires_the_selected_provider_key() -> None:
    settings = Settings.model_construct(
        OPENAI_API_KEY=None,
        ANTHROPIC_API_KEY="present",
        LLM_PROVIDER="openai",
        LLM_MODEL="gpt-4o-mini",
        APP_ENV="development",
        LOG_LEVEL="DEBUG",
    )

    with pytest.raises(LanguageModelError):
        build_language_model(settings)


def test_openai_stream_yields_text_and_usage_from_the_final_chunk() -> None:
    usage = SimpleNamespace(
        prompt_tokens=11,
        completion_tokens=4,
        prompt_tokens_details=SimpleNamespace(cached_tokens=2, cache_write_tokens=1),
    )
    chunks = [
        SimpleNamespace(
            model="gpt-4o-mini-2024-07-18",
            choices=[SimpleNamespace(delta=SimpleNamespace(content="Hola"))],
            usage=None,
        ),
        SimpleNamespace(
            model="gpt-4o-mini-2024-07-18",
            choices=[SimpleNamespace(delta=SimpleNamespace(content=" mundo"))],
            usage=None,
        ),
        SimpleNamespace(model="gpt-4o-mini-2024-07-18", choices=[], usage=usage),
    ]
    completions = SimpleNamespace(kwargs=None, chunks=chunks)

    def create(**kwargs: object) -> list[SimpleNamespace]:
        completions.kwargs = kwargs
        return chunks

    model = OpenAILanguageModel(api_key="sk-test", model="gpt-4o-mini")
    model._client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )

    updates = list(model.stream(MESSAGES))

    assert completions.kwargs is not None
    assert completions.kwargs["stream"] is True
    assert completions.kwargs["stream_options"] == {"include_usage": True}
    assert "".join(update.text for update in updates) == "Hola mundo"
    assert updates[-1].model == "gpt-4o-mini-2024-07-18"
    assert updates[-1].usage is not None
    assert updates[-1].usage.input_tokens == 11
    assert updates[-1].usage.output_tokens == 4
    assert updates[-1].usage.cached_tokens == 2
    assert updates[-1].usage.cache_write_tokens == 1


def test_openai_stream_hides_sdk_errors() -> None:
    def create(**kwargs: object) -> None:
        raise OpenAIError("sk-secret")

    model = OpenAILanguageModel(api_key="sk-test", model="gpt-4o-mini")
    model._client = SimpleNamespace(
        chat=SimpleNamespace(completions=SimpleNamespace(create=create))
    )

    with pytest.raises(LanguageModelError, match="OpenAIError") as caught:
        list(model.stream(MESSAGES))

    assert "sk-secret" not in str(caught.value)


class _AnthropicStream:
    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> bool:
        return False

    @property
    def text_stream(self) -> list[str]:
        return ["Hola", " mundo"]

    def get_final_message(self) -> SimpleNamespace:
        return SimpleNamespace(
            model="claude-haiku-4-5",
            usage=SimpleNamespace(
                input_tokens=10,
                output_tokens=4,
                cache_read_input_tokens=3,
                cache_creation_input_tokens=1,
            ),
        )


def test_anthropic_stream_yields_text_and_final_usage() -> None:
    messages_api = SimpleNamespace(kwargs=None, stream=_AnthropicStream())

    def stream(**kwargs: object) -> _AnthropicStream:
        messages_api.kwargs = kwargs
        return messages_api.stream

    model = AnthropicLanguageModel(api_key="sk-ant-test", model="claude-haiku-4-5")
    model._client = SimpleNamespace(messages=SimpleNamespace(stream=stream))

    updates = list(model.stream(MESSAGES))

    assert messages_api.kwargs is not None
    assert messages_api.kwargs["system"] == ""
    assert messages_api.kwargs["messages"] == [{"role": "user", "content": "reunión"}]
    assert "".join(update.text for update in updates) == "Hola mundo"
    assert updates[-1].model == "claude-haiku-4-5"
    assert updates[-1].usage is not None
    assert updates[-1].usage.input_tokens == 14
    assert updates[-1].usage.output_tokens == 4
    assert updates[-1].usage.cached_tokens == 3
    assert updates[-1].usage.cache_write_tokens == 1


def test_anthropic_stream_hides_sdk_errors() -> None:
    def stream(**kwargs: object) -> None:
        raise AnthropicError("sk-ant-secret")

    model = AnthropicLanguageModel(api_key="sk-ant-test", model="claude-haiku-4-5")
    model._client = SimpleNamespace(messages=SimpleNamespace(stream=stream))

    with pytest.raises(LanguageModelError, match="AnthropicError") as caught:
        list(model.stream(MESSAGES))

    assert "sk-ant-secret" not in str(caught.value)
