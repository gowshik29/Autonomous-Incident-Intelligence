import { useState } from "react";
import { CheckCircle2, Lock, RotateCcw, ShieldCheck, Wrench, XCircle } from "lucide-react";
import { severityBadgeClass } from "./OverviewAndIncidents";
import type { ApprovalItem, AuditEventItem, McpToolItem, ToolInvocationItem } from "../types";

interface ApprovalsProps {
  approvals: ApprovalItem[];
  onApprove: (id: string, reason: string) => void;
  onReject: (id: string, reason: string) => void;
  onExecute: (id: string) => void;
  onRollback: (id: string) => void;
}

export function ApprovalsQueuePage({
  approvals,
  onApprove,
  onReject,
  onExecute,
  onRollback,
}: ApprovalsProps) {
  const [statusFilter, setStatusFilter] = useState("all");
  const [reasons, setReasons] = useState<Record<string, string>>({});

  const visible = approvals.filter(
    (a) => statusFilter === "all" || a.status === statusFilter
  );

  return (
    <section className="panel">
      <div className="panel-header">
        <h2 className="panel-title">
          <Lock size={15} /> Cryptographic Human-in-the-Loop Approval Queue
        </h2>
        <select
          aria-label="Filter approvals by status"
          className="select"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
        >
          <option value="all">All States ({approvals.length})</option>
          <option value="pending">Pending</option>
          <option value="approved">Approved (Ready to Execute)</option>
          <option value="consumed">Consumed (Executed)</option>
          <option value="rejected">Rejected</option>
          <option value="rolled_back">Rolled Back</option>
        </select>
      </div>

      <div className="panel-body">
        <div className="callout" style={{ marginBottom: 14 }}>
          <strong>Fail-Closed Binding:</strong> Every approval mints a single-use HMAC-SHA256 token bound to{" "}
          <span className="mono">approval_id + action_type + canonical SHA-256(arguments) + nonce + expiry</span>.
          Autonomous agents are blocked from executing state-changing tools directly.
        </div>

        {visible.length === 0 ? (
          <div className="empty-state">No approval requests match this filter.</div>
        ) : (
          <div className="evidence-list">
            {visible.map((item) => (
              <div key={item.id} className="evidence-row">
                <div className="toolbar" style={{ justifyContent: "space-between", marginBottom: 8 }}>
                  <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                    <span className={severityBadgeClass(item.risk_level)}>{item.risk_level} RISK</span>
                    <strong className="mono">{item.action_type}</strong>
                    {item.requires_four_eyes && (
                      <span className="badge badge-high">Four-Eyes Required</span>
                    )}
                    <span
                      className={
                        item.status === "consumed"
                          ? "badge badge-ok"
                          : item.status === "rejected"
                          ? "badge badge-critical"
                          : "badge badge-neutral"
                      }
                    >
                      {item.status}
                    </span>
                  </div>
                  <span className="mono" style={{ color: "#64748b" }}>
                    {item.id} · incident {item.incident_id}
                  </span>
                </div>

                <div className="mono" style={{ color: "#334155", marginBottom: 6 }}>
                  args_sha256: {item.args_sha256}
                </div>
                <div className="mono" style={{ color: "#475569", marginBottom: 10 }}>
                  canonical_args: {JSON.stringify(item.canonical_args)}
                </div>

                {item.status === "pending" && (
                  <div className="toolbar">
                    <input
                      type="text"
                      className="input"
                      style={{ flex: 1, minWidth: 220 }}
                      placeholder="Enter SRE justification reason..."
                      value={reasons[item.id] ?? ""}
                      onChange={(e) =>
                        setReasons((prev) => ({ ...prev, [item.id]: e.target.value }))
                      }
                    />
                    <button
                      type="button"
                      className="btn btn-success"
                      onClick={() =>
                        onApprove(item.id, reasons[item.id] || "Verified runbook prerequisites and blast radius")
                      }
                    >
                      <CheckCircle2 size={14} /> Approve &amp; Mint HMAC Token
                    </button>
                    <button
                      type="button"
                      className="btn btn-danger"
                      onClick={() =>
                        onReject(item.id, reasons[item.id] || "Rejected during SRE review")
                      }
                    >
                      <XCircle size={14} /> Reject
                    </button>
                  </div>
                )}

                {item.status === "approved" && (
                  <div className="toolbar">
                    <button
                      type="button"
                      className="btn btn-primary"
                      onClick={() => onExecute(item.id)}
                    >
                      Execute Safe Simulation (Consume Single-Use Token)
                    </button>
                    <span className="mono" style={{ color: "#047857" }}>
                      Token ready · idempotency_key={item.idempotency_key}
                    </span>
                  </div>
                )}

                {item.status === "consumed" && (
                  <div className="toolbar">
                    <button
                      type="button"
                      className="btn"
                      onClick={() => onRollback(item.id)}
                    >
                      <RotateCcw size={14} /> Trigger Simulated Rollback
                    </button>
                    <span className="mono" style={{ color: "#64748b" }}>
                      Approved by {item.decided_by || "sre_approver"} · Single-use token consumed
                    </span>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </div>
    </section>
  );
}

interface McpProps {
  tools: McpToolItem[];
  invocations: ToolInvocationItem[];
}

export function McpActivityPage({ tools, invocations }: McpProps) {
  return (
    <>
      <section className="panel">
        <div className="panel-header">
          <h2 className="panel-title">
            <Wrench size={15} /> Controlled MCP Server Tool Registry ({tools.length} Tools · Zero Shell Execution)
          </h2>
        </div>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Tool Name</th>
                <th>Category</th>
                <th>Risk Tier</th>
                <th>Allowed Roles</th>
                <th>Contract Description</th>
              </tr>
            </thead>
            <tbody>
              {tools.map((t) => (
                <tr key={t.name}>
                  <td className="mono">{t.name}</td>
                  <td>
                    <span
                      className={
                        t.category === "state_changing"
                          ? "badge badge-high"
                          : t.category === "advisory_write"
                          ? "badge badge-medium"
                          : "badge badge-ok"
                      }
                    >
                      {t.category}
                    </span>
                  </td>
                  <td>
                    <span className={severityBadgeClass(t.risk_level)}>{t.risk_level}</span>
                  </td>
                  <td className="mono">{t.allowed_roles.join(", ")}</td>
                  <td>{t.description}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <section className="panel">
        <div className="panel-header">
          <h2 className="panel-title">Recorded MCP Tool Invocations</h2>
        </div>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Tool</th>
                <th>Authorized</th>
                <th>Risk</th>
                <th>Latency</th>
                <th>Redacted Arguments</th>
              </tr>
            </thead>
            <tbody>
              {invocations.map((inv) => (
                <tr key={inv.id}>
                  <td className="mono">{inv.tool_name}</td>
                  <td>
                    {inv.authorized ? (
                      <span className="badge badge-ok">allowed</span>
                    ) : (
                      <span className="badge badge-critical">denied</span>
                    )}
                  </td>
                  <td>
                    <span className={severityBadgeClass(inv.risk_level)}>{inv.risk_level}</span>
                  </td>
                  <td className="mono">{inv.latency_ms} ms</td>
                  <td className="mono">{JSON.stringify(inv.arguments)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}

interface AuditProps {
  events: AuditEventItem[];
  verified: { valid: boolean; count: number } | null;
  onVerifyChain: () => void;
}

export function AuditExplorerPage({ events, verified, onVerifyChain }: AuditProps) {
  const [filter, setFilter] = useState("");
  const visible = events.filter(
    (e) =>
      !filter.trim() ||
      e.event_type.toLowerCase().includes(filter.toLowerCase()) ||
      e.actor_id.toLowerCase().includes(filter.toLowerCase())
  );

  return (
    <section className="panel">
      <div className="panel-header">
        <h2 className="panel-title">
          <ShieldCheck size={15} /> Immutable SHA-256 Hash-Chained Audit Trail
        </h2>
        <div className="toolbar">
          <input
            type="search"
            aria-label="Filter audit events"
            className="input"
            placeholder="Filter by event or actor..."
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
          />
          <button type="button" className="btn btn-primary" onClick={onVerifyChain}>
            Verify Cryptographic Chain
          </button>
        </div>
      </div>

      <div className="panel-body">
        {verified && (
          <div className={`callout ${verified.valid ? "callout-ok" : "callout-danger"}`} style={{ marginBottom: 12 }}>
            {verified.valid
              ? `Integrity Verified: 0 hash breaks detected across ${verified.count} chained audit records.`
              : "Integrity Alert: Hash chain tamper detected!"}
          </div>
        )}
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Seq</th>
                <th>Event Type</th>
                <th>Actor (Role)</th>
                <th>Resource</th>
                <th>Outcome</th>
                <th>Hash Link (prev -&gt; event)</th>
              </tr>
            </thead>
            <tbody>
              {visible.map((e) => (
                <tr key={e.event_id}>
                  <td className="mono">#{e.seq_id}</td>
                  <td className="mono">{e.event_type}</td>
                  <td>
                    <span className="mono">{e.actor_id}</span>{" "}
                    <span className="badge badge-neutral">{e.actor_role}</span>
                  </td>
                  <td className="mono">
                    {e.resource_type}:{e.resource_id}
                  </td>
                  <td>
                    <span
                      className={
                        e.outcome === "denied"
                          ? "badge badge-critical"
                          : e.outcome === "executed" || e.outcome === "approved"
                          ? "badge badge-ok"
                          : "badge badge-neutral"
                      }
                    >
                      {e.outcome}
                    </span>
                  </td>
                  <td className="mono" style={{ color: "#64748b" }}>
                    {e.prev_hash.slice(0, 10)}… → {e.event_hash.slice(0, 10)}…
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
