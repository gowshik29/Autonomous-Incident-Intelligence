# OpsPilot AI — System Architecture (`ARCHITECTURE.md`)

## 1. Product Overview & Problem Statement
OpsPilot AI is an open-source, local-first **Autonomous Incident Intelligence and Explainable Remediation Platform**. On-call SREs face alert storms where a single shared infrastructure failure (such as PostgreSQL connection exhaustion or Valkey cache eviction) manifests simultaneously across API gateways, auth services, payment flows, and message queues. OpsPilot AI correlates telemetry, retrieves grounded operational runbooks via Hybrid RAG, computes dependency blast radius, enforces deterministic fail-closed human approvals, and verifies post-remediation recovery—at **\$0 recurring cost** and with **zero paid APIs**.

---

## 2. High-Level System Architecture

```mermaid
flowchart TD
    UI["React + TypeScript Enterprise Dashboard\n(15 Views, Interactive Graph & Approval Queue)"]
    API["FastAPI Control Plane (/api/v1)\nJWT + RBAC + Valkey Rate Limiter + OTel"]
    Graph["LangGraph State Machine\n(9 Agents: 6 Deterministic + 3 LLM-Verified)"]
    RAG["Hybrid RAG Engine\n(BM25 + Qdrant Dense + RRF + ONNX Cross-Encoder)"]
    AuthZ["Deterministic Authorization Engine\n(4-Tier Risk + Four-Eyes + HMAC + Atomic CAS)"]
    MCP["MCP Server (10 Typed Tools, Zero Shell)\nRead-Only vs State-Changing Split"]
    PG["PostgreSQL 16 / SQLite\n(18 Normalized Tables + Hash-Chained Audit)"]
    Qdrant["Qdrant (Apache 2.0)"]
    Valkey["Valkey 8.1 (BSD-3-Clause)"]
    Ollama["Local Ollama / llama.cpp\n(Qwen2.5-7B / Qwen3-8B, Apache 2.0)"]
    Sim["Isolated Enterprise Simulator (5 Services + RabbitMQ)"]
    Obs["Prometheus + Grafana OSS"]

    UI --> API
    API --> Graph
    API --> AuthZ
    Graph --> Ollama
    Graph --> RAG
    Graph --> MCP
    RAG --> Qdrant
    RAG --> PG
    MCP --> AuthZ
    MCP --> Sim
    AuthZ --> PG
    API --> PG
    API --> Valkey
    API --> Obs
    Sim --> Obs
```

---

## 3. Multi-Agent LangGraph Workflow

```mermaid
stateDiagram-v2
    [*] --> incident_intake
    incident_intake --> log_intelligence
    log_intelligence --> knowledge_retrieval
    knowledge_retrieval --> dependency_analysis
    dependency_analysis --> root_cause_analysis
    root_cause_analysis --> citation_audit
    citation_audit --> root_cause_analysis: Invalid Citation ID (Retry <= 1)
    citation_audit --> remediation_planning: Verified Citations
    remediation_planning --> security_governance
    security_governance --> final_reporting: Blocked / Manual / Pending HITL Approval
    final_reporting --> [*]
```

---

## 4. MCP Communication & Security Boundary

```mermaid
sequenceDiagram
    participant Agent as LangGraph Agent (is_agent=True)
    participant GW as MCPToolGateway
    participant AuthZ as AuthorizationEngine
    participant DB as PostgreSQL + Audit Chain
    participant Human as SRE Approver
    participant Sim as Isolated Simulator

    Agent->>GW: search_incident_logs / query_metrics / search_runbooks (LOW)
    GW->>DB: Log ToolInvocation + Redact Secrets
    GW-->>Agent: Grounded Evidence IDs
    Agent->>GW: request_human_approval (canonical args_sha256 + nonce)
    GW->>DB: Insert PENDING ApprovalRequest + AuditEvent
    Human->>AuthZ: POST /api/v1/approvals/{id}/approve (RBAC + Four-Eyes)
    AuthZ->>DB: Store HMAC-SHA256 Token + AuditEvent
    Human->>AuthZ: POST /api/v1/approvals/{id}/execute (Token + Args + Idempotency Key)
    AuthZ->>DB: Atomic CAS UPDATE approved -> consumed (Blocks Replay)
    AuthZ->>Sim: Apply Allowlisted Simulated Action + Verify Recovery
```

---

## 5. Failure-Handling & Degradation Architecture
- **Local LLM Timeout / Unreachable:** `LocalLLMClient` retries with exponential backoff, fails over to `FALLBACK_LLM_MODEL` (`qwen2.5:3b-instruct`), and ultimately falls back transparently to deterministic evidence synthesis (`reasoning_mode="deterministic_fallback"`)—never inventing facts.
- **Hallucinated Evidence Citations:** Deterministic `verify_rca_citations` strips any citation ID not present in MCP tool outputs, lowers unsupported hypothesis confidence (`<= 0.35`), and triggers at most 1 bounded LLM repair pass.
- **Valkey / Qdrant Unreachable in Lightweight Dev:** Rate limiter degrades to bounded in-memory sliding window; Qdrant falls back to embedded `:memory:` mode during unit testing.
- **Authorization Failure:** Strictly **fail-closed**—any signature mismatch, argument mutation, expiry, replay race, or unknown action returns `403`/`409` and appends an immutable `audit_events` record.
