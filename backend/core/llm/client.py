"""Local open-weight LLM client with Ollama & llama.cpp adapters, retry/fallback,
timeout handling, and Pydantic structured-output validation + repair.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any, TypeVar

import httpx
from prometheus_client import Counter, Histogram
from pydantic import BaseModel, ValidationError

from backend.core.config import Settings, get_settings
from backend.core.llm.types import (
    LLMError,
    LLMResponse,
    LLMStructuredOutputError,
    LLMTelemetry,
    LLMTimeoutError,
    ProviderType,
    resolve_model_profile,
)
from backend.core.logging import get_logger

logger = get_logger("opspilot.llm")

SchemaT = TypeVar("SchemaT", bound=BaseModel)

LLM_CALLS_TOTAL = Counter(
    "opspilot_llm_calls_total",
    "Total local LLM calls",
    ["model", "provider", "status"],
)
LLM_INFERENCE_DURATION = Histogram(
    "opspilot_llm_inference_duration_seconds",
    "Local LLM inference duration in seconds",
    ["model", "provider"],
)

_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{.*?\}|\[.*?\])\s*```", re.DOTALL)


def extract_json_payload(raw_text: str) -> str:
    """Extract a JSON object/array from raw model text (handling markdown fences or prose)."""
    stripped = raw_text.strip()
    if stripped.startswith("{") or stripped.startswith("["):
        return stripped

    fenced = _JSON_FENCE_RE.search(stripped)
    if fenced:
        return fenced.group(1).strip()

    first_brace = stripped.find("{")
    last_brace = stripped.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        return stripped[first_brace : last_brace + 1]

    raise LLMStructuredOutputError("No JSON object found in model response.")


class LocalLLMClient:
    """Async client for local open-weight models via Ollama or llama.cpp HTTP servers."""

    def __init__(
        self,
        *,
        provider: ProviderType = "ollama",
        base_url: str | None = None,
        default_model: str | None = None,
        fallback_model: str | None = None,
        timeout_seconds: float | None = None,
        max_retries: int = 2,
        http_client: httpx.AsyncClient | None = None,
        settings: Settings | None = None,
    ) -> None:
        cfg = settings or get_settings()
        self.provider: ProviderType = provider
        self.base_url = (base_url or cfg.OLLAMA_BASE_URL).rstrip("/")
        self.default_model = default_model or cfg.DEFAULT_LLM_MODEL
        self.fallback_model = fallback_model or cfg.FALLBACK_LLM_MODEL
        self.timeout_seconds = float(timeout_seconds or cfg.LLM_TIMEOUT_SECONDS)
        self.max_retries = max(0, max_retries)
        self._external_client = http_client

    async def _post_json(self, path: str, payload: dict[str, Any]) -> dict[str, Any]:
        url = f"{self.base_url}{path}"
        if self._external_client is not None:
            resp = await self._external_client.post(url, json=payload, timeout=self.timeout_seconds)
            resp.raise_for_status()
            return dict(resp.json())

        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            resp = await client.post(url, json=payload)
            resp.raise_for_status()
            return dict(resp.json())

    async def _invoke_once(
        self,
        *,
        model: str,
        messages: list[dict[str, Any]],
        temperature: float,
        json_schema: dict[str, Any] | None,
        tools: list[dict[str, Any]] | None,
    ) -> tuple[str, list[dict[str, Any]], dict[str, Any], int | None, int | None, str]:
        profile = resolve_model_profile(model)

        if self.provider == "ollama":
            payload: dict[str, Any] = {
                "model": model,
                "messages": messages,
                "stream": False,
                "options": {
                    "temperature": temperature,
                    "num_ctx": min(profile.max_context_tokens, 8192),
                },
            }
            if json_schema is not None:
                payload["format"] = json_schema if profile.supports_json_schema else "json"
            if tools and profile.supports_native_tools:
                payload["tools"] = tools

            data = await self._post_json("/api/chat", payload)
            msg = data.get("message") or {}
            content = str(msg.get("content") or "")
            tool_calls = list(msg.get("tool_calls") or [])
            prompt_tokens = data.get("prompt_eval_count")
            completion_tokens = data.get("eval_count")
            model_version = str(data.get("model") or model)
            return content, tool_calls, data, prompt_tokens, completion_tokens, model_version

        # llama.cpp OpenAI-compatible server adapter
        payload = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "stream": False,
        }
        if json_schema is not None:
            payload["response_format"] = {"type": "json_object"}
        if tools and profile.supports_native_tools:
            payload["tools"] = tools

        data = await self._post_json("/v1/chat/completions", payload)
        choices = data.get("choices") or []
        msg = (choices[0].get("message") if choices else {}) or {}
        content = str(msg.get("content") or "")
        tool_calls = list(msg.get("tool_calls") or [])
        usage = data.get("usage") or {}
        prompt_tokens = usage.get("prompt_tokens")
        completion_tokens = usage.get("completion_tokens")
        model_version = str(data.get("model") or model)
        return content, tool_calls, data, prompt_tokens, completion_tokens, model_version

    async def chat(
        self,
        messages: list[dict[str, Any]],
        *,
        model: str | None = None,
        temperature: float = 0.1,
        json_schema: dict[str, Any] | None = None,
        tools: list[dict[str, Any]] | None = None,
    ) -> LLMResponse:
        """Execute chat completion with bounded retries, timeout handling, and model fallback."""
        primary_model = model or self.default_model
        candidates = [primary_model]
        if self.fallback_model and self.fallback_model != primary_model:
            candidates.append(self.fallback_model)

        last_exc: Exception | None = None
        total_retries = 0

        for idx, candidate in enumerate(candidates):
            fallback_used = idx > 0
            profile = resolve_model_profile(candidate)

            for attempt in range(self.max_retries + 1):
                start = time.perf_counter()
                try:
                    (
                        content,
                        tool_calls,
                        raw,
                        prompt_tokens,
                        completion_tokens,
                        model_version,
                    ) = await self._invoke_once(
                        model=candidate,
                        messages=messages,
                        temperature=temperature,
                        json_schema=json_schema,
                        tools=tools,
                    )
                    elapsed_s = time.perf_counter() - start
                    latency_ms = int(elapsed_s * 1000)

                    LLM_CALLS_TOTAL.labels(model=candidate, provider=self.provider, status="success").inc()
                    LLM_INFERENCE_DURATION.labels(model=candidate, provider=self.provider).observe(elapsed_s)

                    telemetry = LLMTelemetry(
                        model_name=candidate,
                        model_version=model_version,
                        provider=self.provider,
                        latency_ms=latency_ms,
                        prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens,
                        retry_count=total_retries,
                        fallback_used=fallback_used,
                        capability_mode=profile.capability_mode,
                    )
                    logger.info(
                        "llm_inference_completed",
                        model=candidate,
                        provider=self.provider,
                        latency_ms=latency_ms,
                        prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens,
                        fallback_used=fallback_used,
                    )
                    return LLMResponse(
                        content=content,
                        telemetry=telemetry,
                        tool_calls=tool_calls,
                        raw=raw,
                    )
                except (TimeoutError, httpx.TimeoutException) as exc:
                    last_exc = LLMTimeoutError(f"Model '{candidate}' timed out after {self.timeout_seconds}s")
                    LLM_CALLS_TOTAL.labels(model=candidate, provider=self.provider, status="timeout").inc()
                    logger.warning(
                        "llm_inference_timeout",
                        model=candidate,
                        attempt=attempt,
                        error=str(exc),
                    )
                except (httpx.HTTPError, ValueError, KeyError) as exc:
                    last_exc = LLMError(f"Model '{candidate}' request failed: {exc}")
                    LLM_CALLS_TOTAL.labels(model=candidate, provider=self.provider, status="error").inc()
                    logger.warning(
                        "llm_inference_error",
                        model=candidate,
                        attempt=attempt,
                        error=str(exc),
                    )

                if attempt < self.max_retries:
                    total_retries += 1
                    await asyncio.sleep(min(0.25 * (2**attempt), 2.0))

        if isinstance(last_exc, LLMTimeoutError):
            raise last_exc
        raise LLMError(f"All local LLM candidates failed: {last_exc}") from last_exc

    async def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        response_schema: type[SchemaT],
        model: str | None = None,
        temperature: float = 0.0,
    ) -> tuple[SchemaT, LLMTelemetry]:
        """Generate and validate strict Pydantic structured output with bounded 1-shot repair."""
        schema_dict = response_schema.model_json_schema()
        schema_instruction = (
            f"{system_prompt}\n\n"
            "You MUST respond with ONLY a valid JSON object matching this JSON Schema "
            "(no markdown commentary outside JSON):\n"
            f"{json.dumps(schema_dict, separators=(',', ':'))}"
        )
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": schema_instruction},
            {"role": "user", "content": user_prompt},
        ]

        response = await self.chat(
            messages=messages,
            model=model,
            temperature=temperature,
            json_schema=schema_dict,
        )

        try:
            extracted = extract_json_payload(response.content)
            parsed = response_schema.model_validate_json(extracted)
            return parsed, response.telemetry
        except (LLMStructuredOutputError, ValidationError, json.JSONDecodeError) as first_err:
            logger.warning(
                "llm_structured_output_repair_triggered",
                schema=response_schema.__name__,
                error=str(first_err),
            )
            repair_messages = [
                *messages,
                {"role": "assistant", "content": response.content},
                {
                    "role": "user",
                    "content": (
                        "Your previous output failed JSON schema validation:\n"
                        f"{first_err}\n"
                        "Return ONLY the corrected raw JSON object matching the exact schema."
                    ),
                },
            ]
            repaired = await self.chat(
                messages=repair_messages,
                model=response.telemetry.model_name,
                temperature=0.0,
                json_schema=schema_dict,
            )
            try:
                extracted_retry = extract_json_payload(repaired.content)
                parsed_retry = response_schema.model_validate_json(extracted_retry)
                repaired.telemetry.retry_count += response.telemetry.retry_count + 1
                return parsed_retry, repaired.telemetry
            except (LLMStructuredOutputError, ValidationError, json.JSONDecodeError) as final_err:
                raise LLMStructuredOutputError(
                    f"Model failed structured output validation after repair: {final_err}"
                ) from final_err

    async def check_health(self) -> dict[str, Any]:
        """Probe local Ollama/llama.cpp endpoint for liveness and available models."""
        try:
            path = "/api/tags" if self.provider == "ollama" else "/health"
            url = f"{self.base_url}{path}"
            if self._external_client is not None:
                resp = await self._external_client.get(url, timeout=3.0)
            else:
                async with httpx.AsyncClient(timeout=3.0) as client:
                    resp = await client.get(url)
            resp.raise_for_status()
            payload = resp.json() if resp.content else {}
            models = [m.get("name") for m in payload.get("models", [])] if isinstance(payload, dict) else []
            return {"reachable": True, "provider": self.provider, "models": models}
        except Exception as exc:
            return {"reachable": False, "provider": self.provider, "error": str(exc)}
