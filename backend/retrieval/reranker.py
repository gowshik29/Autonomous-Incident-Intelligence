"""Local open-weight Cross-Encoder reranking providers."""

from __future__ import annotations

import re
from typing import Protocol

from backend.core.logging import get_logger

logger = get_logger("opspilot.reranker")

_TOKEN_RE = re.compile(r"[a-z0-9_.:/-]+")


class RerankerProvider(Protocol):
    """Protocol for cross-encoder rerankers scoring (query, passage) pairs."""

    model_name: str

    def score(self, query: str, passages: list[str]) -> list[float]: ...


class FastEmbedCrossEncoderReranker:
    """ONNX CPU/GPU cross-encoder reranker via FastEmbed (Apache 2.0).

    Defaults to Xenova/ms-marco-MiniLM-L-6-v2 (Apache 2.0, ~90 MB RAM, fast on CPU).
    Configurable to BAAI/bge-reranker-base (MIT) or BAAI/bge-reranker-v2-m3 (Apache 2.0).
    """

    def __init__(self, model_name: str = "Xenova/ms-marco-MiniLM-L-6-v2") -> None:
        from fastembed.rerank.cross_encoder import TextCrossEncoder

        # Map Hugging Face cross-encoder prefix to FastEmbed ONNX model ID cleanly
        normalized = (
            "Xenova/ms-marco-MiniLM-L-6-v2" if model_name == "cross-encoder/ms-marco-MiniLM-L-6-v2" else model_name
        )
        self.model_name = normalized
        self._model = TextCrossEncoder(model_name=normalized)
        logger.info("fastembed_reranker_loaded", model=normalized)

    def score(self, query: str, passages: list[str]) -> list[float]:
        if not passages:
            return []
        return [float(s) for s in self._model.rerank(query, passages)]


class LexicalOverlapReranker:
    """Lightweight deterministic reranker for unit tests without model downloads."""

    def __init__(self) -> None:
        self.model_name = "deterministic-lexical-test-reranker"

    def score(self, query: str, passages: list[str]) -> list[float]:
        q_tokens = set(_TOKEN_RE.findall(query.lower()))
        if not q_tokens:
            return [0.0 for _ in passages]
        scores: list[float] = []
        for passage in passages:
            p_tokens = set(_TOKEN_RE.findall(passage.lower()))
            overlap = len(q_tokens & p_tokens)
            scores.append(overlap / max(1, len(q_tokens)))
        return scores
