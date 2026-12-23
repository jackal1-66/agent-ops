import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

from agent_ops.llm import ChatModel, LanguageModelError


class Reply(BaseModel):
    value: int


def model(respond: Callable[[httpx.Request], httpx.Response], **options: Any) -> ChatModel:
    return ChatModel("http://llm", "m", transport=httpx.MockTransport(respond), **options)


def chat(content: str, finish_reason: str = "stop") -> dict[str, Any]:
    return {"choices": [{"message": {"content": content}, "finish_reason": finish_reason}]}


def test_the_request_contains_prompt_schema_key_and_options() -> None:
    seen: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=chat('{"value": 3}'))

    client = model(respond, api_key="secret", extra={"top_k": 1})
    assert client.generate("be brief", "count", Reply) == Reply(value=3)
    client.close()

    body = json.loads(seen[0].content)
    assert seen[0].headers["authorization"] == "Bearer secret"
    assert [m["content"] for m in body["messages"]] == ["be brief", "count"]
    assert body["response_format"]["json_schema"]["schema"] == Reply.model_json_schema()
    assert (body["temperature"], body["top_k"]) == (0, 1)


@pytest.mark.parametrize(
    ("response", "message"),
    [
        (httpx.Response(500), "request failed"),
        (httpx.Response(200, text="not json"), "unexpected response format"),
        (httpx.Response(200, json={"choices": []}), "unexpected response format"),
        (httpx.Response(200, json=chat('{"value": "x"}')), "does not fit the schema"),
        (httpx.Response(200, json=chat('{"val', "length")), "cut off"),
    ],
)
def test_bad_responses(response: httpx.Response, message: str) -> None:
    with pytest.raises(LanguageModelError, match=message):
        model(lambda _: response).generate("s", "u", Reply)


def test_server_that_cannot_be_reached() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    with pytest.raises(LanguageModelError, match="connection refused"):
        model(refuse).generate("s", "u", Reply)
