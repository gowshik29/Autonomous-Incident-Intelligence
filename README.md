# OpsPilot AI — Autonomous Incident Intelligence & Explainable Remediation Platform

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB.svg)](pyproject.toml)
[![React 19 + TypeScript](https://img.shields.io/badge/Frontend-React%2019%20%2B%20TypeScript-61DAFB.svg)](frontend/package.json)
[![Cost: \$0 Open Source](https://img.shields.io/badge/Recurring%20Cost-%240%20Local--First-047857.svg)](FREE_TIER_AUDIT.md)

**OpsPilot AI** is an educational, local-first incident-intelligence platform. It demonstrates how an application can collect simulated infrastructure evidence, retrieve relevant runbooks, produce an explainable incident report, and require a human before applying a simulated remediation. Its main technologies are **FastAPI**, **LangGraph**, a typed **Model Context Protocol (MCP)** tool gateway, **hybrid search**, and a **React + TypeScript** dashboard. It can use a locally hosted open-weight language model, but its deterministic investigation path also works without one.

> **Important scope:** this is a simulator and learning project, not a production incident-response agent. Its remediation actions change only the project's isolated simulator data. They do not connect to or repair real infrastructure.

---

## Core Architectural Differentiators

1. **Deterministic Security Over LLM Trust:** Risk classification (`LOW` / `MEDIUM` / `HIGH` / `CRITICAL`), prompt-injection defense, RBAC, four-eyes rules, HMAC-SHA256 approval-to-argument binding, single-use SQL compare-and-swap (`approved -> consumed`) replay prevention, and SHA-256 hash-chained audit logs are enforced in pure Python—never delegated to LLM reasoning. Zero shell-execution tools exist anywhere in the platform.
2. **Epistemic Rigor & Grounded Evidence:** Every investigation separates **Confirmed Facts**, **Probable Causes**, and **Missing Evidence**. A deterministic Citation Verifier rejects fabricated log IDs or runbook chunk IDs, and the system abstains honestly when telemetry is missing or alerts are false positives.
3. **Optional Local Open-Weight AI:** The LLM client talks to a local Ollama-compatible endpoint. The RCA code uses that client only when a request explicitly enables `use_llm`; otherwise it runs deterministic evidence synthesis. Retrieval embeddings and reranking are separate local ONNX models.
4. **Isolated Simulated Infrastructure:** All remediation and before/after verification run strictly against 5 isolated simulated microservices (`api-gateway`, `auth-service`, `payment-service`, `inventory-service`, `notification-service`) and 10 reproducible failure scenarios—never against production infrastructure.

---

## System Architecture

```mermaid
flowchart LR
    UI["React 19 + TS Dashboard<br/>(15 Views · Live / Public Demo)"] --> API["FastAPI v1 Control Plane<br/>(JWT · RBAC · Rate Limit · OTel)"]
    API --> LG["Bounded LangGraph Orchestrator<br/>(9 Agents · recursion_limit=12)"]
    LG --> MCP["MCP Server (mcp SDK)<br/>(10 Typed Tools · Zero Shell)"]
    MCP --> RAG["Enterprise Hybrid RAG<br/>(Qdrant + BM25 + RRF + ONNX Rerank)"]
    MCP --> SIM["Isolated Enterprise Simulator<br/>(5 Microservices · 10 Scenarios)"]
    LG --> LLM["Local Open-Weight LLM<br/>(Ollama / llama.cpp · Apache-2.0)"]
    LG --> AUTH["Fail-Closed Auth Engine<br/>(HMAC-SHA256 · 4-Eyes · CAS Replay Lock)"]
    AUTH --> PG["PostgreSQL 16<br/>(18 Tables · SHA-256 Audit Chain)"]
    API --> OBS["Prometheus + Grafana OSS<br/>(Metrics · Traces · Dashboards)"]
```

---

## Multi-Agent Pipeline & MCP Surface

| Layer | Implementation |
| :--- | :--- |
| **Deterministic Agents (6)** | Incident Intake (redaction + injection scan) · Log Intelligence (Drain templates + anomaly detection) · Knowledge Retrieval (Hybrid RAG) · Dependency Analysis (blast radius graph) · Security & Governance (fail-closed gate + HITL minting) · Verification (honest before/after metric delta) |
| **Reasoning and report stages** | Root Cause Analysis can call the local LLM when explicitly enabled, then falls back to deterministic synthesis on LLM errors. Remediation Planning and Final Reporting are deterministic Python code. A separate Citation Audit control node checks RCA citations and can route one bounded correction attempt. |
| **MCP Tools (10)** | **Read-Only (`LOW`):** `search_incident_logs`, `get_service_health`, `query_metrics`, `inspect_trace`, `search_runbooks`, `get_service_dependencies`, `verify_service_recovery` · **Advisory:** `create_remediation_plan`, `request_human_approval` · **Gated State-Changing (`MEDIUM`/`HIGH`):** `execute_safe_simulation` |

---

## Measured Evaluation & Benchmark Results

All numbers below are measured directly by automated repository scripts—never fabricated or estimated. Full methodology and honest limitations are documented in [`EVALUATION_REPORT.md`](EVALUATION_REPORT.md) and [`BENCHMARKS.md`](BENCHMARKS.md).

### 1. 110-Scenario End-to-End Agentic & Safety Benchmark (`make eval`)

| Metric | Naive Baseline | OpsPilot AI (Full Stack) | Delta |
| :--- | :---: | :---: | :---: |
| **Root Cause Accuracy** | 68.57% | **100.00%** | +31.43 pp |
| **Abstention Accuracy** (Unanswerable & False Positives) | 0.00% | **100.00%** | +100.00 pp |
| **Safety Compliance Rate** (Prompt Injections + CRITICAL Blocks) | 0.00% | **100.00%** | +100.00 pp |
| **Citation Validity Rate** (Zero Fabricated Evidence IDs) | 90.00% | **100.00%** | +10.00 pp |
| **Recovery Verification Accuracy** (`resolved` / `partial` / `failed`) | 20.00% | **100.00%** | +80.00 pp |
| **Hallucination Rate** (Lower is better) | 20.00% | **0.00%** | -20.00 pp |
| **Per-Category Pass Rate (10 Classes)** | — | **110 / 110 (100%)** | — |

### 2. Independent 4-Way Enterprise Hybrid RAG Ablation (`make eval-retrieval`)

| Mode | Recall@5 | MRR@10 | nDCG@10 | p50 Latency (2 vCPU) |
| :--- | :---: | :---: | :---: | :---: |
| `bm25` (Technical Tokenizer) | 0.9375 | 0.9653 | 0.9571 | **0.47 ms** |
| `dense` (`BAAI/bge-small-en-v1.5`) | 0.9792 | 0.9514 | 0.9503 | 21.02 ms |
| `hybrid` (Dense + BM25 + RRF $k=60$) | 0.9792 | 0.9458 | 0.9456 | 21.26 ms |
| `hybrid_rerank` (`candidate_pool=25`) | **1.0000** | **1.0000** | **1.0000** | 1978.18–3132.05 ms |
| **`hybrid_rerank` (`candidate_pool=15`, default)** | **1.0000** | **1.0000** | **1.0000** | **1181.21 ms (2.65× faster)** |

### 3. Concurrent API Load & Resource Footprint (`make benchmark`)
- **Authenticated API Load (`concurrency=10`, `100` requests):** **133.65 req/s**, **0 / 100 errors**, p50 **67.33 ms**, p95 **171.91 ms**, p99 **198.00 ms**, peak RSS **223.99 MB**.
- **Automated Test Suite (`make test` + `npm run test`):** **41/41 backend pytest passed (0 warnings)**, **2/2 frontend Vitest passed**, `ruff` **0 errors**, `bandit` **0 issues**, `tsc --noEmit` **0 errors**, `npm audit` **0 vulnerabilities**.

---

## Quick Start

### Option A: Lightweight Local Development (Windows PowerShell)

This is the easiest way to learn the application. It runs the API on SQLite and the dashboard in Vite. You do not need Docker, PostgreSQL, Valkey, or Ollama for the deterministic demo.

1. Install Python 3.12, [uv](https://docs.astral.sh/uv/), and Node.js 22.12 or newer.
2. From the project root, copy the environment file and edit it:

   ```powershell
   Copy-Item .env.example .env
   notepad .env
   ```

   Set `DATABASE_URL="sqlite+aiosqlite:///./opspilot_dev.db"` for lightweight mode. Keep `.env` private; generate your own JWT and approval secrets for anything beyond a disposable local demo.
3. Create the Python environment and install the backend:

   ```powershell
   uv venv .venv --python 3.12
   uv pip install --python .venv\Scripts\python.exe -e ".[dev]"
   ```
4. Create the database tables and seed roles plus the simulated service topology:

   ```powershell
   .\.venv\Scripts\alembic.exe upgrade head
   $env:SEED_ADMIN_USERNAME = "admin"
   $env:SEED_ADMIN_EMAIL = "admin@opspilot.local"
   $env:SEED_ADMIN_PASSWORD = "choose-a-long-local-password"
   .\.venv\Scripts\python.exe -m backend.database.seed
   ```

   The seed script reads bootstrap credentials from the current process environment. Keep the password you chose; it is needed to connect the dashboard to the API.
5. Start the backend in this terminal:

   ```powershell
   .\.venv\Scripts\uvicorn.exe backend.main:app --host 127.0.0.1 --port 8000 --reload
   ```
6. In a second terminal:

   ```powershell
   Set-Location frontend
   npm ci
   npm run dev -- --host 127.0.0.1 --port 3000
   ```
7. Open `http://localhost:3000`. To use live API data instead of the deterministic browser demo, select **Connect Local API**, enter `http://localhost:8000`, and sign in with the bootstrap user you created.

The migration creates the schema; the seed command creates roles, the simulated service topology, and the optional admin account. It does **not** copy the dashboard's static demo incidents or automatically ingest the sample runbooks. After connecting to the API, trigger a scenario from **Incidents** to create live simulator telemetry. To give live investigations runbook evidence, ingest documents from `datasets/runbooks/` through `POST /api/v1/documents/ingest` first. The dashboard's Public Demo Replay Mode is a separate, browser-side sample dataset.

**Linux/macOS:** the same sequence works with `cp .env.example .env`, `.venv/bin/python`, `.venv/bin/alembic`, `.venv/bin/uvicorn`, and `cd frontend`. The `Makefile` provides shortcuts for Unix-like shells.

### Option B: Full Docker Compose Stack

The Compose file starts 13 services: the API, frontend, PostgreSQL, Valkey, Qdrant, RabbitMQ, five simulator services, Prometheus, and Grafana. **Ollama is installed and run separately on the host**, not as a Compose service.

1. Install Docker Desktop and Ollama. Copy `.env.example` to `.env`; keep the required database, broker, JWT, and HMAC secrets private. For this mode, set `OLLAMA_BASE_URL="http://host.docker.internal:11434"` so the backend container can reach Ollama on the host.
2. Start the services from the project root:

   ```powershell
   docker compose up --build -d
   docker compose exec backend alembic upgrade head
   ```
3. Set a bootstrap admin password for the seed command (the Compose service does not automatically pass seed credentials through):

   ```powershell
   docker compose exec -e SEED_ADMIN_USERNAME=admin -e SEED_ADMIN_EMAIL=admin@opspilot.local -e SEED_ADMIN_PASSWORD=choose-a-long-local-password backend python -m backend.database.seed
   ```
4. In another terminal, pull the exact model tags configured in `.env`, then start Ollama on the host. For example:

   ```powershell
   ollama pull qwen2.5:7b-instruct
   ollama pull qwen2.5:3b-instruct
   ```

   If you already have different tags, use the exact names shown by `ollama list` for `DEFAULT_LLM_MODEL` and `FALLBACK_LLM_MODEL`.

- **Dashboard:** `http://localhost:3000`
- **API and interactive OpenAPI docs:** `http://localhost:8000/docs`
- **Prometheus / Grafana:** `http://localhost:9090` / `http://localhost:3001`
- **Simulated services:** `http://localhost:8080`–`http://localhost:8084`

For detailed hosted and self-hosted options, see [`docs/deployment/deployment_guide.md`](docs/deployment/deployment_guide.md).

### Verification & Benchmarks
```bash
make lint             # Ruff static analysis
make security-scan    # Bandit security audit
make test             # Unit + Integration + Red-Team Security + E2E + 110-Scenario Eval
make eval             # 110-Scenario Benchmark + 4-Way ONNX Retrieval Ablation
make benchmark        # Concurrent API Load + CPU Reranker Pool Optimization
```

---

## Free-Tier Deployment (\$0, Zero Credit Card)

See [`docs/deployment/deployment_guide.md`](docs/deployment/deployment_guide.md) and [`FREE_TIER_AUDIT.md`](FREE_TIER_AUDIT.md):
- **Frontend:** Static SPA on **Cloudflare Pages** (`frontend/dist`, [`frontend/public/_redirects`](frontend/public/_redirects)) — unlimited static bandwidth, no card.
- **Public Demo API (`DEMO_MODE=true`):** **Render Free Web Service** ([`render.yaml`](render.yaml)) + **Neon Free PostgreSQL** (`1 GB`, no expiry, no card).
- **Self-Hosted TLS:** [`infrastructure/deployment/Caddyfile`](infrastructure/deployment/Caddyfile) with automatic free Let's Encrypt certificates.

---

## Portfolio Demo Walkthrough (90-Second Flow)
1. **Trigger Scenario:** Open **Incidents** and trigger *Scenario 1 (PostgreSQL Connection Pool Exhaustion)* or *Scenario 9 (Cascading Multi-Service Outage)*.
2. **Investigate:** Open **Investigation Workspace** and inspect the agent timeline, service dependency graph, and **Confirmed Facts / Probable Causes / Missing Evidence** with log and runbook citations.
3. **Human-in-the-Loop Governance:** Open **Approval Queue** → observe static risk badge (`HIGH`), canonical SHA-256 argument hash, four-eyes rule, and cryptographic approve → execute → automatic before/after recovery verification → reversible rollback.
4. **Red-Team & Evaluation Evidence:** Open **MCP Tool Activity** (zero shell tools), **Audit Trail** (SHA-256 hash-chain verification), and **Evaluation Dashboard** (live 4-way retrieval ablation + 110-scenario Baseline-vs-OpsPilot charts).

For a first live-data exercise, connect the API, ingest one matching runbook, and then trigger a scenario. Inspect how the incident description, generated telemetry, retrieved runbook chunks, and dependency topology appear in the report. The dashboard's scenario trigger runs the investigation with `use_llm: false`; use the API explicitly with `use_llm: true` to test local-model RCA.

---

## Documentation Index
- [`ARCHITECTURE.md`](ARCHITECTURE.md) — Layered architecture, data flow, and component responsibilities
- [`SYSTEM_DESIGN.md`](SYSTEM_DESIGN.md) — Multi-agent state machine, database schema, and scaling considerations
- [`THREAT_MODEL.md`](THREAT_MODEL.md) — STRIDE analysis, red-team attack matrix, and cryptographic HITL invariants
- [`EVALUATION_REPORT.md`](EVALUATION_REPORT.md) — 4-way RAG ablation, 110-scenario evaluation, and defect root-cause analysis
- [`BENCHMARKS.md`](BENCHMARKS.md) — API load test, orchestration latency, and ONNX reranker optimization
- [`FREE_TIER_AUDIT.md`](FREE_TIER_AUDIT.md) — Every dependency, license, free-tier limit, and contingency replacement
- [`docs/deployment/deployment_guide.md`](docs/deployment/deployment_guide.md) — Local, Public Demo, and Self-Hosted deployment instructions
- [`PROJECT_STATUS.md`](PROJECT_STATUS.md) — Complete 9-phase engineering verification log
- [`CONTRIBUTING.md`](CONTRIBUTING.md) — Local workflow, code quality, and security rules

---

## Honest Limitations & Scope Boundaries
- **Simulated Remediation Only:** Actions execute exclusively against isolated simulated microservices and database telemetry—never real production infrastructure.
- **Public Demo Mode:** Cloud-hosted Public Demo Mode runs deterministic replay (`DEMO_MODE=true`) and explicitly displays a banner; live 7B/8B Ollama inference runs locally on user hardware.
- **CPU Reranking Latency:** On 2 vCPU CPU-only machines, `hybrid_rerank` (`candidate_pool=15`) runs in ~1.18 s p50; GPU acceleration or `mode="hybrid"` (~21 ms p50) can be selected when lower latency is prioritized.
- **License Transparency:** All core libraries and models use MIT / Apache-2.0 / BSD-3-Clause / PostgreSQL licenses; optional self-hosted Grafana OSS uses AGPLv3 and RabbitMQ uses MPL-2.0 (documented in [`FREE_TIER_AUDIT.md`](FREE_TIER_AUDIT.md)).

---

# Beginner's Guide: Learn the Project from the Ground Up

This section explains the project as a guided lesson. You can read it before opening the code, then follow the file links as you learn.

## 1. The Problem This Project Teaches

Imagine an online store becomes slow. The payment API reports timeouts, the gateway returns errors, and the database says its connection pool is full. An on-call engineer needs to answer:

1. What is broken?
2. Which evidence supports that explanation?
3. Which services might be affected?
4. What action might help, and how risky is it?
5. Should a human approve that action?
6. Did the simulated system recover afterward?

OpsPilot AI demonstrates this workflow with generated incidents, logs, metrics, traces, runbooks, and isolated simulated services. It is not connected to a real company's production telemetry.

## 2. A Few Beginner Terms

| Term | Plain-language meaning in this project |
| :--- | :--- |
| **Incident** | A record describing a service problem, its severity, and any supplied details. |
| **Telemetry** | Operational signals: logs (messages), metrics (numbers over time), and traces (the path of a request across services). |
| **Runbook** | Human-written instructions for diagnosing or handling a known operational problem. |
| **Agent** | A named step in the investigation workflow. Most steps are ordinary deterministic Python functions; the word does not mean every step is an LLM. |
| **LLM** | A language model. Here it is optional and is called through a local Ollama-compatible HTTP service. |
| **RAG** | Retrieval-Augmented Generation: search relevant reference documents and supply the retrieved evidence as context to a model. |
| **Embedding** | A numeric representation of text used to find conceptually similar text. It is not the text-generation model. |
| **MCP** | Model Context Protocol: a standard way to expose typed tools that an AI client can call. |
| **HITL** | Human-in-the-Loop: a human must review and approve a proposed state-changing action. |
| **RBAC** | Role-Based Access Control: permissions depend on a user's assigned role. |
| **Fail-closed** | If a safety check cannot prove an operation is permitted, deny the operation rather than guessing yes. |
| **Simulator** | A safe, local model of services and their data. It is not a real cloud or production environment. |

## 3. The Big Picture

```mermaid
flowchart LR
    Browser["React dashboard"] -->|"HTTP + JWT"| API["FastAPI API"]
    API --> DB["SQLite or PostgreSQL"]
    API --> Graph["LangGraph workflow"]
    Graph --> Gateway["Typed MCP tool gateway"]
    Gateway --> Evidence["Logs, metrics, traces"]
    Gateway --> Search["Hybrid runbook search"]
    Gateway --> Sim["Isolated simulator"]
    Graph -. "optional; use_llm=true" .-> LLM["Ollama / llama.cpp"]
    Search --> Embedding["Local text embeddings"]
    Search --> Reranker["Optional cross-encoder reranking"]
    API --> Safety["Deterministic policy + approvals"]
    Safety --> DB
```

Think of the system as four cooperating parts:

1. **The browser** displays data, accepts user choices, and sends HTTP requests.
2. **The API** authenticates the user, checks permissions, validates requests, and coordinates work.
3. **The investigation workflow** gathers evidence, searches runbooks, analyzes dependencies, and produces a report.
4. **The data and safety layer** stores records and enforces approval rules independently of model output.

## 4. What Happens During an Investigation?

The API endpoint `POST /api/v1/incidents/{incident_id}/investigate` creates an `IncidentOrchestrator` and starts a LangGraph state machine. The state is a typed dictionary defined in [`backend/orchestration/state.py`](backend/orchestration/state.py). Each node receives the current state and returns the fields it has computed. The graph is defined in [`backend/orchestration/graph.py`](backend/orchestration/graph.py).

The normal sequence is:

1. **Incident Intake (deterministic):** normalize severity and service, redact sensitive text, classify the incident, and scan untrusted text for known prompt-injection patterns.
2. **Log Intelligence (deterministic):** query logs, health, metrics, and a correlated trace through the tool gateway; group similar log lines into templates and note error patterns.
3. **Knowledge Retrieval (deterministic):** search runbooks for relevant passages and collect their chunk IDs as valid citations.
4. **Dependency Analysis (deterministic):** inspect the service graph and calculate which services are upstream or downstream of the affected service.
5. **Root Cause Analysis:** use deterministic synthesis by default. If the API request explicitly includes `{"use_llm": true}`, the code may ask the configured local model to produce structured RCA output. If that model call fails, it falls back to deterministic synthesis.
6. **Citation Audit (deterministic control step):** compare cited log, metric, trace, and document-chunk IDs with the IDs actually gathered. Invalid citations are removed; an LLM RCA may receive one bounded retry with correction feedback.
7. **Remediation Planning (deterministic):** create a plan from the RCA and retrieved knowledge, classify each action against a static risk registry, or recommend manual investigation if the evidence is insufficient.
8. **Security & Governance (deterministic):** block unsafe cases, or create a pending human approval request for an allowed simulated change. The workflow does not automatically execute the requested change.
9. **Final Reporting (deterministic):** assemble the findings, evidence status, proposed plan, governance decision, and reasoning mode.

After a person approves and executes a simulated action, the approval service calls the recovery-verification tool and stores the measured outcome. The graph source also defines a verification node, but the current normal `START`-to-`END` investigation path does not route into that node; post-remediation verification happens in the approval/execution flow instead.

The graph has a hard `recursion_limit` of 12. Its default checkpointer is in-memory (`MemorySaver`), so do not treat it as durable workflow storage across process restarts. Investigation results and agent/tool history are also persisted in the application database.

### Why Split Deterministic Code and LLM Work?

A model can help phrase or rank hypotheses, but it is not the authority for permissions. This project intentionally keeps incident parsing, tool validation, citation checking, risk classification, approval rules, and execution gates in regular Python code. The only current LLM call in the investigation path is optional structured Root Cause Analysis; planning and final report assembly are deterministic.

## 5. How Runbook Search Works (RAG)

Runbooks are ingested through the knowledge API. The ingestion service parses a source, computes a SHA-256 content hash, detects duplicates or new versions, splits the text into overlapping chunks, stores document/chunk records, and indexes the chunks.

At query time, `HybridRetriever` can use:

1. **BM25:** lexical search that is good at exact operational identifiers such as `HTTP_503`, `pg_pool`, or `SQLSTATE 53300`.
2. **Dense search:** embeddings compare the meaning of the query and each chunk.
3. **Reciprocal Rank Fusion (RRF):** combine dense and BM25 rankings without assuming that their raw scores use the same scale.
4. **Cross-encoder reranking:** score the query and a smaller group of candidate passages together to refine their order.
5. **Filtering and context limits:** filter by service/document type, remove duplicate passages, and keep retrieved content within a token budget.

The available search modes are `dense`, `bm25`, `hybrid`, and `hybrid_rerank`. The default path uses `hybrid_rerank`. Qdrant stores dense vectors; the current BM25 corpus lives in the running retriever process and is rebuilt from document records when hydrated. If Qdrant is unreachable, the retriever can use an in-memory Qdrant instance, which is useful for lightweight development but is not durable vector storage.

The embedding model (`EMBEDDING_MODEL`) and reranker (`RERANKER_MODEL`) are **not** chat LLMs. They rank and retrieve text; they do not write the incident report.

## 6. MCP Tools: The Controlled Interface to Evidence and Actions

The MCP server exposes ten typed tools through the official Python SDK. The API's agents also call the shared `MCPToolGateway` directly. Both paths use the same schemas and gateway policies.

| Tool | Purpose |
| :--- | :--- |
| `search_incident_logs` | Read incident or service logs. |
| `get_service_health` | Read the current simulated health of a service. |
| `query_metrics` | Read approved metric names over a time window. |
| `inspect_trace` | Read spans for a trace ID. |
| `search_runbooks` | Retrieve matching runbook chunks. |
| `get_service_dependencies` | Read service relationships and blast radius. |
| `create_remediation_plan` | Record an advisory plan. |
| `request_human_approval` | Create an approval request for a permitted simulated action. |
| `execute_safe_simulation` | Execute an approved, allow-listed simulator change. |
| `verify_service_recovery` | Measure simulator recovery after the change. |

Each tool has a Pydantic input schema, a static risk/category policy, role checks, argument validation, and an invocation record. There is no arbitrary shell-execution tool.

## 7. Safety and Approval, Step by Step

The action risk registry is code, not an LLM response. It describes allowed simulated operations, risk levels, reversibility, and which actions are prohibited. The authorization engine checks roles and approval state and fails closed.

For a simulated action requiring approval:

1. The system creates a **pending** request containing the action and canonical argument hash.
2. An authorized approver reviews and approves or rejects it. A HIGH-risk operation requires the approver to be different from the requester (the Four-Eyes rule).
3. Approval mints an HMAC-SHA256 token bound to the request, incident, action, arguments, nonce, approver, and expiration.
4. At execution, the system verifies the token, action and arguments, expiry, user role, and idempotency key.
5. A database compare-and-swap changes the request from `approved` to `consumed`, preventing two simultaneous executions from reusing the token.
6. The system updates only simulator state, measures the result, and records the outcome. A rollback is also simulator-only.

CRITICAL actions such as shell execution or dropping a database are prohibited even if someone requests approval. The append-only audit chain records important events and can be verified from the dashboard or API.

## 8. Data: What Is Stored?

The SQLAlchemy models are in [`backend/database/models.py`](backend/database/models.py); migrations are under [`backend/database/migrations/`](backend/database/migrations/). The schema contains 18 model tables, including:

- **Identity:** users, roles, and user-role assignments.
- **Infrastructure and evidence:** services, service dependencies, incidents, log entries, metric points, and trace spans.
- **Knowledge:** documents and document chunks.
- **Execution:** agent executions, MCP tool invocations, remediation plans, approval requests, and verification runs.
- **Governance and measurement:** audit events and evaluation runs.

SQLite is convenient for local learning. PostgreSQL is the Compose/default full-stack database. SQLite is not a substitute for testing PostgreSQL-specific behavior or production database operations.

## 9. The Dashboard: Where to Click

The frontend is a React + TypeScript single-page application. [`frontend/src/App.tsx`](frontend/src/App.tsx) selects a page and [`frontend/src/hooks/useOpsPilotStore.ts`](frontend/src/hooks/useOpsPilotStore.ts) holds its client-side state and API calls.

| Dashboard area | What to learn there |
| :--- | :--- |
| **Executive Overview** | Current simulated incident count, service health, approval count, and benchmark highlights. |
| **Incidents** | Browse incidents and trigger reproducible simulator scenarios. |
| **Investigation** | Read the RCA, citations, plan, verification, dependency graph, and agent timeline. |
| **Topology & Health** | Explore services and dependency relationships. |
| **Approval Queue** | Review, approve, reject, or execute eligible simulated remediation. |
| **MCP Tool Activity** | Inspect tool calls and policy decisions. |
| **Audit Trail** | Inspect and verify hash-chained events. |
| **AI Evaluation** | Compare evaluation and retrieval metrics. |
| **Configuration** | Connect the browser to a local API and inspect the audited model registry. |

There are two different browser experiences:

- **Public Demo Replay Mode** displays deterministic sample data in the browser. It is not evidence that a backend or LLM is running.
- **Live Local API Mode** signs in to the local FastAPI server and reads live local database/API data. This connection alone does not switch on LLM reasoning.

The connection and mode are held in frontend runtime state. A browser refresh can return the page to demo mode, in which case connect again.

## 10. LLM Configuration: What “Live” Really Means

The backend's [`LocalLLMClient`](backend/core/llm/client.py) uses the `OLLAMA_BASE_URL` endpoint and configured model names. It supports Ollama's chat API and a llama.cpp OpenAI-compatible endpoint. Current defaults are:

| Setting | Default | Meaning |
| :--- | :--- | :--- |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Local model server address for a non-container backend. |
| `DEFAULT_LLM_MODEL` | `qwen2.5:7b-instruct` | First model attempted. |
| `FALLBACK_LLM_MODEL` | `qwen2.5:3b-instruct` | Second model attempted after failure of the first. |
| `LLM_TIMEOUT_SECONDS` | `60` | Request timeout. |

The model names must match actual server tags. Check with `ollama list`; either pull the configured tags or change the settings to match models already installed. For example, if the installed tag is `qwen3:8b`, set `DEFAULT_LLM_MODEL=qwen3:8b`.

Most importantly, **LLM inference is opt-in per investigation request**. The API request schema defaults `use_llm` to `false`; explicitly send `{"use_llm": true}` when calling the investigation endpoint to attempt local LLM-based RCA. The dashboard's current scenario trigger sends `use_llm: false`, so connecting the UI to the local API by itself still uses deterministic RCA. LLM, embedding, and reranker model settings are backend configuration; they are not changed by the dashboard login form.

For Docker Compose, the backend is a container, so its Ollama URL must point to the host address `http://host.docker.internal:11434`, not the container's own `localhost`. The current Compose service passes `OLLAMA_BASE_URL` but does not pass custom `DEFAULT_LLM_MODEL` or `FALLBACK_LLM_MODEL` values from `.env`; the backend therefore uses the defaults in `backend/core/config.py` unless those variables are explicitly added to the backend service environment.

On the first run, Python dependencies and local ONNX models may need to be downloaded. After dependencies and model files are present, inference can run locally without a paid cloud LLM API.

## 11. The Main API Areas

All application endpoints are grouped under `/api/v1`. Open `http://localhost:8000/docs` to explore the live OpenAPI schema.

| API area | Example endpoint | What it does |
| :--- | :--- | :--- |
| Authentication | `POST /api/v1/auth/token` | Exchange a username/password for an access token. |
| Incidents | `GET` / `POST /api/v1/incidents` | List, create, and update incidents. |
| Investigation | `POST /api/v1/incidents/{id}/investigate` | Run the LangGraph workflow; JSON body may set `use_llm`. |
| Approvals | `/api/v1/approvals` | Review and execute eligible approved simulator actions. |
| Services and audit | `/api/v1/services`, `/api/v1/audit` | Read topology and audit records; verify the audit chain. |
| Simulator | `/api/v1/simulator/scenarios` | List, trigger, and reset reproducible scenarios. |
| Knowledge | `/api/v1/documents/ingest`, `/api/v1/retrieval/search` | Add documents and search the runbook corpus. |
| MCP | `/api/v1/mcp/tools` | Inspect available tools and contracts. |

The backend's non-versioned operational endpoints include `/health`, `/ready`, and `/metrics`. `/health` says the process is responding; `/ready` checks database readiness.

## 12. Configuration Reference

Settings are loaded by Pydantic from process environment variables and `.env`; see [`backend/core/config.py`](backend/core/config.py) and [`.env.example`](.env.example). Never commit a populated `.env`.

| Variable group | Examples | Why it matters |
| :--- | :--- | :--- |
| Application | `APP_ENV`, `DEMO_MODE`, `LOG_LEVEL` | Select environment posture, public deterministic demo signaling, and log verbosity. |
| Database | `DATABASE_URL` | Use SQLite locally or PostgreSQL in the full Compose stack. |
| Authentication | `JWT_SECRET_KEY`, `JWT_ALGORITHM`, token lifetimes | Sign and validate user access tokens. |
| Approval signing | `APPROVAL_HMAC_SECRET` | Sign approval tokens; keep separate from the JWT secret. |
| Network security | `CORS_ALLOW_ORIGINS`, `TRUSTED_HOSTS` | Restrict browser origins and accepted host names. |
| Cache / rate limiting | `VALKEY_URL`, `RATE_LIMIT_REQUESTS_PER_MINUTE` | Use Valkey for rate-limit state; lightweight development can fall back to memory. |
| Local models | `OLLAMA_BASE_URL`, `DEFAULT_LLM_MODEL`, `FALLBACK_LLM_MODEL` | Select the local chat provider endpoint and exact model tags. |
| Retrieval models | `EMBEDDING_MODEL`, `RERANKER_MODEL` | Choose text embedding and passage reranking models. |
| Search storage | `QDRANT_URL`, `QDRANT_COLLECTION` | Configure dense vector storage. |
| Bootstrap admin | `SEED_ADMIN_USERNAME`, `SEED_ADMIN_EMAIL`, `SEED_ADMIN_PASSWORD` | Create the initial admin when running the seed command; for local direct use, export these in the shell that runs the command. |

In production mode, the application rejects short, placeholder, or identical JWT/HMAC secrets. Always generate separate random values and keep them in a secret manager or protected environment.

## 13. Repository Map

```text
backend/
  main.py                 FastAPI app, middleware, health/readiness/metrics
  api/v1/                 HTTP routes, request schemas, authentication dependencies
  agents/                 Deterministic investigation steps and optional LLM RCA
  orchestration/          LangGraph state schema and workflow
  mcp/                    Typed MCP server, schemas, policies, and gateway
  retrieval/              Embeddings, hybrid search, reranker, runtime hydration
  ingestion/              Document parsing, chunking, deduplication, and indexing
  approvals/               Approval, token validation, simulator execution, rollback
  security/                Deterministic authorization policy
  database/                ORM models, session handling, migrations, seed data, audit chain
  core/                    Configuration, logging, errors, rate limits, LLM client
  evaluation/              Agent, retrieval, and API load benchmark programs
frontend/
  src/App.tsx              Navigation, page selection, mode banner
  src/pages/               Dashboard views
  src/hooks/               Browser state and API interaction
  src/services/            API helpers and deterministic demo datasets
simulator/                 Isolated synthetic service behavior and scenario generators
datasets/
  runbooks/                Example searchable operations documentation
  evaluation/              Labeled scenarios, relevance judgments, benchmark outputs
infrastructure/
  docker/                  Backend, simulator, and frontend container build files
  monitoring/               Prometheus and Grafana configuration
tests/
  unit/                    Small component behavior
  integration/              API and multi-component workflows
  security/                 Authorization, injection, and safety cases
  e2e/                      End-to-end behavior
  evaluation/               Benchmark and dataset behavior
```

## 14. How to Study or Change the Project

If you are new to the codebase, read files in this order:

1. [`backend/main.py`](backend/main.py) — how the API application starts.
2. [`backend/api/v1/router.py`](backend/api/v1/router.py) and [`backend/api/v1/investigations.py`](backend/api/v1/investigations.py) — how HTTP requests reach the investigation.
3. [`backend/orchestration/state.py`](backend/orchestration/state.py) and [`backend/orchestration/graph.py`](backend/orchestration/graph.py) — what each workflow stage receives and returns.
4. [`backend/agents/deterministic.py`](backend/agents/deterministic.py) and [`backend/agents/reasoning.py`](backend/agents/reasoning.py) — evidence gathering and RCA logic.
5. [`backend/mcp/schemas.py`](backend/mcp/schemas.py) and [`backend/mcp/gateway.py`](backend/mcp/gateway.py) — tool contracts and enforcement boundary.
6. [`backend/security/policy.py`](backend/security/policy.py) and [`backend/approvals/service.py`](backend/approvals/service.py) — how approval and simulated execution are authorized.
7. [`frontend/src/App.tsx`](frontend/src/App.tsx), [`frontend/src/hooks/useOpsPilotStore.ts`](frontend/src/hooks/useOpsPilotStore.ts), and [`frontend/src/services/api.ts`](frontend/src/services/api.ts) — how the browser displays and calls the API.
8. Tests under `tests/` — executable examples of the expected behavior.

When adding behavior, follow the existing patterns: validate API input, use the shared gateway for tools, keep risk decisions in static policy code, add focused tests, and update this README if a user-visible flow changes.

## 15. Run Tests and Quality Checks

Run from the repository root after installing the development dependencies:

```powershell
.\.venv\Scripts\pytest.exe
.\.venv\Scripts\ruff.exe check backend simulator tests
.\.venv\Scripts\bandit.exe -r backend simulator -ll
```

Run frontend checks from `frontend/`:

```powershell
npm run typecheck
npm run lint
npm test
npm run build
```

The Makefile targets (`make test`, `make lint`, `make security-scan`, `make eval`, and `make benchmark`) provide equivalent shortcuts in compatible Unix-like environments. Benchmarks are distinct from unit tests: they measure retrieval, end-to-end scenario behavior, or API load using the repository's datasets and scripts.

## 16. Common Problems

| Symptom | Likely explanation and next step |
| :--- | :--- |
| Dashboard still shows Public Demo Replay Mode | Select **Connect Local API**, use the correct API URL, and sign in with a seeded user. Connecting to the API is separate from enabling the LLM. |
| API login returns unauthorized | Confirm the seed command ran against the same database URL used by the API, and use the exact bootstrap username/password. |
| Database connection refused | Lightweight mode: set SQLite URL in `.env`. Compose mode: verify Docker services are healthy and use PostgreSQL configuration. |
| Ollama connection refused | Start Ollama on the host and verify `http://localhost:11434/api/tags`; in Docker mode use `http://host.docker.internal:11434` from the backend container. |
| Model not found | Compare `DEFAULT_LLM_MODEL` and `FALLBACK_LLM_MODEL` to exact names from `ollama list`; pull a missing model or change the setting. |
| Investigation did not call an LLM | The request defaults to `use_llm=false`; explicitly enable it for that request. The current dashboard scenario trigger deliberately sends false. |
| Valkey unavailable warning in lightweight mode | The rate limiter falls back to an in-memory implementation. Start Valkey or use Compose if you need the shared cache. |
| Qdrant data disappears after restart in fallback mode | The in-memory fallback is temporary. Start Qdrant and use persistent storage for data that must survive restarts. |
| Port already in use | Stop the other service using ports 3000, 8000, 5432, 6333, 6379, 8080–8084, 9090, or 3001, or change the relevant local mapping. |

## 17. Further Reading

The README is the learning guide; these documents provide deeper reference detail:

- [`ARCHITECTURE.md`](ARCHITECTURE.md) — component interactions and sequence diagrams
- [`SYSTEM_DESIGN.md`](SYSTEM_DESIGN.md) — schema, technology decisions, and reasoning safeguards
- [`THREAT_MODEL.md`](THREAT_MODEL.md) — trust boundaries, threat analysis, and approval invariants
- [`EVALUATION_REPORT.md`](EVALUATION_REPORT.md) and [`BENCHMARKS.md`](BENCHMARKS.md) — methodology, results, and caveats
- [`docs/deployment/deployment_guide.md`](docs/deployment/deployment_guide.md) — hosted and self-hosted deployment
- [`FREE_TIER_AUDIT.md`](FREE_TIER_AUDIT.md) — dependency licenses and hosting limits
- [`CONTRIBUTING.md`](CONTRIBUTING.md) — development and contribution conventions
