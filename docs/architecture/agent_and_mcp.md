# OpsPilot AI — Multi-Agent LangGraph Orchestration & MCP Architecture

## Deterministic vs. LLM Agent Split
OpsPilot AI explicitly avoids making every agent an LLM call:
- **Deterministic Python Agents (6):** Incident Intake (redaction, normalization, injection pre-screen), Log Intelligence (Drain-style template clustering & anomaly detection), Knowledge Retrieval (Hybrid RAG + reranking), Dependency Analysis (`networkx` blast-radius graph), Security & Governance (static risk classification & HITL approval minting), and Verification (quantitative before/after metric evaluation).
- **LLM-Assisted + Verified Agents (3):** Root Cause Analysis (backed by a deterministic **Citation Verifier** that strips fabricated evidence IDs and triggers at most 1 bounded repair pass), Remediation Planning (static risk tags overlaid from `ACTION_RISK_REGISTRY`), and Final Reporting (with deterministic fallback renderer).

## LangGraph Workflow Controls
- Durable checkpointing (`thread_id = incident_id`).
- Hard `recursion_limit = 12` to prevent infinite agent loops.
- Explicit terminal/pause state `awaiting_human_approval` for `MEDIUM`/`HIGH` actions—autonomous agents can never self-approve or directly execute state-changing tools.

## MCP Server (`backend/mcp/server.py`)
Built on the official **MCP Python SDK (`mcp`, MIT License)**, exposing 10 strictly typed tools routed through `MCPToolGateway`:
- **Read-Only (`LOW`):** `search_incident_logs`, `get_service_health`, `query_metrics`, `inspect_trace`, `search_runbooks`, `get_service_dependencies`, `verify_service_recovery`.
- **Advisory / Governance (`LOW`):** `create_remediation_plan`, `request_human_approval`.
- **State-Changing (`MEDIUM`/`HIGH`):** `execute_safe_simulation` (blocked for autonomous agents; requires human-signed HMAC approval token + single-use nonce + canonical `args_sha256` match).
- **Zero Shell / Arbitrary Execution Tools:** Hard-excluded by design.
