"""Concurrent API load & resource benchmark + CPU ONNX reranker candidate-pool tuning."""

from __future__ import annotations

import asyncio
import json
import resource
import secrets
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np
from httpx import ASGITransport, AsyncClient

from backend.core.config import get_settings
from backend.core.security import create_access_token, hash_password
from backend.database.models import User, UserRole
from backend.database.seed import seed_roles, seed_topology
from backend.database.session import Base, dispose_engine, get_engine, get_session_factory
from backend.evaluation.retrieval_benchmark import (
    _dedup_doc_names,
    compute_mrr_at_k,
    compute_ndcg_at_k,
    compute_recall_at_k,
    load_runbook_corpus,
)
from backend.main import create_app
from backend.retrieval.embeddings import FastEmbedProvider
from backend.retrieval.hybrid import HybridRetriever
from backend.retrieval.reranker import FastEmbedCrossEncoderReranker
from backend.retrieval.runtime import build_retriever, set_retriever


async def run_api_load_benchmark(*, concurrency: int = 10, total_requests: int = 100) -> dict[str, Any]:
    """Measure real concurrent HTTP throughput, p50/p95/p99 latency, and peak RSS memory."""
    with tempfile.TemporaryDirectory() as tmpdir:
        import os

        os.environ["APP_ENV"] = "test"
        os.environ["DATABASE_URL"] = f"sqlite+aiosqlite:///{tmpdir}/load_bench.db"
        os.environ["RATE_LIMIT_ENABLED"] = "false"
        os.environ["JWT_SECRET_KEY"] = secrets.token_urlsafe(32)
        get_settings.cache_clear()
        await dispose_engine()

        settings = get_settings()
        app = create_app(settings=settings)
        set_retriever(build_retriever(use_lightweight_test_models=True))

        engine = get_engine()
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

        factory = get_session_factory()
        async with factory() as session:
            roles = await seed_roles(session)
            await seed_topology(session)
            user = User(
                username="load_eng",
                email="load@opspilot.example.com",
                password_hash=hash_password("LoadBenchPass!2026"),
                is_active=True,
            )
            session.add(user)
            await session.flush()
            session.add(UserRole(user_id=user.id, role_id=roles["engineer"].id))
            await session.commit()
            token = create_access_token(subject=user.id, username=user.username, roles=["engineer"], settings=settings)

        headers = {"Authorization": f"Bearer {token}"}
        latencies_ms: list[float] = []
        errors = 0
        sem = asyncio.Semaphore(concurrency)

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://testserver") as client:

            async def _one(i: int) -> None:
                nonlocal errors
                endpoint = (
                    "/health"
                    if i % 4 == 0
                    else "/api/v1/services/topology"
                    if i % 4 == 1
                    else "/api/v1/mcp/tools"
                    if i % 4 == 2
                    else "/api/v1/simulator/scenarios"
                )
                async with sem:
                    t0 = time.perf_counter()
                    resp = await client.get(endpoint, headers=headers)
                    latencies_ms.append((time.perf_counter() - t0) * 1000.0)
                    if resp.status_code != 200:
                        errors += 1

            wall_start = time.perf_counter()
            await asyncio.gather(*[_one(i) for i in range(total_requests)])
            wall_s = time.perf_counter() - wall_start

        await dispose_engine()
        set_retriever(None)
        os.environ.pop("JWT_SECRET_KEY", None)
        get_settings.cache_clear()

    rss_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 2)
    return {
        "concurrency": concurrency,
        "total_requests": total_requests,
        "errors": errors,
        "throughput_rps": round(total_requests / max(wall_s, 1e-6), 2),
        "latency_p50_ms": round(float(np.percentile(latencies_ms, 50)), 2),
        "latency_p95_ms": round(float(np.percentile(latencies_ms, 95)), 2),
        "latency_p99_ms": round(float(np.percentile(latencies_ms, 99)), 2),
        "peak_rss_mb": rss_mb,
    }


def run_reranker_pool_optimization(runbooks_dir: Path, qrels_path: Path) -> list[dict[str, Any]]:
    """Compare CPU ONNX reranking latency and accuracy across candidate_pool sizes (25, 15, 10)."""
    embedder = FastEmbedProvider("BAAI/bge-small-en-v1.5")
    reranker = FastEmbedCrossEncoderReranker("Xenova/ms-marco-MiniLM-L-6-v2")
    retriever = HybridRetriever(
        embedder=embedder,
        reranker=reranker,
        qdrant_url=None,
        collection_name="opt_bench",
    )
    retriever.index_chunks(load_runbook_corpus(runbooks_dir))
    qrels = json.loads(qrels_path.read_text(encoding="utf-8"))

    rows: list[dict[str, Any]] = []
    for pool_size in (25, 15, 10):
        r5, mrr10, n10, lats = [], [], [], []
        for item in qrels:
            rel = set(item["relevant_docs"])
            res = retriever.search(
                item["query"],
                mode="hybrid_rerank",
                top_k=10,
                candidate_pool=pool_size,
                max_context_tokens=12000,
            )
            docs = _dedup_doc_names([p.title for p in res.passages])
            r5.append(compute_recall_at_k(docs, rel, 5))
            mrr10.append(compute_mrr_at_k(docs, rel, 10))
            n10.append(compute_ndcg_at_k(docs, rel, 10))
            lats.append(res.latency_ms)
        rows.append(
            {
                "candidate_pool": pool_size,
                "recall_at_5": round(float(np.mean(r5)), 4),
                "mrr_at_10": round(float(np.mean(mrr10)), 4),
                "ndcg_at_10": round(float(np.mean(n10)), 4),
                "latency_p50_ms": round(float(np.percentile(lats, 50)), 2),
                "latency_p95_ms": round(float(np.percentile(lats, 95)), 2),
            }
        )
    return rows


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2]
    load_res = asyncio.run(run_api_load_benchmark(concurrency=10, total_requests=100))
    opt_res = run_reranker_pool_optimization(
        root / "datasets" / "runbooks",
        root / "datasets" / "evaluation" / "retrieval_qrels.json",
    )
    combined = {
        "api_load_benchmark": load_res,
        "reranker_pool_optimization": opt_res,
    }
    out = root / "datasets" / "evaluation" / "load_benchmark_results.json"
    out.write_text(json.dumps(combined, indent=2), encoding="utf-8")
    print(json.dumps(combined, indent=2))
