"""Local open-weight LLM infrastructure package."""

from backend.core.llm.client import LocalLLMClient, extract_json_payload
from backend.core.llm.types import (
    AUDITED_MODEL_REGISTRY,
    LLMError,
    LLMResponse,
    LLMStructuredOutputError,
    LLMTelemetry,
    LLMTimeoutError,
    ModelProfile,
    resolve_model_profile,
)

__all__ = [
    "AUDITED_MODEL_REGISTRY",
    "LLMError",
    "LLMResponse",
    "LLMStructuredOutputError",
    "LLMTelemetry",
    "LLMTimeoutError",
    "LocalLLMClient",
    "ModelProfile",
    "extract_json_payload",
    "resolve_model_profile",
]
