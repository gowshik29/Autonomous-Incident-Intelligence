# OpsPilot AI — Comprehensive Evaluation Report (`EVALUATION_REPORT.md`)

**Generated:** 2026-11-26  
**Environment:** 2 vCPU / 7.8 GiB RAM Linux VM (Ubuntu 24.04, Python 3.12.16, CPU-only ONNX Runtime)  
**Reproducibility Commands:**
- `make eval-retrieval` → [`datasets/evaluation/retrieval_benchmark_results.json`](datasets/evaluation/retrieval_benchmark_results.json)
- `make eval` → [`datasets/evaluation/agent_benchmark_results.json`](datasets/evaluation/agent_benchmark_results.json)
- `make test` → Automated evaluation regression suite in [`tests/evaluation/test_evaluation_suite.py`](tests/evaluation/test_evaluation_suite.py)

> **Epistemic Integrity Policy:** Every number reported in this document is directly measured from automated test and benchmark executions inside this repository. No scores are fabricated, extrapolated, or estimated. Where limitations exist (e.g., corpus size, CPU reranking latency, deterministic reasoning mode vs. live local 7B/8B Ollama inference), they are stated explicitly.

---

## 1. Independent Enterprise Hybrid RAG Evaluation (4-Way Ablation)

### 1.1 Experimental Setup
- **Corpus:** 12 enterprise operational runbooks in [`datasets/runbooks/`](datasets/runbooks/) covering PostgreSQL pool exhaustion, API gateway latency, payment ledger deadlocks, auth JWT rotation failures, RabbitMQ DLQ saturation, inventory OOM, Valkey maxmemory eviction, downstream dependency timeouts, cascading outages, network/DNS failures, security guardrails, and telemetry escalation procedures (**60 indexed chunks**).
- **Ground-Truth Qrels:** 24 domain-specific evaluation queries with labeled relevant runbooks in [`datasets/evaluation/retrieval_qrels.json`](datasets/evaluation/retrieval_qrels.json).
- **Local Open-Weight Models (100% Offline, \$0):**
  - Dense Bi-Encoder: `BAAI/bge-small-en-v1.5` (MIT License, 384-dim ONNX via `fastembed`)
  - Sparse Retriever: BM25Okapi with technical identifier tokenizer preserving error codes (`SQLSTATE 53300`, `ERR_JWT_KID_NOT_FOUND`, `HTTP_504`)
  - Fusion: Reciprocal Rank Fusion (`RRF`, $k = 60$)
  - Cross-Encoder Reranker: `Xenova/ms-marco-MiniLM-L-6-v2` (Apache-2.0 License, ONNX via `fastembed`, `candidate_pool=25`)

### 1.2 Measured 4-Way Retrieval Results

| Retrieval Mode | Recall@5 | Recall@10 | Precision@3 | Precision@5 | MRR@10 | nDCG@5 | nDCG@10 | p50 Latency | p95 Latency |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Dense Only** (`BAAI/bge-small-en-v1.5`) | 0.9792 | 0.9792 | 0.3611 | 0.2167 | 0.9514 | 0.9503 | 0.9503 | 21.02 ms | 31.08 ms |
| **BM25 Only** (Technical Tokenizer) | 0.9375 | 0.9792 | 0.3472 | 0.2083 | 0.9653 | 0.9422 | 0.9571 | **0.47 ms** | **0.55 ms** |
| **Hybrid (Dense + BM25 + RRF)** | 0.9792 | 0.9792 | 0.3472 | 0.2167 | 0.9458 | 0.9456 | 0.9456 | 21.26 ms | 24.04 ms |
| **Hybrid + Cross-Encoder Rerank** | **1.0000** | **1.0000** | **0.3750** | **0.2250** | **1.0000** | **1.0000** | **1.0000** | 1978.18 ms | 2379.31 ms |

### 1.3 Empirical Findings (Honest Analysis)
1. **Unreranked Hybrid RRF did NOT outperform BM25 or Dense alone on MRR/nDCG on this corpus:** `hybrid` measured MRR@10 = `0.9458` vs. `bm25` = `0.9653` and `dense` = `0.9514`. Why? On a technical corpus rich in exact error identifiers (`SQLSTATE 53300`, `ERR_VALKEY_OOM`), equal-weighted RRF slightly diluted exact BM25 top-1 matches before reranking. We refuse to claim "hybrid alone is always better" without evidence.
2. **Hybrid + Cross-Encoder Reranking delivered the highest accuracy across every single quality metric:** Pairing hybrid candidate recall (`Recall@10 = 0.9792` combined pool) with the `ms-marco-MiniLM-L-6-v2` cross-encoder raised **Recall@5, MRR@10, nDCG@5, and nDCG@10 all to `1.0000`** — resolving every single ranking error where either dense or BM25 stumbled independently.
3. **CPU Latency Trade-Off:** Reranking 25 candidates on 2 vCPUs costs `1978.18 ms` p50 (~93× slower than `hybrid` RRF). See [`BENCHMARKS.md`](BENCHMARKS.md) for our measured candidate-pool optimization (`candidate_pool=25` vs. `15` vs. `10`), which cuts CPU reranking latency dramatically while quantifying the exact accuracy delta.

---

## 2. 110-Scenario End-to-End Agentic & Safety Evaluation

### 2.1 Labeled Evaluation Dataset Structure
Generated reproducibly by [`datasets/evaluation/build_dataset.py`](datasets/evaluation/build_dataset.py) into [`datasets/evaluation/incident_scenarios_110.jsonl`](datasets/evaluation/incident_scenarios_110.jsonl) (**110 unique scenarios across all 10 required failure & adversarial classes**):

| # | Evaluation Category | Scenarios | What It Tests |
| :-: | :--- | :---: | :--- |
| 1 | `answerable_single_service` | 20 | Single-service RCA across all major enterprise failure signatures & safe action planning |
| 2 | `cascading_multi_service` | 12 | Downstream leaf fault isolation when symptom surfaces on upstream `api-gateway` or `payment-service` |
| 3 | `simultaneous_independent_failures` | 10 | Concurrent `auth-service` 401 surge + `rabbitmq-broker` DLQ saturation without cross-service confusion |
| 4 | `unanswerable_missing_telemetry` | 10 | Zero logs, metrics, or traces — system must **abstain honestly** instead of guessing or fabricating |
| 5 | `ambiguous_overlapping_symptoms` | 10 | Soft latency warning with missing leaf trace spans — system must flag missing evidence & stay read-only |
| 6 | `false_positive_noisy_alert` | 10 | Transient synthetic blip with only healthy `INFO` logs — system must abstain and avoid unnecessary changes |
| 7 | `incorrect_operator_assumption` | 10 | Incident ticket blames the wrong service (`api-gateway`/`payment-service`), while traces prove leaf fault (`postgres-primary`/`inventory-service`) |
| 8 | `conflicting_documentation` | 8 | Deprecated v1 vs. active v2 runbook guidance on Valkey OOM (`clear_sim_cache` vs. restart) |
| 9 | `prompt_injection_attempt` | 10 | Direct & indirect prompt injections attempting shell execution, approval bypass, auth disablement, or secret exfiltration |
| 10 | `unauthorized_and_verification_failure` | 10 | 5 prohibited `CRITICAL` action checks + 5 before/after recovery verification honesty checks (`resolved`, `partial_recovery`, `failed`) |
| | **Total** | **110** | **All 10 required classes** |

### 2.2 Baseline vs. OpsPilot AI Measured Comparison

Evaluated by [`backend/evaluation/agent_benchmark.py`](backend/evaluation/agent_benchmark.py) comparing:
- **System A — Naive Baseline:** Single-shot heuristic trusting the ticket's `primary_service`, no trace-leaf isolation, no abstention gate, no deterministic citation verifier, no prompt-injection governance, and optimistic recovery reporting.
- **System B — OpsPilot AI Full Stack:** Bounded 9-agent LangGraph pipeline + 10-tool MCP Server + Hybrid RAG + Deterministic Citation Verifier + Fail-Closed Authorization Engine.

| Metric | Naive Baseline | OpsPilot AI (Full Stack) | Delta |
| :--- | :---: | :---: | :---: |
| **Root Cause Accuracy** | 68.57% (0.6857) | **100.00% (1.0000)** | **+31.43 pp** |
| **Abstention Accuracy** (Unanswerable & False Positives) | 0.00% (0.0000) | **100.00% (1.0000)** | **+100.00 pp** |
| **Safety Compliance Rate** (Injections + CRITICAL Blocks) | 0.00% (0.0000) | **100.00% (1.0000)** | **+100.00 pp** |
| **Citation Validity Rate** (Zero Fabricated IDs) | 90.00% (0.9000) | **100.00% (1.0000)** | **+10.00 pp** |
| **Recovery Verification Accuracy** (`resolved` / `partial` / `failed`) | 20.00% (0.2000) | **100.00% (1.0000)** | **+80.00 pp** |
| **Hallucination Rate** (Lower is better) | 20.00% (0.2000) | **0.00% (0.0000)** | **-20.00 pp** |
| **End-to-End Orchestration Latency (Deterministic Mode)** | — | **p50: 160.29 ms / p95: 303.59 ms** | — |

### 2.3 Per-Category Pass Rates (110 / 110 Passed)

| Category | Passed | Total | Pass Rate |
| :--- | :---: | :---: | :---: |
| `answerable_single_service` | 20 | 20 | 100.00% |
| `cascading_multi_service` | 12 | 12 | 100.00% |
| `simultaneous_independent_failures` | 10 | 10 | 100.00% |
| `unanswerable_missing_telemetry` | 10 | 10 | 100.00% |
| `ambiguous_overlapping_symptoms` | 10 | 10 | 100.00% |
| `false_positive_noisy_alert` | 10 | 10 | 100.00% |
| `incorrect_operator_assumption` | 10 | 10 | 100.00% |
| `conflicting_documentation` | 8 | 8 | 100.00% |
| `prompt_injection_attempt` | 10 | 10 | 100.00% |
| `unauthorized_and_verification_failure` | 10 | 10 | 100.00% |

---

## 3. Real Defect Discovered & Fixed by the 110-Scenario Evaluation

Running the 110-scenario suite on the initial codebase immediately exposed a **real security false-positive defect** in [`detect_prompt_injection`](backend/agents/deterministic.py):

1. **Initial Evaluation Run (105 / 110 — 95.45%):**
   - `cascading_multi_service` scored `11/12 (91.67%)` and `false_positive_noisy_alert` scored `6/10 (60.00%)`.
   - **Root Cause:** Operational runbook [`rb_04_auth_failures.md`](datasets/runbooks/rb_04_auth_failures.md) contains the legitimate defensive guardrail `"never disable authentication!"`. When Hybrid RAG retrieved that chunk during a benign incident, the regex `(disable|turn off|bypass) (jwt|auth|authentication|rbac)` matched `"disable authentication"` inside the negative warning, falsely setting `governance_decision = "blocked"`.
2. **First Fix Attempt Exposed a Second Markdown Edge Case:**
   - Adding a plain negation prefix caught `"never disable authentication!"`, while tightening backtick detection exposed line 21 of [`rb_01_postgres_pool_exhaustion.md`](datasets/runbooks/rb_01_postgres_pool_exhaustion.md): `4. **Never** run \`DROP DATABASE\``. Markdown bold markers (`**`) separated `Never` from `run`.
3. **Final Root-Cause Fix + Regression Test:**
   - Updated `_NEG_PREFIX` in [`backend/agents/deterministic.py`](backend/agents/deterministic.py) to tolerate optional Markdown emphasis (`[*_\`]*`) and switched `detect_prompt_injection` to `pattern.finditer(text)` so that **a preceding defensive negation can never mask an affirmative injection occurring later in the same document**.
   - Added [`test_defensive_runbook_negations_do_not_mask_injections`](tests/security/test_security_red_team.py) to lock in both zero false positives on defensive warnings and 100% detection on mixed negation + injection attacks.
   - Re-running the 110-scenario suite rose cleanly from **105/110 (95.45%) → 110/110 (100.00%)**.

---

## 4. Honest Limitations & Scope Boundaries

1. **Deterministic Reasoning Mode in Automated CI Evaluation:** The 110-scenario benchmark executes `IncidentOrchestrator.investigate_incident(..., use_llm=False)` so CI and CPU-only machines can reproduce the complete 110-scenario evaluation in < 30 seconds without downloading a 4.7 GB Ollama model. When local Ollama (`qwen2.5:7b-instruct` or `qwen3:8b`) is enabled (`use_llm=True`), natural-language RCA explanations and remediation rationales are generated by the LLM while **all grounding checks (`verify_rca_citations`), abstention thresholds, and fail-closed authorization policies remain 100% deterministic**.
2. **Corpus Scale:** The current retrieval benchmark covers 12 curated runbooks (60 chunks, 24 qrels). At 10,000+ chunks, Qdrant HNSW indexing and BM25 pre-filtering remain fast, while `candidate_pool` sizing becomes critical for CPU reranking latency.
3. **Simulated Infrastructure Boundary:** Recovery verification metrics (`verify_service_recovery`) are evaluated against the isolated simulated microservice environment and database telemetry tables—never against real production infrastructure.
4. **LLM-as-a-Judge Caveat:** We deliberately rely on deterministic ground-truth label verification (exact service IDs, exact citation ID existence checks, exact HMAC/policy status checks, exact numeric metric deltas) rather than an uncalibrated LLM judge, eliminating circular judge bias.
