# OpsPilot AI — Local Open-Weight LLM Infrastructure

## Design Goals
- **Local-first by default:** Zero paid APIs; runs offline after model download via **Ollama** (MIT) or **llama.cpp** HTTP server (MIT).
- **16 GB RAM compatibility:** Quantized `Q4_K_M` 7B/8B models (~4.7–5.5 GB RAM) as default, with automatic fallback to `qwen2.5:3b-instruct` (~2.1 GB RAM) for constrained CPU-only hosts.
- **No blind assumptions on native tool calling / JSON mode:** Explicit capability profiles + bounded Pydantic validation & 1-shot schema repair.

## Audited Model Registry (`backend/core/llm/types.py`)

| Model ID | Family | License | Capability Mode | Context Cap | Target Hardware |
| :--- | :--- | :--- | :--- | :---: | :---: |
| `qwen2.5:7b-instruct` | Qwen2.5 | Apache-2.0 | `native_tools_and_schema` | 16K (8K default) | 16 GB RAM / GPU |
| `qwen3:8b` | Qwen3 | Apache-2.0 | `native_tools_and_schema` | 16K (8K default) | 16 GB RAM / GPU |
| `qwen2.5:3b-instruct` | Qwen2.5 | Apache-2.0 | `prompted_json_with_pydantic_repair` | 8K | 8 GB RAM / CPU |
| `mistral:7b-instruct-v0.3` | Mistral | Apache-2.0 | `prompted_json_with_pydantic_repair` | 16K | 16 GB RAM / GPU |
| `gemma4:12b` | Gemma 4 | Apache-2.0 | `native_tools_and_schema` | 16K | 16 GB+ RAM / GPU |

## Reliability Controls (`LocalLLMClient`)
1. **Timeout Enforcement:** Hard `LLM_TIMEOUT_SECONDS` per HTTP request raising typed `LLMTimeoutError`.
2. **Bounded Exponential Retry + Model Fallback:** Retries transient failures up to `max_retries` (capped backoff <= 2s), then fails over to `FALLBACK_LLM_MODEL` while recording `fallback_used=True` in telemetry.
3. **Structured Output Adapter (`generate_structured`):**
   - Uses Ollama `format: json_schema` when the model profile supports it; falls back to `"json"` + explicit schema instructions.
   - Extracts JSON safely from markdown fences or surrounding prose (`extract_json_payload`).
   - Validates with Pydantic v2; on `ValidationError`, issues at most **one** targeted repair prompt containing the exact validation error before raising `LLMStructuredOutputError`.
4. **Full Observability:** Records `model_name`, `model_version`, `provider`, `latency_ms`, `prompt_tokens`, `completion_tokens`, `retry_count`, and Prometheus metrics (`opspilot_llm_calls_total`, `opspilot_llm_inference_duration_seconds`).
