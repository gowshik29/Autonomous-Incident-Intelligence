"""Unit tests for LocalLLMClient adapters, structured JSON repair, parsers, chunking, and RRF."""

from __future__ import annotations

import io

import httpx
import pytest
from pydantic import BaseModel
from pypdf import PdfWriter

from backend.core.llm import (
    LLMStructuredOutputError,
    LLMTimeoutError,
    LocalLLMClient,
    extract_json_payload,
    resolve_model_profile,
)
from backend.ingestion.chunker import chunk_document, compute_content_hash
from backend.ingestion.parsers import parse_document, redact_sensitive_text
from backend.retrieval.hybrid import reciprocal_rank_fusion, tokenize_technical


class SampleRCA(BaseModel):
    root_cause: str
    confidence: float


def test_model_registry_and_unknown_fallback_profile() -> None:
    qwen = resolve_model_profile("qwen2.5:7b-instruct")
    assert qwen.license_spdx == "Apache-2.0"
    assert qwen.supports_native_tools is True

    unknown = resolve_model_profile("custom-model:latest")
    assert unknown.capability_mode == "prompted_json_with_pydantic_repair"
    assert unknown.supports_native_tools is False


async def test_llm_client_fallback_and_structured_json_repair() -> None:
    calls: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        import json as _json

        body = _json.loads(request.content.decode("utf-8"))
        calls.append(body)

        # Fail primary model once to trigger fallback
        if body["model"] == "qwen2.5:7b-instruct":
            return httpx.Response(503, json={"error": "primary model unloaded"})

        # First call on fallback model returns malformed JSON wrapped in markdown;
        # second call (repair pass) returns valid schema-compliant JSON.
        if len([c for c in calls if c["model"] == "qwen2.5:3b-instruct"]) == 1:
            return httpx.Response(
                200,
                json={
                    "model": "qwen2.5:3b-instruct",
                    "message": {"content": '```json\n{"root_cause": "pool exhausted"}\n```'},
                    "prompt_eval_count": 120,
                    "eval_count": 20,
                },
            )
        return httpx.Response(
            200,
            json={
                "model": "qwen2.5:3b-instruct",
                "message": {"content": '{"root_cause": "postgres pool exhausted", "confidence": 0.91}'},
                "prompt_eval_count": 180,
                "eval_count": 25,
            },
        )

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        llm = LocalLLMClient(
            provider="ollama",
            base_url="http://local-ollama.test",
            default_model="qwen2.5:7b-instruct",
            fallback_model="qwen2.5:3b-instruct",
            max_retries=0,
            http_client=http_client,
        )
        parsed, telemetry = await llm.generate_structured(
            system_prompt="Analyze incident.",
            user_prompt="503 on payment-service",
            response_schema=SampleRCA,
        )

    assert parsed.root_cause == "postgres pool exhausted"
    assert parsed.confidence == pytest.approx(0.91)
    assert telemetry.model_name == "qwen2.5:3b-instruct"
    assert telemetry.retry_count >= 1
    assert telemetry.prompt_tokens == 180


async def test_llm_client_timeout_raises_typed_error() -> None:
    def timeout_handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("simulated timeout")

    transport = httpx.MockTransport(timeout_handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        llm = LocalLLMClient(
            provider="llamacpp",
            base_url="http://local-llama.test",
            default_model="qwen2.5:3b-instruct",
            fallback_model="qwen2.5:3b-instruct",
            timeout_seconds=0.5,
            max_retries=0,
            http_client=http_client,
        )
        with pytest.raises(LLMTimeoutError):
            await llm.chat([{"role": "user", "content": "hello"}])


def test_extract_json_payload_handles_fences_and_errors() -> None:
    assert extract_json_payload('Sure! ```json\n{"a": 1}\n```') == '{"a": 1}'
    with pytest.raises(LLMStructuredOutputError):
        extract_json_payload("no json here at all")


def test_parsers_redaction_and_chunking_across_formats() -> None:
    raw_log = (
        '{"timestamp":"2026-11-26T10:00:00Z","level":"ERROR","service":"auth-service",'
        '"message":"token rejected Bearer abc123SECRET password=my_db_pass user=alice@corp.io"}\n'
    )
    redacted = redact_sensitive_text(raw_log)
    assert "abc123SECRET" not in redacted
    assert "my_db_pass" not in redacted
    assert "alice@corp.io" not in redacted

    parsed_log = parse_document(source_type="log", content=raw_log, title="auth_error.log")
    assert parsed_log.metadata["line_count"] == 1
    assert "ERROR" in parsed_log.metadata["levels"]

    parsed_csv = parse_document(
        source_type="csv",
        content="service,slo_p99_ms\npayment-service,250\nauth-service,80\n",
        title="slo.csv",
    )
    assert parsed_csv.metadata["row_count"] == 2

    parsed_json = parse_document(
        source_type="json",
        content='{"service":"payment-service","error":"SQLSTATE 53300"}',
        title="alert.json",
    )
    chunks, meta = chunk_document(parsed_json)
    assert len(chunks) == 1
    assert meta["service_scope"] == "payment-service"
    assert "SQLSTATE 53300" in meta["error_codes"]

    # Empty PDF raises clean ValueError
    buf = io.BytesIO()
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.write(buf)
    with pytest.raises(ValueError, match="no extractable text"):
        parse_document(source_type="pdf", content=buf.getvalue(), title="blank.pdf")


def test_rrf_fusion_and_technical_tokenization() -> None:
    tokens = tokenize_technical("ERR_PG_POOL_TIMEOUT on payment-service SQLSTATE 53300")
    assert "err_pg_pool_timeout" in tokens
    assert "payment-service" in tokens
    assert "payment" in tokens

    fused = reciprocal_rank_fusion([["c1", "c2", "c3"], ["c2", "c4", "c1"]], k=60)
    top_ids = [cid for cid, _ in fused[:2]]
    assert set(top_ids) == {"c1", "c2"}
    assert compute_content_hash("a \n b  ") == compute_content_hash("a\n b")
