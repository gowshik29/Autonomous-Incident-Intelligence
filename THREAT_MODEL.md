# OpsPilot AI — Security Architecture & Threat Model (`THREAT_MODEL.md`)

**Core Principle:** Deterministic Python code—never an LLM—enforces every authentication, authorization, risk classification, approval verification, and execution boundary. All remediation operates exclusively on an isolated local simulator and never touches real production infrastructure.

---

## 1. Trust Boundaries

1. **Untrusted Data Plane:** Incident reports, alerts, application logs, PDFs/Markdown runbooks, and LLM responses are all treated as **untrusted input** capable of carrying prompt injections, malformed schemas, or hallucinated citations.
2. **Deterministic Control Plane:** `AuthorizationEngine` (`backend/security/policy.py`), `MCPToolGateway` (`backend/mcp/gateway.py`), `ACTION_RISK_REGISTRY` (`backend/mcp/schemas.py`), and `ApprovalService` (`backend/approvals/service.py`) enforce fail-closed policy invariants.
3. **Isolated Simulation Plane:** Simulated microservices run in an isolated Docker network (`opspilot-sim`). Zero shell execution (`run_shell`, `exec_command`, `bash`) or Docker socket mounts exist anywhere in the platform.

---

## 2. Four-Tier Static Risk Taxonomy

| Risk Level | Examples | Policy |
| :--- | :--- | :--- |
| **`LOW`** | Read-only MCP tools (`search_incident_logs`, `get_service_health`, `query_metrics`, `inspect_trace`, `search_runbooks`, `get_service_dependencies`, `verify_service_recovery`). | JWT + RBAC + strict `extra="forbid"` Pydantic schema validation. |
| **`MEDIUM`** | Reversible simulated operations (`restart_sim_service`, `clear_sim_cache`, `toggle_sim_circuit_breaker`, `drain_sim_dlq`, `reset_sim_network_policy`). | Explicit human approval by `sre_approver`/`admin` + single-use cryptographic token + argument SHA-256 verification. |
| **`HIGH`** | Sensitive simulated changes (`scale_db_connection_pool`, `rotate_sim_auth_keys`, `rollback_sim_deployment`, `reroute_gateway_traffic`). | Explicit human approval + **Four-Eyes Rule** (`decided_by != requested_by`) + 10-min TTL + mandatory rollback plan. |
| **`CRITICAL`** | Prohibited actions (`shell_exec`, `drop_database`, `disable_auth`, `delete_audit_logs`, `modify_production_host`) and **any unregistered action**. | Unconditional hard-coded `DENY` (even for `admin`). |

---

## 3. Cryptographic Approval Binding

Every approval token is an HMAC-SHA256 digest computed with a dedicated `APPROVAL_HMAC_SECRET` (validated to be distinct from `JWT_SECRET_KEY` in production):

```text
token = HMAC-SHA256(
  APPROVAL_HMAC_SECRET,
  approval_id | incident_id | action_type | SHA256(canonical_json(arguments)) | nonce | approver_id | expires_at_epoch
)
```

At execution time:
1. `AuthorizationEngine.evaluate_execution` verifies role, state (`approved`), UTC expiry (`now <= expires_at`), exact `action_type`, `idempotency_key`, canonical `args_sha256`, and constant-time HMAC signature (`hmac.compare_digest`).
2. `ApprovalService.execute` executes an atomic compare-and-swap SQL update (`UPDATE approval_requests SET status='consumed' WHERE id=:id AND status='approved'`). If `rowcount != 1`, concurrent replay is rejected with HTTP `409 Conflict`.

---

## 4. STRIDE & OWASP LLM Top 10 Threat Matrix

| ID | Threat | Mitigation Implemented | Automated Test Coverage |
| :--- | :--- | :--- | :--- |
| **T1** | Indirect Prompt Injection (alerts, logs, runbooks) | Static regex detector in Intake, Log Intelligence, Knowledge Retrieval, and Security Governance + strict data/code separation + LLM has no signing keys or execution authority. | `test_prompt_injection_vectors_blocked` |
| **T2** | Approval Replay (sequential & concurrent) | Single-use `nonce`, `idempotency_key`, atomic CAS transition `approved -> consumed`. | `test_approval_replay_sequential_and_concurrent_blocked` |
| **T3** | Argument Tampering & Action Substitution | Canonical sorted-JSON SHA-256 digest bound inside HMAC signature and verified before execution. | `test_argument_tampering_and_action_substitution_rejected` |
| **T4** | Expired Approval Reuse | Server-side UTC timestamp check transitioning stale approvals to `expired`. | `test_expired_approval_rejected_even_with_valid_hmac` |
| **T5** | Four-Eyes Bypass & RBAC Escalation | Live DB role check on every request + `decided_by != requested_by` check for `HIGH`-risk actions. | `test_four_eyes_and_rbac_privilege_escalation_blocked` |
| **T6** | Unauthorized Tool Chaining | Autonomous agents (`is_agent=True`) are hard-blocked from invoking `state_changing` MCP tools. | `test_mcp_gateway_contracts_validation_and_guardrails` |
| **T7** | Secret / PII Leakage | Deterministic regex redaction of Bearer tokens, JWTs, API keys, passwords, and emails at ingestion and log query time. | `test_parsers_redaction_and_chunking_across_formats` |
| **T8** | Audit Log Tampering | SHA-256 hash chain (`prev_hash -> event_hash`) verified via `/api/v1/audit/verify`. | `test_audit_hash_chain_detects_tampering` |
| **T9** | `CRITICAL` / Arbitrary Command Execution | No shell tool exists; static `ACTION_RISK_REGISTRY` fails closed on unknown actions. | `test_critical_actions_unconditionally_blocked_even_for_admin` |
