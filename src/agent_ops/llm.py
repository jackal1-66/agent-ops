"""The language model behind one interface.

Everything else in the program only knows LanguageModel. ChatModel speaks the chat completions
protocol, which llama.cpp, vLLM and most hosted services understand. Changing the provider means
changing the settings or, for a different protocol, writing one more class here.
"""

from typing import Any, Protocol

import httpx
from pydantic import BaseModel, ValidationError


class LanguageModelError(RuntimeError):
    """The language model cannot be reached or gave an unusable answer."""


class LanguageModel(Protocol):
    @property
    def name(self) -> str: ...

    def generate[T: BaseModel](self, system: str, user: str, output: type[T]) -> T:
        """Answer with an object of the given type."""
        ...


class ChatModel:
    def __init__(
        self,
        url: str,
        name: str,
        *,
        api_key: str | None = None,
        timeout_s: float = 180.0,
        max_tokens: int = 1500,
        extra: dict[str, Any] | None = None,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._client = httpx.Client(
            base_url=url, headers=headers, timeout=timeout_s, transport=transport
        )
        self._name = name
        self._max_tokens = max_tokens
        self._extra = extra or {}

    @property
    def name(self) -> str:
        return self._name

    def close(self) -> None:
        self._client.close()

    def generate[T: BaseModel](self, system: str, user: str, output: type[T]) -> T:
        body = {
            "model": self._name,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": 0,
            "seed": 0,
            "max_tokens": self._max_tokens,
            # The server only lets the model write tokens that fit this schema.
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": output.__name__,
                    "strict": True,
                    "schema": output.model_json_schema(),
                },
            },
            **self._extra,
        }
        try:
            response = self._client.post("/v1/chat/completions", json=body)
            response.raise_for_status()
            choice = response.json()["choices"][0]
            content = choice["message"]["content"]
        except httpx.HTTPError as error:
            raise LanguageModelError(f"request failed: {error}") from error
        except (ValueError, LookupError, TypeError) as error:
            raise LanguageModelError(f"unexpected response format: {error!r}") from error
        if choice.get("finish_reason") == "length":
            raise LanguageModelError(f"answer cut off after {self._max_tokens} tokens")
        try:
            return output.model_validate_json(content)
        except ValidationError as error:
            raise LanguageModelError(f"answer does not fit the schema: {error}") from error


# Qwen3 would think aloud first. That takes many times longer, and the citations are checked anyway.
QWEN_OPTIONS: dict[str, Any] = {"chat_template_kwargs": {"enable_thinking": False}}
