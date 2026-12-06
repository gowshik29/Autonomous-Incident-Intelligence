# OpsPilot AI — Performance, Load & Optimization Benchmarks (`BENCHMARKS.md`)

**Measured Date:** 2026-11-26  
**Hardware / Runtime:** 2 vCPU, 7.8 GiB RAM, Ubuntu 24.04 Linux, Python 3.12.16, FastAPI + SQLAlchemy 2.0 Async, ONNX Runtime CPU (`fastembed==0.9.1`), Qdrant client  
**Reproducibility Commands:**
- `make benchmark` → [`datasets/evaluation/load_benchmark_results.json`](datasets/evaluation/load_benchmark_results.json)
- `make eval-retrieval` → [`datasets/evaluation/retrieval_benchmark_results.json`](datasets/evaluation/retrieval_benchmark_results.json)
- `make eval` → [`datasets/evaluation/agent_benchmark_results.json`](datasets/evaluation/agent_benchmark_results.json)

---

## 1. Concurrent Authenticated API Load Benchmark

Executed by [`run_api_load_benchmark`](backend/evaluation/load_benchmark.py) against the live FastAPI ASGI application with JWT authentication enabled across 4 mixed endpoints (`/health`, `/api/v1/services/topology`, `/api/v1/mcp/tools`, `/api/v1/simulator/scenarios`):

| Metric | Measured Result | Free-Tier / Local Target | Status |
| :--- | :---: | :---: | :---: |
| Concurrent Clients | `10` | `>= 10` | Pass |
| Total Requests | `100` | `100` | Pass |
| HTTP Errors (non-200) | **`0`** (0.00%) | `0` | Pass |
| Sustained Throughput | **`133.65 req/s`** | `>= 50 req/s` | Pass |
| p50 Response Latency | **`67.33 ms`** | `< 150 ms` | Pass |
| p95 Response Latency | **`171.91 ms`** | `< 300 ms` | Pass |
| p99 Response Latency | **`198.00 ms`** | `< 500 ms` | Pass |
| Peak Process RSS Memory (incl. FastAPI + SQLAlchemy + ONNX Runtime) | **`223.99 MB`** | `< 512 MB` (Render Free limit) | Pass |

> **Free-Tier Headroom Note:** Peak RSS (`223.99 MB`) stays well below Render Free Web Service's 512 MB RAM ceiling when `DEMO_MODE=true` is deployed without heavy local LLM weights.

---

## 2. Multi-Agent LangGraph Orchestration Latency (110-Scenario Sweep)

Measured across all 110 full pipeline invocations (8 graph steps per investigation: Intake → Log Intelligence → Knowledge Retrieval → Dependency Analysis → RCA + Citation Verification → Remediation Planning → Security & Governance → Final Reporting) in [`backend/evaluation/agent_benchmark.py`](backend/evaluation/agent_benchmark.py):

| Pipeline Mode | p50 Latency | p95 Latency | Graph Steps | Unbounded Loops |
| :--- | :---: | :---: | :---: | :---: |
| Deterministic + MCP + Hybrid RAG (`use_llm=False`) | **160.29 ms** | **303.59 ms** | 8 (bounded, `recursion_limit=12`) | 0 |

*Note on Local Ollama LLM Mode (`use_llm=True`):* When enabled against a local 4-bit quantized 7B/8B model (`qwen2.5:7b-instruct` Q4_K_M or `qwen3:8b` Q4_K_M on Ollama), only 3 reasoning nodes (RCA Synthesis, Remediation Rationale, Executive Report) call the LLM; the other 6 nodes remain deterministic Python (< 50 ms combined). Expected end-to-end latency on a 16 GB RAM CPU laptop is 15–45 seconds per incident, or 3–8 seconds with Apple Silicon Metal / NVIDIA CUDA acceleration.

---

## 3. Data-Driven Performance Optimization: CPU ONNX Cross-Encoder Candidate Pool

### Problem Identified in Phase 3
During the Phase 3 4-way retrieval ablation (`datasets/evaluation/retrieval_benchmark_results.json`), `hybrid_rerank` with `candidate_pool=25` achieved perfect ranking (`Recall@5 = 1.0000`, `MRR@10 = 1.0000`, `nDCG@10 = 1.0000`), but CPU-only ONNX cross-encoder inference (`Xenova/ms-marco-MiniLM-L-6-v2`) dominated latency at `1978–3132 ms` p50 on 2 vCPUs.

### Controlled Experiment (`candidate_pool` Sweep)
Executed by [`run_reranker_pool_optimization`](backend/evaluation/load_benchmark.py) over all 24 labeled queries in [`retrieval_qrels.json`](datasets/evaluation/retrieval_qrels.json) on the same 2 vCPU VM:

| `candidate_pool` | Recall@5 | MRR@10 | nDCG@10 | p50 Latency | p95 Latency | Latency Delta vs. 25 |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `25` (Initial Default) | 1.0000 | 1.0000 | 1.0000 | 3132.05 ms | 3907.84 ms | Baseline |
| **`15` (Adopted Default)** | **1.0000** | **1.0000** | **1.0000** | **1181.21 ms** | **2062.03 ms** | **-62.3% p50 (2.65× faster)** |
| `10` (Low-Latency Option) | 0.9792 | 1.0000 | 0.9839 | 543.46 ms | 902.20 ms | -82.6% p50 (5.76× faster, -0.0161 nDCG) |

### Engineering Decision Applied
Updated [`HybridRetriever.search`](backend/retrieval/hybrid.py) default from `candidate_pool=25` → **`candidate_pool=15`**, achieving a **2.65× CPU p50 speedup (-62.3% latency)** with **0.0000 degradation** across Recall@5, MRR@10, and nDCG@10. Callers running on ultra-constrained hardware can pass `candidate_pool=10` for 543 ms p50 at 0.9839 nDCG@10, or `mode="hybrid"` (`21.26 ms` p50, `0.9456` nDCG@10) when sub-50 ms retrieval is required.

---

## 4. Retrieval Engine Latency Breakdown (4-Way Ablation)

From [`datasets/evaluation/retrieval_benchmark_results.json`](datasets/evaluation/retrieval_benchmark_results.json):

| Mode | p50 Latency | p95 Latency | Primary Compute Stage |
| :--- | :---: | :---: | :--- |
| `bm25` | 0.47 ms | 0.55 ms | In-memory BM25Okapi lexical scoring |
| `dense` | 21.02 ms | 31.08 ms | ONNX `BAAI/bge-small-en-v1.5` query embedding + Qdrant cosine search |
| `hybrid` | 21.26 ms | 24.04 ms | Dense + BM25 + RRF ($k=60$) fusion |
| `hybrid_rerank` (`pool=25`) | 1978.18 ms | 2379.31 ms | Cross-encoder scoring 25 pairs on 2 vCPUs |
| `hybrid_rerank` (`pool=15`) | 1181.21 ms | 2062.03 ms | Cross-encoder scoring 15 pairs on 2 vCPUs (new default) |

---

## 5. Frontend Production Bundle Benchmark

Measured during Phase 7 Vite 6 production build (`cd frontend && npm run build`):

| Metric | Measured Result |
| :--- | :---: |
| TypeScript Strict Check (`tsc --noEmit`) | 0 errors |
| Vitest Smoke Suite (`npm run test`) | 2/2 passed |
| Production Bundle Build Time | `1.57 s` |
| `npm audit` Known Vulnerabilities | `0` |
| Hosting Compatibility | 100% static SPA (`frontend/dist/`) for \$0 Cloudflare Pages |
