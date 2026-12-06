# OpsPilot AI — Detailed System Design & Technology Trade-Offs (`SYSTEM_DESIGN.md`)

## 1. Technology Selection & Trade-Off Analysis

| Subsystem | Selected Technology | Alternatives Evaluated | Rationale & Explicit Trade-Offs |
| :--- | :--- | :--- | :--- |
| **Local LLM Runtime** | **Ollama** (MIT) + **llama.cpp** (MIT) | vLLM, TGI, paid cloud APIs | Ollama runs quantized GGUF models cleanly on 16 GB RAM workstations with automatic GPU offload and CPU fallback. *Trade-off:* Single-node throughput vs vLLM continuous batching (acceptable for local/single-tenant SRE assistant). |
| **Default Open-Weight LLM** | **Qwen2.5-7B-Instruct / Qwen3-8B** (Apache 2.0); fallback **Qwen2.5-3B-Instruct** | Gemma 3 (custom ToU), Llama 3 (Community License), Mistral Small 24B (>16 GB RAM) | Pure OSI Apache 2.0 license with strong structured JSON/tool reliability fitting 16 GB RAM at Q4_K_M (~5 GB). |
| **Embeddings & Reranker** | **FastEmbed ONNX** (`BAAI/bge-small-en-v1.5` MIT + `Xenova/ms-marco-MiniLM-L-6-v2` Apache 2.0) | PyTorch `sentence-transformers` (~3 GB install), Jina v3 (CC-BY-NC-4.0 rejected) | Lightweight ONNX CPU inference (~220 MB total RAM) with zero PyTorch dependency bloat. *Trade-off:* CPU reranking of 25 candidates takes ~2s on 2 vCPUs (tunable via candidate pool size). |
| **Vector Store** | **Qdrant** (Apache 2.0, self-hosted) | `pgvector`, ChromaDB, Pinecone | Rust HNSW engine with in-graph metadata payload filtering (`service_scope`, `is_active`, `doc_type`). *Trade-off:* Extra container (~150–512 MB RAM) vs co-located `pgvector`. |
| **Agent Orchestration** | **LangGraph OSS** (`langgraph`, MIT) | CrewAI, AutoGen, ad-hoc loops | Explicit typed `StateGraph`, durable checkpoints, conditional edges, and hard `recursion_limit=12`. *Strict exclusion:* Zero proprietary LangSmith or LangGraph Platform dependencies. |
| **Cache / Rate Limiting** | **Valkey 8.1** (BSD-3-Clause) | Redis 7.4+/8 (RSALv2/SSPLv1/AGPLv3) | 100% wire-compatible with `redis-py` under a permissive Linux Foundation BSD-3-Clause license. |
| **Message Broker** | **RabbitMQ OSS** (MPL-2.0) | Apache Kafka (multi-GB JVM heap), NATS | Fits 256 MB RAM budget while authentically modeling AMQP queues, consumer lag, and dead-letter queues (DLQ). |
| **Observability** | **OpenTelemetry** (Apache 2.0) + **Prometheus** (Apache 2.0) + **Grafana OSS** (AGPLv3) | Datadog/New Relic (paid), Jaeger-only | Industry-standard pull metrics + OTLP spans + auto-provisioned dashboards. *Note:* Grafana OSS AGPLv3 is documented transparently in `FREE_TIER_AUDIT.md`. |

---

## 2. Database Entity-Relationship Design

```mermaid
erDiagram
    users ||--o{ user_roles : has
    roles ||--o{ user_roles : grants
    services ||--o{ service_dependencies : links
    services ||--o{ logs : emits
    services ||--o{ metrics : records
    services ||--o{ traces : spans
    incidents ||--o{ agent_executions : runs
    agent_executions ||--o{ tool_invocations : invokes
    incidents ||--o{ remediation_plans : produces
    remediation_plans ||--o{ approval_requests : requires
    approval_requests ||--o| verification_runs : verifies
    documents ||--o{ document_chunks : splits
```

---

## 3. Epistemic Rigor & Anti-Hallucination Design
1. **Strict Output Partitioning:** Every RCA separates `confirmed_facts` (must carry verified evidence IDs), `probable_causes` (ranked hypotheses with calibrated confidence), and `missing_evidence`.
2. **Abstention by Default on Empty Telemetry:** If logs, metrics, and failing traces are all absent, the RCA Agent sets `abstained=True` and Remediation Planning emits `manual_investigation_only=True` with zero approval requests.
3. **Deterministic Citation Verification:** `verify_rca_citations` intersects every model-emitted ID against the exact set of IDs returned by MCP tools during the investigation, stripping fabricated IDs before persisting or displaying reports.
4. **Honest Recovery Verification:** `verify_service_recovery` reports `resolved`, `partial_recovery`, or `failed` strictly from before-vs-after metric deltas—never hardcoding success.
