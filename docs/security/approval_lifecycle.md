# OpsPilot AI — Cryptographic HITL Approval Lifecycle

## State Machine

```mermaid
stateDiagram-v2
    [*] --> pending: MCP request_human_approval
    pending --> approved: POST /approvals/{id}/approve (RBAC + Four-Eyes + HMAC)
    pending --> rejected: POST /approvals/{id}/reject
    pending --> expired: TTL elapsed
    approved --> expired: TTL elapsed before execution
    approved --> consumed: Atomic CAS UPDATE on POST /approvals/{id}/execute
    consumed --> rolled_back: POST /approvals/{id}/rollback (reversible actions)
    rejected --> [*]
    expired --> [*]
    rolled_back --> [*]
```

## Security Properties Verified at Execution Time
1. **Static Risk Verification:** `classify_action_risk` re-validates the action against `ACTION_RISK_REGISTRY`. `CRITICAL` and unregistered actions fail closed unconditionally.
2. **RBAC Re-Verification:** Live DB roles are queried on every request (`sre_approver` or `admin`). Autonomous agents (`is_agent=True`) are blocked at `MCPToolGateway`.
3. **Four-Eyes Separation:** `HIGH` risk actions require `approver.id != request.requested_by`.
4. **Canonical Argument Binding:** Execution arguments are serialized to sorted JSON and SHA-256 hashed; constant-time comparison (`hmac.compare_digest`) rejects any 1-byte mutation or extra field.
5. **Replay Prevention:** An atomic SQL `UPDATE approval_requests SET status='consumed' WHERE id=:id AND status='approved'` ensures at most one concurrent execution succeeds; any duplicate returns HTTP `409 Conflict` (`APPROVAL_REPLAY_DETECTED`).
6. **Hash-Chained Audit Trail:** Every grant, denial, execution, replay block, and rollback appends a SHA-256 hash-chained record verifiable via `GET /api/v1/audit/verify`.
