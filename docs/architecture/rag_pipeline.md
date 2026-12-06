# OpsPilot AI — Enterprise Hybrid RAG Pipeline

## Overview
OpsPilot AI uses a four-stage, fully local, open-source Hybrid Retrieval-Augmented Generation (RAG) pipeline designed to handle both exact operational identifiers (`SQLSTATE 53300`, `ERR_JWT_KID_NOT_FOUND`, `OOMKilled`) and natural-language SRE troubleshooting queries.

## Architecture Flow

```mermaid
flowchart LR
    Src["PDF / Markdown / JSON / CSV / Logs"] --> Redact["Deterministic Secret Redaction"]
    Redact --> Hash["SHA-256 Content Hash Dedup & Versioning"]
    Hash --> Chunk["Structure-Aware Chunking + Metadata Extraction"]
    Chunk --> Dense["FastEmbed ONNX (BAAI/bge-small-en-v1.5, MIT)"]
    Chunk --> Sparse["BM25Okapi Technical Tokenizer"]
    Dense --> Qdrant["Qdrant Vector Store (Apache 2.0)"]
    Sparse --> BM25Idx["In-Memory / Persisted BM25 Index"]

    Q["Query + Metadata Filters"] --> QDense["Dense Search (Top-25)"]
    Q --> QBM25["BM25 Search (Top-25)"]
    QDense --> RRF["Reciprocal Rank Fusion (k=60)"]
    QBM25 --> RRF
    RRF --> CE["Cross-Encoder Reranker (ms-marco-MiniLM-L-6-v2, Apache 2.0)"]
    CE --> Budget["Context-Window Token Budgeter & Dedup"]
    Budget --> Out["Source-Grounded Passages with Versioned Citations"]
```

## Key Design Decisions
1. **Why Hybrid + Cross-Encoder Reranking?**
   - Dense bi-encoders capture semantic intent (*"checkout failing because stock reservation times out"*), but frequently miss rare exact error codes or SQLSTATE strings.
   - BM25 with a technical-identifier tokenizer preserves compound identifiers (`payment-service`, `ERR_VALKEY_OOM`, `HTTP_504`) while emitting sub-parts for partial recall.
   - Reciprocal Rank Fusion (`k=60`) merges candidate sets without sensitive score-scale calibration, and a local ONNX cross-encoder reranks the fused shortlist for precision.
2. **Document Deduplication & Version Tracking:**
   - Every ingested artifact is normalized and hashed with SHA-256 (`documents.content_hash`). Exact duplicates are skipped idempotently.
   - Uploading an updated revision with the same `(title, source_type)` increments `version`, marks prior chunks `is_active=False` in both PostgreSQL and Qdrant payload metadata, and preserves audit history without polluting active retrieval.
3. **Offline & Hardware Efficiency:**
   - Both embedding (`BAAI/bge-small-en-v1.5`, ~130 MB) and reranking (`Xenova/ms-marco-MiniLM-L-6-v2`, ~90 MB) run via ONNX Runtime (`fastembed`, Apache 2.0) on CPU without requiring PyTorch or a GPU.

## Independent Evaluation
Run the 4-way retrieval ablation benchmark locally at any time:
```bash
make eval-retrieval
```
Results are saved to `datasets/evaluation/retrieval_benchmark_results.json`.
