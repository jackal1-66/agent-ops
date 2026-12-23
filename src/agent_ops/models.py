"""Embedding model and re-ranker, behind small interfaces so that tests can replace them."""

import threading
from collections.abc import Sequence
from typing import Any, Protocol

import numpy as np
from numpy.typing import NDArray

type Vectors = NDArray[np.float32]

EMBEDDING_SIZE = 1024
# Passages have at most 1600 characters plus their context, far below this number of tokens.
MAX_TOKENS = 1024
BATCH = 32


class Embedder(Protocol):
    def embed(self, texts: Sequence[str]) -> Vectors:
        """One row of length 1 (Euclidean norm) per text."""
        ...


class Reranker(Protocol):
    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        """How well each passage answers the query, from 0 to 1."""
        ...


# Weights and tokenizer, without the copies for other frameworks that some repositories have.
MODEL_FILES = ["*.json", "*.model", "model.safetensors", "pytorch_model.bin"]


class ModelNotFoundError(RuntimeError):
    """The model files are not on this machine."""


def download_model(name: str, revision: str) -> str:
    from huggingface_hub import snapshot_download

    return snapshot_download(name, revision=revision, allow_patterns=MODEL_FILES)


def find_model(name: str, revision: str) -> str:
    """The folder of a downloaded model. Never uses the network: a service must not depend on it."""
    from huggingface_hub import snapshot_download
    from huggingface_hub.errors import LocalEntryNotFoundError

    try:
        return snapshot_download(
            name, revision=revision, allow_patterns=MODEL_FILES, local_files_only=True
        )
    except LocalEntryNotFoundError as error:
        raise ModelNotFoundError(f"{name} is missing: run 'agent-ops fetch-models'") from error


def pick_device(wanted: str) -> str:
    import torch

    if wanted != "auto":
        return wanted
    return "cuda:0" if torch.cuda.is_available() else "cpu"


class _Transformer:
    """A Hugging Face model on one device. The lock serialises the threads of the web server."""

    def __init__(self, model_class: Any, name: str, revision: str, device: str) -> None:  # noqa: ANN401
        import torch
        from transformers import AutoTokenizer

        self._torch = torch
        self._device = pick_device(device)
        # Half precision on the GPU only: on a CPU it is slow or not supported.
        dtype = torch.float16 if self._device.startswith("cuda") else torch.float32
        folder = find_model(name, revision)
        self._tokenizer = AutoTokenizer.from_pretrained(folder)
        self._model = model_class.from_pretrained(folder, dtype=dtype)
        self._model.to(self._device).eval()
        self._lock = threading.Lock()

    def _forward(self, *texts: list[str]) -> Any:  # noqa: ANN401
        batch = self._tokenizer(
            *texts, padding=True, truncation=True, max_length=MAX_TOKENS, return_tensors="pt"
        ).to(self._device)
        with self._lock, self._torch.inference_mode():
            return self._model(**batch)


class BgeEmbedder(_Transformer):
    """BAAI/bge-m3, dense vectors: the normalised state of the first token."""

    def __init__(self, name: str, revision: str, device: str) -> None:
        from transformers import AutoModel

        super().__init__(AutoModel, name, revision, device)

    def embed(self, texts: Sequence[str]) -> Vectors:
        if not texts:
            return np.empty((0, EMBEDDING_SIZE), dtype=np.float32)
        # Similar lengths together, so that little padding is needed.
        order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
        result = np.empty((len(texts), EMBEDDING_SIZE), dtype=np.float32)
        for start in range(0, len(order), BATCH):
            rows = order[start : start + BATCH]
            state = self._forward([texts[i] for i in rows]).last_hidden_state[:, 0].float()
            result[rows] = self._torch.nn.functional.normalize(state, dim=-1).cpu().numpy()
        return result


class BgeReranker(_Transformer):
    """BAAI/bge-reranker-v2-m3: reads query and passage together."""

    def __init__(self, name: str, revision: str, device: str) -> None:
        from transformers import AutoModelForSequenceClassification

        super().__init__(AutoModelForSequenceClassification, name, revision, device)

    def score(self, query: str, passages: Sequence[str]) -> list[float]:
        scores: list[float] = []
        for start in range(0, len(passages), BATCH):
            batch = list(passages[start : start + BATCH])
            logits = self._forward([query] * len(batch), batch).logits[:, 0].float()
            scores += self._torch.sigmoid(logits).cpu().tolist()
        return scores
