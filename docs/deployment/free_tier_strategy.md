# OpsPilot AI — Zero-Cost Deployment Strategy

OpsPilot AI strictly enforces **\$0 recurring cost** and **zero mandatory credit cards** by separating deployment into three transparent modes:

1. **Local Complete Mode (Primary):** `docker compose up --build` + local Ollama (`qwen2.5:7b-instruct` or `qwen2.5:3b-instruct`). Runs 100% offline after initial image and model weight downloads.
2. **Public Demonstration Mode (Optional Free Cloud):**
   - **Frontend:** Cloudflare Pages (unlimited static bandwidth, 500 builds/mo, no credit card, commercial use allowed). Fallback: GitHub Pages.
   - **Demo Backend:** Render Free Web Service (`DEMO_MODE=true`, 750 instance-hours/mo, 512 MB RAM, 5 GB egress/mo, spins down after 15 min idle, no card). Never claims a local LLM runs in the cloud—displays an explicit Demo Replay banner.
   - **Database:** Neon Free PostgreSQL (1 GB/project, 100 CU-hours/mo, scales to zero after 5 min idle, no card, no expiration). Fallback: Aiven Free PostgreSQL.
3. **Self-Hosted Mode:** Standard `docker-compose.yml` on any user-owned Linux host behind Caddy/Nginx with free Let's Encrypt TLS.

See root `FREE_TIER_AUDIT.md` for full verified limits, rejected services, and migration procedures.
