# OpsPilot AI — Free-Tier & Open-Source License Audit (`FREE_TIER_AUDIT.md`)

**Last Verified:** November 26, 2026  
**Policy:** Zero paid APIs, zero paid cloud subscriptions, zero mandatory credit cards, zero expiring trial databases. All core functionality runs 100% locally offline after initial package and model weight downloads.

---

## 1. Software & Model Dependencies

| Component | Software / Model | License | Commercial Use | Usage Restrictions / Notes |
| :--- | :--- | :--- | :--- | :--- |
| Primary Local LLM | `Qwen/Qwen2.5-7B-Instruct` / `Qwen/Qwen3-8B` (GGUF) | Apache 2.0 | Yes | Permissive OSI license; fits 16 GB RAM at Q4_K_M (~4.7–5.5 GB). |
| Lightweight Fallback LLM | `Qwen/Qwen2.5-3B-Instruct` (GGUF) | Apache 2.0 | Yes | CPU-friendly fallback (~2.1 GB RAM). |
| Dense Embeddings | `BAAI/bge-small-en-v1.5` (alt: `nomic-embed-text-v1.5`) | MIT / Apache 2.0 | Yes | ~130 MB RAM on CPU. Jina models rejected due to CC-BY-NC-4.0. |
| Cross-Encoder Reranker | `cross-encoder/ms-marco-MiniLM-L-6-v2` (alt: `BAAI/bge-reranker-v2-m3`) | Apache 2.0 | Yes | ~90 MB RAM on CPU (MiniLM) or ~1.1 GB (bge-v2-m3). |
| Local Inference Runtime | Ollama / llama.cpp | MIT | Yes | Local single-node runtime; auto GPU offload + CPU fallback. |
| Backend Framework | FastAPI / Uvicorn / Pydantic v2 | MIT / BSD-3-Clause | Yes | No restrictions. |
| Database ORM & Migrations | SQLAlchemy 2.0 / Alembic / asyncpg / aiosqlite | MIT / Apache 2.0 | Yes | Supports PostgreSQL 16 and SQLite fallback. |
| Auth & Crypto | PyJWT / bcrypt | MIT / Apache 2.0 | Yes | Standard JWT + salted bcrypt password hashing. |
| Agent Orchestration | LangGraph OSS library (`langgraph`) | MIT | Yes | Strictly OSS library only; proprietary LangSmith / LangGraph Platform excluded. |
| MCP Server / Client | Official MCP Python SDK (`mcp`) | MIT | Yes | Typed tool schemas over Streamable HTTP & stdio. |
| Primary Database | PostgreSQL 16 | PostgreSQL License | Yes | Permissive BSD/MIT-style license. |
| Vector Database | Qdrant (self-hosted) | Apache 2.0 | Yes | Self-hosted container; no Qdrant Cloud dependency required. |
| Cache / Rate Limiting | Valkey 8.1 | BSD-3-Clause | Yes | Linux Foundation fork of Redis OSS 7.2.4; avoids Redis 7.4+/8 RSALv2/SSPLv1/AGPLv3. |
| Message Broker | RabbitMQ OSS | MPL-2.0 | Yes | File-level weak copyleft; does not affect application code. |
| Observability | OpenTelemetry / Prometheus / structlog | Apache 2.0 / MIT | Yes | Fully permissive. |
| Metrics Dashboards | Grafana OSS (self-hosted) | **AGPLv3** | Yes* | Free to self-host unmodified in Docker Compose; AGPLv3 noted transparently. |
| AI Evaluation | Custom deterministic harness (`retrieval_benchmark.py`, `agent_benchmark.py`, `load_benchmark.py`) + `pytest` | MIT | Yes | Zero paid LLM-judge APIs; deterministic ground-truth label verification + real ONNX retrieval metrics. |
| Frontend | React 19 / TypeScript / Vite / Vanilla CSS / Recharts / Lucide / Custom SVG Dependency Graph | MIT / Apache 2.0 | Yes | Static SPA output (`0` npm vulnerabilities). |

---

## 2. Public Demo Mode Free-Tier Hosting Audit (Verified Nov 2026)

Public Demo Mode runs **deterministic sample replays** (with a persistent UI indicator) and never claims local LLM inference runs on free cloud instances. Full live AI inference runs locally via Docker Compose + Ollama.

| Service | Role | Free Allowance | Cold Start / Sleep | Persistence & Storage | Card Required? | Expiration | Replacement Procedure |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Cloudflare Pages** | Static React Frontend | Unlimited static bandwidth & requests, 500 builds/mo | None (global CDN) | 20,000 files, 25 MiB/file | **No** | None | Deploy `frontend/dist` to **GitHub Pages** via `actions/deploy-pages`. |
| **Render Free Web Service** | Public Demo FastAPI API (`DEMO_MODE=true`) | 750 instance-hrs/mo, 512 MB RAM, 0.1 CPU, 5 GB egress/mo, 500 build min/mo | Spins down after 15 min idle (~30–60s wake) | Ephemeral disk (no local persistence) | **No** | None (suspends at limit; never auto-charges without card) | Serve frontend in pure static Client-Side Demo Mode + local Docker Compose for API. |
| **Neon Free PostgreSQL** | Public Demo Postgres | 1 GB/project (20 GB total), 100 CU-hrs/mo, 5 GB egress/mo, 10 branches | Scales to zero after 5 min idle (~0.5–1s wake) | Persistent Postgres + 6h instant restore | **No** | None | `pg_dump` and restore into **Aiven Free PostgreSQL** (1 GB, no card) or local Docker Postgres. |
| **GitHub Actions** | CI/CD | Unlimited on public repos (2,000 min/mo private) | N/A | 500 MB artifacts | **No** | None | Run `make lint && make security-scan && make test` locally or in any Git runner. |

---

## 3. Explicitly Rejected Services & Models

- **Render Free PostgreSQL:** Rejected — deleted 30 days after creation (+14-day grace) unless upgraded.
- **Koyeb:** Rejected — mandatory \$29 card hold introduced Feb 2026.
- **Fly.io:** Rejected — legacy free tier discontinued Oct 2024.
- **Hugging Face Docker/Gradio Spaces:** Rejected — moved behind paid requirements in 2026.
- **Vercel Hobby:** Rejected — non-commercial use restriction.
- **Netlify Free:** Rejected — 300-credit monthly pool can hard-pause site unexpectedly.
- **AWS / GCP / Azure / Oracle Cloud Always Free:** Rejected — all require a credit card on file.
- **Qdrant Cloud Free:** Not required for Public Demo — idle clusters are suspended after 1 week and deleted after 4 weeks.
- **Redis 7.4+/8:** Replaced by **Valkey 8.1** (BSD-3-Clause) to avoid RSALv2/SSPLv1/AGPLv3 licensing friction.
- **Jina Embeddings/Rerankers v2/v3:** Rejected — CC-BY-NC-4.0 non-commercial license.
