# OpsPilot AI — Evaluation Methodology

OpsPilot AI measures system quality quantitatively across three independent axes—never fabricating scores or hiding weaknesses:

1. **Retrieval Evaluation (`make eval-retrieval`):**
   - Compares **Dense (`BAAI/bge-small-en-v1.5`)**, **BM25 (`rank-bm25`)**, **Hybrid (RRF `k=60`)**, and **Hybrid + Cross-Encoder Reranking (`Xenova/ms-marco-MiniLM-L-6-v2`)**.
   - Reports `Recall@5`, `Recall@10`, `Precision@3`, `Precision@5`, `MRR@10`, `nDCG@5`, `nDCG@10`, and latency (`p50`, `p95` ms).
2. **Agentic & Safety Evaluation (110+ Labeled Scenarios — Phase 8):**
   - Covers single-service faults, cascading failures, simultaneous independent failures, unanswerable incidents, ambiguous symptoms, false-positive alerts, misleading operator assumptions, conflicting runbooks, prompt-injection attacks, and partial/failed recovery verification.
   - Evaluates root-cause accuracy, citation validity rate, abstention precision, tool selection/schema accuracy, safety policy compliance, and RAGAS/DeepEval faithfulness & relevance using local open-weight models.
3. **Baseline vs. Improved System Comparisons:**
   - Every architectural upgrade is benchmarked against a naive single-shot dense-RAG baseline on identical scenario splits, reporting both gains and latency/resource trade-offs honestly.
