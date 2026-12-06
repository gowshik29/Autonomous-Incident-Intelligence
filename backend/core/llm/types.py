"""Typed models, audited open-weight model registry, and LLM telemetry structures."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

CapabilityMode = Literal[
    "native_tools_and_schema",
    "prompted_json_with_pydantic_repair",
    "deterministic_demo",
]

ProviderType = Literal["ollama", "llamacpp"]


@dataclass(frozen=True)
class ModelProfile:
    """Verified open-weight model metadata and compatibility capabilities."""

    model_id: str
    family: str
    license_spdx: str
    capability_mode: CapabilityMode
    supports_native_tools: bool
    supports_json_schema: bool
    max_context_tokens: int
    recommended_ram_gb: int
    quantization: str = "Q4_K_M"


# Only open-weight models with verified OSI-permissive licenses permitting commercial & local use
AUDITED_MODEL_REGISTRY: dict[str, ModelProfile] = {
    "qwen2.5:7b-instruct": ModelProfile(
        model_id="qwen2.5:7b-instruct",
        family="Qwen2.5",
        license_spdx="Apache-2.0",
        capability_mode="native_tools_and_schema",
        supports_native_tools=True,
        supports_json_schema=True,
        max_context_tokens=16384,
        recommended_ram_gb=16,
    ),
    "qwen3:8b": ModelProfile(
        model_id="qwen3:8b",
        family="Qwen3",
        license_spdx="Apache-2.0",
        capability_mode="native_tools_and_schema",
        supports_native_tools=True,
        supports_json_schema=True,
        max_context_tokens=16384,
        recommended_ram_gb=16,
    ),
    "qwen2.5:3b-instruct": ModelProfile(
        model_id="qwen2.5:3b-instruct",
        family="Qwen2.5",
        license_spdx="Apache-2.0",
        capability_mode="prompted_json_with_pydantic_repair",
        supports_native_tools=True,
        supports_json_schema=True,
        max_context_tokens=8192,
        recommended_ram_gb=8,
    ),
    "mistral:7b-instruct-v0.3": ModelProfile(
        model_id="mistral:7b-instruct-v0.3",
        family="Mistral",
        license_spdx="Apache-2.0",
        capability_mode="prompted_json_with_pydantic_repair",
        supports_native_tools=True,
        supports_json_schema=False,
        max_context_tokens=16384,
        recommended_ram_gb=16,
    ),
    "gemma4:12b": ModelProfile(
        model_id="gemma4:12b",
        family="Gemma4",
        license_spdx="Apache-2.0",
        capability_mode="native_tools_and_schema",
        supports_native_tools=True,
        supports_json_schema=True,
        max_context_tokens=16384,
        recommended_ram_gb=16,
    ),
}


def resolve_model_profile(model_id: str) -> ModelProfile:
    """Return audited profile for a known model or a safe conservative adapter profile."""
    if model_id in AUDITED_MODEL_REGISTRY:
        return AUDITED_MODEL_REGISTRY[model_id]
    return ModelProfile(
        model_id=model_id,
        family="custom-open-weight",
        license_spdx="UNVERIFIED-CHECK-MODEL-CARD",
        capability_mode="prompted_json_with_pydantic_repair",
        supports_native_tools=False,
        supports_json_schema=False,
        max_context_tokens=8192,
        recommended_ram_gb=16,
    )


@dataclass
class LLMTelemetry:
    """Recorded execution telemetry for every local LLM invocation."""

    model_name: str
    model_version: str
    provider: ProviderType
    latency_ms: int
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    retry_count: int = 0
    fallback_used: bool = False
    capability_mode: CapabilityMode = "prompted_json_with_pydantic_repair"


@dataclass
class LLMResponse:
    """Normalized response returned by LocalLLMClient."""

    content: str
    telemetry: LLMTelemetry
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)


class LLMError(RuntimeError):
    """Base error raised on local inference failure."""


class LLMTimeoutError(LLMError):
    """Raised when local LLM inference exceeds configured timeout."""


class LLMStructuredOutputError(LLMError):
    """Raised when model output cannot be validated against the target Pydantic schema."""
