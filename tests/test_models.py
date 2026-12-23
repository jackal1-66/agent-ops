"""The real models. They need PyTorch, 5 GB of files and some seconds."""

import os

import numpy as np
import pytest

from agent_ops.models import BgeEmbedder, BgeReranker, ModelNotFoundError

pytestmark = pytest.mark.models

VARIABLE = "AGENT_OPS_TEST_MODELS"
DEVICE = os.environ.get("AGENT_OPS_DEVICE", "auto")
QUESTION = "Darf ich einen intelligenten Zähler ablehnen?"
RELATED = "Le consommateur final ne peut pas refuser le compteur intelligent."
UNRELATED = "Die Kommission besteht aus fünf bis sieben Mitgliedern."


@pytest.fixture(autouse=True, scope="module")
def _enabled() -> None:
    if os.environ.get(VARIABLE) != "1":
        pytest.skip(f"{VARIABLE}=1 is not set: tests with the real models did not run")


def test_embeddings_match_across_languages() -> None:
    embedder = BgeEmbedder("BAAI/bge-m3", "5617a9f61b028005a4858fdac845db406aefb181", DEVICE)
    vectors = embedder.embed([QUESTION, RELATED, UNRELATED])
    assert np.linalg.norm(vectors, axis=1) == pytest.approx(np.ones(3), abs=1e-3)
    assert vectors[0] @ vectors[1] > vectors[0] @ vectors[2] + 0.1
    # The result must not depend on the other texts of the batch.
    alone = embedder.embed([QUESTION])[0]
    assert vectors[0] @ alone == pytest.approx(1, abs=1e-3)
    assert embedder.embed([]).shape == (0, 1024)


def test_reranker_prefers_the_related_passage() -> None:
    reranker = BgeReranker(
        "BAAI/bge-reranker-v2-m3", "953dc6f6f85a1b2dbfca4c34a2796e7dde08d41e", DEVICE
    )
    unrelated, related = reranker.score(QUESTION, [UNRELATED, RELATED])
    # The scores are no probabilities: only their order means something.
    assert related > 10 * unrelated


def test_missing_model() -> None:
    with pytest.raises(ModelNotFoundError, match="fetch-models"):
        BgeEmbedder("example/none", "0" * 40, "cpu")
