# OpsPilot AI — Deployment & Operations Guide

OpsPilot AI supports **three zero-cost deployment modes**, all strictly compliant with [`FREE_TIER_AUDIT.md`](../../FREE_TIER_AUDIT.md) (no paid APIs, no credit cards, no expiring trial databases).

---

## Mode 1: Local Full Mode (Recommended — 100% Offline AI + Full 13-Service Stack)

Runs the complete platform locally: FastAPI backend, React dashboard, PostgreSQL 16, Qdrant, Valkey 8.1, RabbitMQ, Ollama (local open-weight LLM), 5 simulated microservices, Prometheus, and Grafana OSS.

### Prerequisites
- Docker Desktop / Docker Engine with Compose v2
- 16 GB RAM recommended for 7B/8B Q4_K_M models (8 GB RAM works with `qwen2.5:3b-instruct` or deterministic mode)

### Startup Steps
```bash
# 1. Configure secrets locally (never commit .env)
cp .env.example .env
python3 -c "import secrets; print('JWT_SECRET_KEY=' + secrets.token_urlsafe(48)); print('APPROVAL_HMAC_SECRET=' + secrets.token_urlsafe(48))"

# 2. Boot all 13 containers
docker compose up --build -d

# 3. Pull an Apache-2.0 open-weight local LLM into Ollama (optional for live LLM reasoning)
docker compose exec ollama ollama pull qwen2.5:7b-instruct
# CPU-friendly lightweight alternative (~2.1 GB RAM):
# docker compose exec ollama ollama pull qwen2.5:3b-instruct

# 4. Run database migrations and seed initial roles, service topology & demo admin
docker compose exec backend alembic upgrade head
docker compose exec backend python -m backend.database.seed
```

### Local Endpoints
| Service | URL |
| :--- | :--- |
| Enterprise React Dashboard | `http://localhost:3000` |
| Backend API & OpenAPI 3.1 Docs | `http://localhost:8000/docs` |
| Health / Readiness / Prometheus Metrics | `http://localhost:8000/health`, `/ready`, `/metrics` |
| Prometheus UI | `http://localhost:9090` |
| Grafana OSS Dashboard | `http://localhost:3001` |
| Qdrant Vector DB Dashboard | `http://localhost:6333/dashboard` |
| RabbitMQ Management UI | `http://localhost:15672` |
| Simulated Microservices | `http://localhost:8080`–`8084` |

After initial image & model downloads, **disconnecting from the internet has zero impact on core platform operation**.

---

## Mode 2: Public Demo Mode (\$0 Cloud Hosting — Zero Credit Card)

> **Honest Public Demo Policy:** Public Demo Mode runs deterministic sample replays and simulated governance workflows with a persistent UI banner. It **never** pretends a local 7B/8B Ollama model is running on a 512 MB free cloud container.

### 2.1 Static Frontend on Cloudflare Pages (\$0, Unlimited Bandwidth, No Card)
1. Fork or push this repository to GitHub.
2. In **Cloudflare Pages** → **Create application** → **Connect to Git**:
   - **Root directory:** `frontend`
   - **Build command:** `npm ci && npm run build`
   - **Build output directory:** `dist`
   - **Environment variable (optional):** `VITE_API_BASE_URL=https://<your-render-service>.onrender.com`
3. SPA routing is handled automatically by [`frontend/public/_redirects`](../../frontend/public/_redirects).

> Even without deploying the backend API, the Cloudflare Pages frontend works 100% standalone in **Client-Side Public Demo Replay Mode** with interactive dependency graphs, HITL approval simulation, MCP tool explorer, and real measured retrieval & 110-scenario evaluation charts.

### 2.2 Demo API on Render Free Web Service + Neon Free PostgreSQL (\$0, No Card)
1. Create a free project in **Neon** (`1 GB`, `100 CU-hrs/mo`, no expiry, no card) and copy the connection URI formatted for SQLAlchemy asyncpg:
   `postgresql+asyncpg://<user>:<password>@<host>/<db>?ssl=require`
2. In **Render** → **New** → **Blueprint** → select this repo (reads [`render.yaml`](../../render.yaml)):
   - Set `DATABASE_URL` to your Neon asyncpg URI.
   - Set `CORS_ORIGINS` to your Cloudflare Pages URL (e.g., `https://opspilot-ai.pages.dev`).
   - `JWT_SECRET_KEY` and `APPROVAL_HMAC_SECRET` are auto-generated securely by Render.
3. Run one-time schema migration & seed against Neon from your workstation:
   ```bash
   DATABASE_URL="postgresql+asyncpg://..." .venv/bin/alembic upgrade head
   DATABASE_URL="postgresql+asyncpg://..." .venv/bin/python -m backend.database.seed
   ```
4. **Operational Limitations (Transparently Disclosed):**
   - Render Free spins down after 15 minutes of inactivity (~30–60s cold start on first API request).
   - Neon Free scales to zero after 5 minutes of inactivity (~0.5–1s wake).
   - Render Free Web Service memory ceiling is 512 MB; our measured backend RSS is **223.99 MB** (`BENCHMARKS.md`), leaving >280 MB headroom when `DEMO_MODE=true`.

---

## Mode 3: Self-Hosted Mode (Home Server / Existing Linux Machine)

1. Follow Mode 1 (`docker compose up -d`).
2. Place **Caddy** (Apache-2.0, automatic free Let's Encrypt TLS) in front of `frontend:80` and `backend:8000` using [`infrastructure/deployment/Caddyfile`](../../infrastructure/deployment/Caddyfile).
3. Restrict `.env` permissions (`chmod 600 .env`) and configure `TRUSTED_HOSTS` and `CORS_ORIGINS` strictly to your hostname.

---

## Free-Tier Contingency & Replacement Playbooks

| If This Free Tier Changes | Zero-Cost Replacement Procedure |
| :--- | :--- |
| **Cloudflare Pages** changes limits | Deploy `frontend/dist` to **GitHub Pages** using `actions/deploy-pages` (static SPA already has zero server dependency). |
| **Render Free Web Service** changes limits | Frontend automatically falls back to standalone **Client-Side Public Demo Mode**; run backend locally via `docker compose up` or `make run-dev`. |
| **Neon Free PostgreSQL** changes limits | Export via `pg_dump "$NEON_URL" > opspilot.sql` and restore into **Aiven Free PostgreSQL** (`1 GB`, no card) or local Docker PostgreSQL (`pg_restore`). |
| **GitHub Actions** minutes constrained | Execute identical CI pipeline locally via `make lint && make security-scan && make test` and `cd frontend && npm run typecheck && npm run test && npm run build`. |
