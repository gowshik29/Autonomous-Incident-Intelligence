"""Local open-weight semantic embedding providers (ONNX FastEmbed and Ollama)."""

from __future__ import annotations

import hashlib
import math
import re
from typing import Protocol

import httpx

from backend.core.logging import get_logger

logger = get_logger("opspilot.embeddings")

_TOKEN_RE = re.compile(r"[a-z0-9_.:/-]+")


class EmbeddingProvider(Protocol):
    """Protocol implemented by all local embedding backends."""

    model_name: str
    dimension: int

    def embed_documents(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, query: str) -> list[float]: ...


class FastEmbedProvider:
    """CPU/GPU ONNX dense embedding provider powered by FastEmbed (Apache 2.0).

    Default model: BAAI/bge-small-en-v1.5 (384-dim, MIT license, ~130 MB RAM).
    """

    def __init__(self, model_name: str = "BAAI/bge-small-en-v1.5") -> None:
        from fastembed import TextEmbedding

        self.model_name = model_name
        self._model = TextEmbedding(model_name=model_name)
        sample = next(self._model.embed(["dimension_probe"]))
        self.dimension = int(len(sample))
        logger.info("fastembed_loaded", model=model_name, dimension=self.dimension)

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        return [vec.tolist() for vec in self._model.embed(texts)]

    def embed_query(self, query: str) -> list[float]:
        # BGE v1.5 recommends short query prefix for asymmetric retrieval
        prefixed = f"Represent this sentence for searching relevant passages: {query}"
        return next(self._model.embed([prefixed])).tolist()


class OllamaEmbeddingProvider:
    """Local Ollama embedding backend (e.g., nomic-embed-text:v1.5, Apache 2.0)."""

    def __init__(
        self,
        *,
        base_url: str = "http://localhost:11434",
        model_name: str = "nomic-embed-text:v1.5",
        dimension: int = 768,
        timeout_seconds: float = 30.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model_name = model_name
        self.dimension = dimension
        self.timeout_seconds = timeout_seconds

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        with httpx.Client(timeout=self.timeout_seconds) as client:
            resp = client.post(
                f"{self.base_url}/api/embed",
                json={"model": self.model_name, "input": texts},
            )
            resp.raise_for_status()
            data = resp.json()
            return [list(map(float, vec)) for vec in data["embeddings"]]

    def embed_query(self, query: str) -> list[float]:
        return self.embed_documents([query])[0]


class HashEmbeddingProvider:
    """Deterministic local feature-hashing embedder for fast offline unit tests.

    Never used for production retrieval quality claims; intended strictly for
    isolated unit/CI tests where downloading ONNX weights is disabled.
    """

    def __init__(self, dimension: int = 128) -> None:
        self.model_name = "deterministic-hash-test-embedder"
        self.dimension = dimension

    def _encode(self, text: str) -> list[float]:
        vec = [0.0] * self.dimension
        tokens = _TOKEN_RE.findall(text.lower())
        for tok in tokens:
            digest = hashlib.sha256(tok.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "little") % self.dimension
            sign = 1.0 if (digest[4] & 1) == 0 else -1.0
            vec[idx] += sign
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._encode(t) for t in texts]

    def embed_query(self, query: str) -> list[float]:
        return self._encode(query)
