"""Embedding model and re-ranker in a server of their own (llama.cpp), reached over HTTP.

They implement the same interfaces as the classes in models.py. The service then needs neither
PyTorch nor the model files, and the models can have more or fewer copies than the service.
"""

import math
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from itertools import batched
from typing import Any

import httpx
import numpy as np

from agent_ops.models import EMBEDDING_SIZE, Vectors

# Small, so that the parts of a long list spread over all copies of the server.
BATCH = 4
PARALLEL = 12


class ModelServerError(RuntimeError):
    """The model server cannot be reached or gave an unusable answer."""


class _Server:
    def __init__(
        self,
        url: str,
        api_key: str | None = None,
        timeout_s: float = 180.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._client = httpx.Client(
            base_url=url,
            headers={"Authorization": f"Bearer {api_key}"} if api_key else {},
            # A lost server must be noticed quickly, but a busy one may take its time.
            timeout=httpx.Timeout(timeout_s, connect=3.0),
            transport=transport
            or httpx.HTTPTransport(
                retries=2,
                # A new connection for every request. Kubernetes chooses the pod when a connection
                # is opened: one that stays open would never see the pods that autoscaling adds.
                # (Here, because the client ignores its own limits if it is given a transport.)
                limits=httpx.Limits(max_keepalive_connections=0),
            ),
        )

    def close(self) -> None:
        self._client.close()

    def _post(self, path: str, body: dict[str, Any]) -> Any:  # noqa: ANN401
        try:
            response = self._client.post(path, json=body)
            response.raise_for_status()
            return response.json()
        except (httpx.HTTPError, ValueError) as error:
            raise ModelServerError(f"{path}: {error}") from error


class RemoteEmbedder(_Server):
    def embed(self, texts: Sequence[str]) -> Vectors:
        if not texts:
            return np.empty((0, EMBEDDING_SIZE), dtype=np.float32)
        with ThreadPoolExecutor(PARALLEL) as pool:
            # copy_context: a thread does not know by itself to which trace its work belongs.
            jobs = [
                pool.submit(copy_context().run, self._embed, part) for part in batched(texts, BATCH)
            ]
            parts = [job.result() for job in jobs]
        vectors = np.concatenate(parts)
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        if not np.all(np.isfinite(norms)) or not np.all(norms > 0):
            raise ModelServerError("a vector is zero or not finite")
        normalised: Vectors = (vectors / norms).astype(np.float32)
        return normalised

    def _embed(self, texts: Sequence[str]) -> Vectors:
        reply = self._post("/v1/embeddings", {"input": list(texts)})
        try:
            rows = sorted(reply["data"], key=lambda row: row["index"])
            vectors = np.array([row["embedding"] for row in rows], dtype=np.float32)
        except (LookupError, TypeError, ValueError) as error:
            raise ModelServerError(f"unexpected response format: {error!r}") from error
        if vectors.shape != (len(texts), EMBEDDING_SIZE):
            raise ModelServerError(f"expected {len(texts)} vectors, got shape {vectors.shape}")
        return vectors


class RemoteReranker(_Server):
    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        if not passages:
            return []
        reply = self._post("/v1/rerank", {"query": query, "documents": list(passages)})
        try:
            found = {row["index"]: float(row["relevance_score"]) for row in reply["results"]}
            # The server returns the raw output of the model, models.py its sigmoid.
            return [1 / (1 + math.exp(-found[i])) for i in range(len(passages))]
        except (LookupError, TypeError, ValueError, OverflowError) as error:
            raise ModelServerError(f"unexpected response format: {error!r}") from error
