"""Integration tests for ingestion dedup, versioning, hybrid RAG API, and retrieval metrics."""

from __future__ import annotations

from pathlib import Path

from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from backend.evaluation.retrieval_benchmark import run_retrieval_benchmark
from backend.retrieval.embeddings import HashEmbeddingProvider
from backend.retrieval.reranker import LexicalOverlapReranker
from backend.retrieval.runtime import build_retriever, hydrate_retriever_from_db, set_retriever


async def test_ingest_dedup_versioning_and_hybrid_search_api(
    client: AsyncClient,
    db_session: AsyncSession,
    seeded_users: dict[str, dict[str, str]],
) -> None:
    set_retriever(build_retriever(use_lightweight_test_models=True))
    eng_headers = {"Authorization": f"Bearer {seeded_users['engineer']['token']}"}
    viewer_headers = {"Authorization": f"Bearer {seeded_users['viewer']['token']}"}

    v1_body = (
        "# PostgreSQL Pool Runbook\n\n"
        "## Detection\n"
        "SQLSTATE 53300 indicates postgres-primary connection exhaustion on payment-service.\n\n"
        "## Remediation\n"
        "Run scale_db_connection_pool after verifying CPU headroom.\n"
    )
    res1 = await client.post(
        "/api/v1/documents/ingest",
        headers=eng_headers,
        json={
            "title": "Postgres Pool Runbook",
            "source_type": "markdown",
            "content": v1_body,
            "service_scope": "postgres-primary",
        },
    )
    assert res1.status_code == 201
    d1 = res1.json()
    assert d1["status"] == "indexed"
    assert d1["version"] == 1
    assert d1["chunk_count"] >= 2

    # Exact duplicate ingestion must be skipped without creating a new version
    dup = await client.post(
        "/api/v1/documents/ingest",
        headers=eng_headers,
        json={
            "title": "Postgres Pool Runbook",
            "source_type": "markdown",
            "content": v1_body,
            "service_scope": "postgres-primary",
        },
    )
    assert dup.status_code == 201
    assert dup.json()["status"] == "duplicate"
    assert dup.json()["document_id"] == d1["document_id"]

    # Updated content with same title increments version to v2 and marks v1 inactive
    v2_body = v1_body + "\n## Addendum v2\nAlso terminate orphaned idle-in-transaction queries.\n"
    res2 = await client.post(
        "/api/v1/documents/ingest",
        headers=eng_headers,
        json={
            "title": "Postgres Pool Runbook",
            "source_type": "markdown",
            "content": v2_body,
            "service_scope": "postgres-primary",
        },
    )
    assert res2.status_code == 201
    assert res2.json()["status"] == "new_version"
    assert res2.json()["version"] == 2

    # Active-only document list shows only v2
    docs_active = await client.get("/api/v1/documents?active_only=true", headers=viewer_headers)
    assert docs_active.status_code == 200
    assert docs_active.json()["total"] == 1
    assert docs_active.json()["items"][0]["version"] == 2

    # Search across all 4 retrieval modes with metadata filtering & token budget
    for mode in ("dense", "bm25", "hybrid", "hybrid_rerank"):
        search = await client.post(
            "/api/v1/retrieval/search",
            headers=viewer_headers,
            json={
                "query": "SQLSTATE 53300 idle-in-transaction postgres pool",
                "mode": mode,
                "top_k": 3,
                "service_scope": "postgres-primary",
                "active_only": True,
                "max_context_tokens": 500,
            },
        )
        assert search.status_code == 200
        body = search.json()
        assert body["mode"] == mode
        assert len(body["passages"]) >= 1
        assert all(p["version"] == 2 for p in body["passages"])
        assert body["total_tokens_used"] <= 500
        assert "[doc:" in body["passages"][0]["citation_label"]

    # Verify DB hydration rebuilds retriever state cleanly on fresh instance
    fresh = build_retriever(use_lightweight_test_models=True)
    hydrated_count = await hydrate_retriever_from_db(db_session, fresh)
    assert hydrated_count >= 3
    hydrated_search = fresh.search("SQLSTATE 53300", mode="hybrid_rerank", active_only=True)
    assert len(hydrated_search.passages) >= 1
    assert all(p.version == 2 for p in hydrated_search.passages)

    # Audited model registry endpoint
    models_resp = await client.get("/api/v1/llm/models", headers=viewer_headers)
    assert models_resp.status_code == 200
    assert any(m["model_id"] == "qwen2.5:7b-instruct" for m in models_resp.json())

    set_retriever(None)


def test_retrieval_benchmark_harness_runs_end_to_end() -> None:
    """Verify the 4-way retrieval evaluation pipeline runs cleanly on the real runbooks + qrels."""
    root = Path(__file__).resolve().parents[2]
    report = run_retrieval_benchmark(
        runbooks_dir=root / "datasets" / "runbooks",
        qrels_path=root / "datasets" / "evaluation" / "retrieval_qrels.json",
        embedder=HashEmbeddingProvider(dimension=128),
        reranker=LexicalOverlapReranker(),
    )
    assert report["query_count"] == 24
    assert report["corpus_chunks"] >= 20
    assert [m["mode"] for m in report["modes"]] == ["dense", "bm25", "hybrid", "hybrid_rerank"]
    for row in report["modes"]:
        assert 0.0 <= row["recall_at_5"] <= 1.0
        assert 0.0 <= row["ndcg_at_10"] <= 1.0
        assert row["latency_p50_ms"] >= 0.0
