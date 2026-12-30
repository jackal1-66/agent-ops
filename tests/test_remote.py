import math

import httpx
import numpy as np
import pytest

from agent_ops.answer import Draft, SupportCheck, build_prompt, check
from agent_ops.llm import ChatModel, LanguageModelError
from agent_ops.models import EMBEDDING_SIZE
from agent_ops.remote import ModelServerError, RemoteEmbedder, RemoteReranker
from agent_ops.search import Passage
from tests.fake_model_server import STATEMENT, Handler


def answer(body: object, status: int = 200) -> httpx.MockTransport:
    return httpx.MockTransport(lambda _: httpx.Response(status, json=body))


def test_embedder_keeps_the_order_over_many_requests(model_server: str) -> None:
    texts = [f"wort{i} zähler" for i in range(30)]
    embedder = RemoteEmbedder(model_server, "right")
    vectors = embedder.embed(texts)
    assert vectors.shape == (30, EMBEDDING_SIZE)
    assert np.linalg.norm(vectors, axis=1) == pytest.approx(np.ones(30))
    for i in (0, 13, 29):
        assert vectors[i] == pytest.approx(embedder.embed([texts[i]])[0])
    assert embedder.embed([]).shape == (0, EMBEDDING_SIZE)
    embedder.close()


def test_every_request_opens_a_new_connection(
    model_server: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Otherwise Kubernetes could not spread the requests over the copies of a server."""
    clients = []
    original = Handler.do_POST

    def do_post(self: Handler) -> None:
        clients.append(self.client_address)
        original(self)

    monkeypatch.setattr(Handler, "do_POST", do_post)
    embedder = RemoteEmbedder(model_server, "right")
    for _ in range(3):
        embedder.embed(["text"])
    assert len(set(clients)) == len(clients) == 3


def test_reranker_returns_scores_in_the_order_of_the_passages() -> None:
    results = [{"index": 1, "relevance_score": 0.0}, {"index": 0, "relevance_score": -3.0}]
    reranker = RemoteReranker("http://model", transport=answer({"results": results}))
    assert reranker.score("q", ["a", "b"]) == pytest.approx([1 / (1 + math.exp(3)), 0.5])
    assert reranker.score("q", []) == []


def test_reranker_prefers_common_words(model_server: str) -> None:
    far, near = RemoteReranker(model_server, "right").score(
        "smart meter", ["Tarif", "a smart meter"]
    )
    assert near > far


def test_wrong_key(model_server: str) -> None:
    with pytest.raises(ModelServerError, match="401"):
        RemoteEmbedder(model_server, "wrong").embed(["text"])
    with pytest.raises(LanguageModelError, match="401"):
        ChatModel(model_server, "fake", api_key="wrong").generate("s", "u", SupportCheck)


@pytest.mark.parametrize(
    "transport",
    [
        answer({}, status=500),
        answer({}),
        answer({"data": []}),
        answer({"data": [{"index": 0, "embedding": [1.0]}]}),
        answer({"data": [{"index": 0, "embedding": [0.0] * EMBEDDING_SIZE}]}),
        httpx.MockTransport(lambda _: httpx.Response(200, text="not json")),
    ],
)
def test_embedder_rejects_bad_replies(transport: httpx.MockTransport) -> None:
    with pytest.raises(ModelServerError):
        RemoteEmbedder("http://model", transport=transport).embed(["text"])


def test_reranker_rejects_missing_scores() -> None:
    results = [{"index": 0, "relevance_score": 1.0}]
    with pytest.raises(ModelServerError, match="unexpected"):
        RemoteReranker("http://model", transport=answer({"results": results})).score(
            "q", ["a", "b"]
        )


def test_server_that_is_not_there() -> None:
    with pytest.raises(ModelServerError, match="/v1/embeddings"):
        RemoteEmbedder("http://127.0.0.1:1").embed(["text"])


def test_fake_answer_passes_the_check_of_the_citations(model_server: str) -> None:
    passages = [
        Passage(1, 1, "w", "de", "a", "Titel", "u", "Die Frist beträgt neunzig Tage.\n\nMehr."),
        Passage(2, 2, "w", "de", "b", "Titel 2", "u", "Etwas anderes."),
    ]
    model = ChatModel(model_server, "fake", api_key="right")
    for shown in (passages, passages[:1]):
        draft = model.generate("system", build_prompt("Welche Frist?", shown), Draft)
        kept, removed = check(draft, shown)
        assert [s.text for s in kept] == [STATEMENT]
        assert removed == []
    assert model.generate("s", "u", SupportCheck).verdict == "full"
    model.close()
