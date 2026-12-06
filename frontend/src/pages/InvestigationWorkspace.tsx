import { useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { AlertOctagon, CheckCircle2, Clock, FileCheck, ShieldAlert } from "lucide-react";
import { DependencyGraph } from "../components/DependencyGraph";
import { severityBadgeClass } from "./OverviewAndIncidents";
import type { DependencyEdge, IncidentItem, ServiceNode } from "../types";

interface Props {
  incidents: IncidentItem[];
  selectedIncident: IncidentItem | null;
  onSelectIncident: (id: string) => void;
  services: ServiceNode[];
  edges: DependencyEdge[];
  onGoToApprovals: () => void;
}

type WorkspaceTab = "rca" | "remediation" | "verification" | "timeline" | "blast";

export function InvestigationWorkspace({
  incidents,
  selectedIncident,
  onSelectIncident,
  services,
  edges,
  onGoToApprovals,
}: Props) {
  const [tab, setTab] = useState<WorkspaceTab>("rca");

  if (!selectedIncident) {
    return <div className="panel empty-state">Select an incident to open the investigation workspace.</div>;
  }

  const rca = selectedIncident.rca;
  const ver = selectedIncident.verification;
  const verChartData = ver
    ? Object.keys(ver.before_metrics).map((metric) => ({
        metric,
        before: ver.before_metrics[metric],
        after: ver.after_metrics[metric] ?? 0,
      }))
    : [];

  return (
    <>
      <section className="panel">
        <div className="panel-body">
          <div className="toolbar" style={{ justifyContent: "space-between" }}>
            <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
              <label htmlFor="workspace-inc-select" style={{ fontWeight: 600, fontSize: 12.5 }}>
                Active Incident:
              </label>
              <select
                id="workspace-inc-select"
                className="select"
                value={selectedIncident.id}
                onChange={(e) => onSelectIncident(e.target.value)}
              >
                {incidents.map((inc) => (
                  <option key={inc.id} value={inc.id}>
                    {inc.title} ({inc.status})
                  </option>
                ))}
              </select>
              <span className={severityBadgeClass(selectedIncident.severity)}>
                {selectedIncident.severity}
              </span>
              <span className="badge badge-neutral mono">{selectedIncident.primary_service}</span>
            </div>
            {selectedIncident.governance_decision === "awaiting_human_approval" && (
              <button type="button" className="btn btn-primary" onClick={onGoToApprovals}>
                Review Pending Human Approval
              </button>
            )}
          </div>
          {selectedIncident.description && (
            <p style={{ margin: "10px 0 0", color: "#475569", fontSize: 13 }}>
              {selectedIncident.description}
            </p>
          )}
        </div>

        <div className="tabs" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "rca"}
            className={`tab-btn ${tab === "rca" ? "active" : ""}`}
            onClick={() => setTab("rca")}
          >
            Root-Cause Analysis &amp; Citations
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "remediation"}
            className={`tab-btn ${tab === "remediation" ? "active" : ""}`}
            onClick={() => setTab("remediation")}
          >
            Remediation Plan
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "verification"}
            className={`tab-btn ${tab === "verification" ? "active" : ""}`}
            onClick={() => setTab("verification")}
          >
            Before &amp; After Verification
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "timeline"}
            className={`tab-btn ${tab === "timeline" ? "active" : ""}`}
            onClick={() => setTab("timeline")}
          >
            Agent Execution Timeline
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "blast"}
            className={`tab-btn ${tab === "blast" ? "active" : ""}`}
            onClick={() => setTab("blast")}
          >
            Blast Radius Graph
          </button>
        </div>

        <div className="panel-body">
          {selectedIncident.blocked_reasons.length > 0 && (
            <div className="callout callout-danger" style={{ marginBottom: 14 }}>
              <strong>
                <ShieldAlert size={14} style={{ verticalAlign: "middle" }} /> Security Policy Block:
              </strong>{" "}
              {selectedIncident.blocked_reasons.join(" · ")}
            </div>
          )}

          {tab === "rca" && (
            <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
              {rca?.abstained && (
                <div className="callout callout-warn">
                  <strong>
                    <AlertOctagon size={14} style={{ verticalAlign: "middle" }} /> Honest Abstention:
                  </strong>{" "}
                  {rca.abstention_reason ||
                    "Telemetry evidence is insufficient to confirm a root cause."}
                </div>
              )}

              <div>
                <h3 style={{ margin: "0 0 8px", fontSize: 13.5 }}>
                  1. Confirmed Facts (Strictly Backed by Verified Evidence IDs)
                </h3>
                {rca && rca.confirmed_facts.length > 0 ? (
                  <div className="evidence-list">
                    {rca.confirmed_facts.map((fact, i) => (
                      <div key={i} className="evidence-row">
                        <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 4 }}>
                          <span className="badge badge-ok">{fact.source_type}</span>
                          <span className="mono" style={{ color: "#64748b" }}>
                            Citations: {fact.evidence_ids.join(", ")}
                          </span>
                        </div>
                        <div>{fact.statement}</div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="callout">No confirmed telemetry facts recorded for this incident.</div>
                )}
              </div>

              <div>
                <h3 style={{ margin: "0 0 8px", fontSize: 13.5 }}>
                  2. Ranked Probable Causes (Calibrated Confidence)
                </h3>
                {rca && rca.probable_causes.length > 0 ? (
                  <div className="evidence-list">
                    {rca.probable_causes.map((hyp) => (
                      <div key={hyp.rank} className="evidence-row">
                        <div
                          className="toolbar"
                          style={{ justifyContent: "space-between", marginBottom: 6 }}
                        >
                          <div>
                            <span className="badge badge-low">Rank #{hyp.rank}</span>{" "}
                            <strong style={{ marginLeft: 4 }}>{hyp.root_cause}</strong>
                          </div>
                          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                            <div className="confidence-track">
                              <div
                                className="confidence-fill"
                                style={{ width: `${Math.round(hyp.confidence * 100)}%` }}
                              />
                            </div>
                            <span className="mono">{Math.round(hyp.confidence * 100)}%</span>
                          </div>
                        </div>
                        <div style={{ color: "#475569", fontSize: 12.5 }}>{hyp.reasoning}</div>
                        <div className="mono" style={{ color: "#64748b", marginTop: 6 }}>
                          Affected: {hyp.affected_service} · Evidence: {hyp.supporting_evidence_ids.join(", ") || "none"}
                        </div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="callout">No probable causes asserted (abstained).</div>
                )}
              </div>

              <div>
                <h3 style={{ margin: "0 0 8px", fontSize: 13.5 }}>
                  3. Missing Evidence &amp; Source Citations
                </h3>
                {rca && rca.missing_evidence.length > 0 && (
                  <div className="callout callout-warn" style={{ marginBottom: 10 }}>
                    <strong>Identified Telemetry Gaps:</strong>
                    <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
                      {rca.missing_evidence.map((m, idx) => (
                        <li key={idx}>{m}</li>
                      ))}
                    </ul>
                  </div>
                )}
                {selectedIncident.citations.length > 0 ? (
                  <div className="evidence-list">
                    {selectedIncident.citations.map((cit) => (
                      <div key={cit.id} className="evidence-row">
                        <div className="toolbar" style={{ justifyContent: "space-between", marginBottom: 4 }}>
                          <strong>
                            <FileCheck size={13} style={{ verticalAlign: "middle" }} /> {cit.title}
                          </strong>
                          <span className="mono" style={{ color: "#64748b" }}>
                            {cit.id}
                            {cit.version ? ` · v${cit.version}` : ""}
                            {cit.score ? ` · score ${cit.score}` : ""}
                          </span>
                        </div>
                        <div className="mono" style={{ color: "#334155", whiteSpace: "pre-wrap" }}>
                          {cit.excerpt}
                        </div>
                      </div>
                    ))}
                  </div>
                ) : (
                  <div className="empty-state">No source citations attached.</div>
                )}
              </div>
            </div>
          )}

          {tab === "remediation" && (
            <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
              <div className="callout">{selectedIncident.plan_draft?.summary || "No remediation plan drafted."}</div>
              {selectedIncident.plan_draft && selectedIncident.plan_draft.steps.length > 0 ? (
                <div className="table-wrap">
                  <table className="data-table">
                    <thead>
                      <tr>
                        <th>Step</th>
                        <th>Allowlisted Action</th>
                        <th>Target Service</th>
                        <th>Static Risk</th>
                        <th>Expected Outcome</th>
                      </tr>
                    </thead>
                    <tbody>
                      {selectedIncident.plan_draft.steps.map((step) => (
                        <tr key={step.order}>
                          <td className="mono">#{step.order}</td>
                          <td className="mono">{step.action_type}</td>
                          <td className="mono">{step.target_service}</td>
                          <td>
                            <span className={severityBadgeClass(step.risk_level || "medium")}>
                              {step.risk_level || "MEDIUM"}
                            </span>
                          </td>
                          <td>{step.expected_outcome}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <div className="empty-state">Manual investigation only — no automated steps proposed.</div>
              )}

              {selectedIncident.plan_draft?.prerequisites.length ? (
                <div className="callout">
                  <strong>Prerequisites:</strong>
                  <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
                    {selectedIncident.plan_draft.prerequisites.map((p, idx) => (
                      <li key={idx}>{p}</li>
                    ))}
                  </ul>
                </div>
              ) : null}

              {selectedIncident.plan_draft?.rollback_plan?.strategy ? (
                <div className="callout callout-warn">
                  <strong>Rollback Procedure:</strong>{" "}
                  {String(selectedIncident.plan_draft.rollback_plan.strategy)}
                </div>
              ) : null}
            </div>
          )}

          {tab === "verification" && (
            <div>
              {ver ? (
                <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
                  <div
                    className={`callout ${
                      ver.verdict === "resolved"
                        ? "callout-ok"
                        : ver.verdict === "partial_recovery"
                        ? "callout-warn"
                        : "callout-danger"
                    }`}
                  >
                    <CheckCircle2 size={14} style={{ verticalAlign: "middle" }} />{" "}
                    <strong>Verification Verdict:</strong>{" "}
                    <span className="mono">{ver.verdict.toUpperCase()}</span> · Recovery Score:{" "}
                    <span className="mono">{(ver.recovery_score * 100).toFixed(0)}%</span> on{" "}
                    <span className="mono">{ver.service_name}</span>
                  </div>
                  <div style={{ height: 260 }}>
                    <ResponsiveContainer width="100%" height="100%">
                      <BarChart data={verChartData}>
                        <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                        <XAxis dataKey="metric" tick={{ fontSize: 12 }} />
                        <YAxis tick={{ fontSize: 12 }} />
                        <Tooltip />
                        <Legend />
                        <Bar dataKey="before" name="Before Remediation" fill="#b91c1c" radius={[4, 4, 0, 0]} />
                        <Bar dataKey="after" name="After Remediation" fill="#047857" radius={[4, 4, 0, 0]} />
                      </BarChart>
                    </ResponsiveContainer>
                  </div>
                </div>
              ) : (
                <div className="empty-state">
                  No post-remediation verification run yet. Approve and execute a pending remediation in the Human Approval Queue to measure before/after metrics.
                </div>
              )}
            </div>
          )}

          {tab === "timeline" && (
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Agent Node</th>
                    <th>Execution Mode</th>
                    <th>Latency</th>
                    <th>Model / Tokens</th>
                    <th>Outcome / Notes</th>
                  </tr>
                </thead>
                <tbody>
                  {selectedIncident.timeline.map((step, idx) => (
                    <tr key={`${step.agent}-${idx}`}>
                      <td className="mono">{idx + 1}</td>
                      <td className="mono">{step.agent}</td>
                      <td>
                        <span className="badge badge-neutral">{step.mode || "deterministic"}</span>
                      </td>
                      <td className="mono">
                        <Clock size={11} style={{ verticalAlign: "middle" }} /> {step.latency_ms} ms
                      </td>
                      <td className="mono">
                        {step.model_name
                          ? `${step.model_name}${step.prompt_tokens ? ` (${step.prompt_tokens}/${step.completion_tokens} tok)` : ""}`
                          : "deterministic Python"}
                      </td>
                      <td>{step.details || step.decision || "completed"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {tab === "blast" && (
            <DependencyGraph
              services={services}
              edges={edges}
              highlightedServices={selectedIncident.blast_radius_services}
            />
          )}
        </div>
      </section>
    </>
  );
}
