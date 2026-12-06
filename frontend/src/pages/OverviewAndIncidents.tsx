import { useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { AlertTriangle, CheckCircle2, Play, Search, ShieldAlert } from "lucide-react";
import type {
  ApprovalItem,
  IncidentItem,
  RetrievalBenchmarkRow,
  ServiceNode,
  SimulatorScenarioItem,
} from "../types";

export function severityBadgeClass(sev: string): string {
  const s = sev.toLowerCase();
  if (s === "critical") return "badge badge-critical";
  if (s === "high") return "badge badge-high";
  if (s === "medium") return "badge badge-medium";
  return "badge badge-low";
}

interface OverviewProps {
  incidents: IncidentItem[];
  services: ServiceNode[];
  approvals: ApprovalItem[];
  auditVerified: { valid: boolean; count: number } | null;
  retrievalBenchmark: RetrievalBenchmarkRow[];
  onOpenIncident: (id: string) => void;
  onNavigateApprovals: () => void;
}

export function ExecutiveOverviewPage({
  incidents,
  services,
  approvals,
  auditVerified,
  retrievalBenchmark,
  onOpenIncident,
  onNavigateApprovals,
}: OverviewProps) {
  const activeIncidents = incidents.filter((i) => i.status !== "resolved" && i.status !== "closed");
  const degradedServices = services.filter((s) => s.health_status !== "healthy");
  const pendingApprovals = approvals.filter((a) => a.status === "pending");
  const rerankRow = retrievalBenchmark.find((r) => r.mode === "hybrid_rerank");

  const severityCounts = ["critical", "high", "medium", "low"].map((sev) => ({
    severity: sev.toUpperCase(),
    count: incidents.filter((i) => i.severity === sev).length,
  }));

  return (
    <>
      <div className="kpi-grid">
        <div className="kpi-card">
          <div className="kpi-label">Active Incidents</div>
          <div className="kpi-value">{activeIncidents.length}</div>
          <div className="kpi-meta">{incidents.length} total tracked in workspace</div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Simulated Services Healthy</div>
          <div className="kpi-value">
            {services.length - degradedServices.length}/{services.length}
          </div>
          <div className="kpi-meta">
            {degradedServices.length === 0
              ? "All tiers nominal"
              : `${degradedServices.length} degraded in simulator`}
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Pending HITL Approvals</div>
          <div className="kpi-value">{pendingApprovals.length}</div>
          <div className="kpi-meta">
            <button
              type="button"
              className="btn btn-sm"
              style={{ marginTop: 4 }}
              onClick={onNavigateApprovals}
            >
              Review Approval Queue
            </button>
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Audit Chain Integrity</div>
          <div className="kpi-value" style={{ color: auditVerified?.valid ? "#047857" : "#b91c1c" }}>
            {auditVerified?.valid ? "VALID" : "UNVERIFIED"}
          </div>
          <div className="kpi-meta">
            SHA-256 chain ({auditVerified?.count ?? 0} immutable events)
          </div>
        </div>
        <div className="kpi-card">
          <div className="kpi-label">Hybrid+Rerank MRR@10</div>
          <div className="kpi-value">{rerankRow ? rerankRow.mrr_at_10.toFixed(3) : "—"}</div>
          <div className="kpi-meta">Measured on 24 SRE qrels (ONNX)</div>
        </div>
      </div>

      <div className="two-col">
        <section className="panel">
          <div className="panel-header">
            <h2 className="panel-title">Incident Severity Distribution</h2>
          </div>
          <div className="panel-body" style={{ height: 240 }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={severityCounts}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="severity" tick={{ fontSize: 12 }} />
                <YAxis allowDecimals={false} tick={{ fontSize: 12 }} />
                <Tooltip />
                <Bar dataKey="count" fill="#1d4ed8" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </section>

        <section className="panel">
          <div className="panel-header">
            <h2 className="panel-title">Live Simulated Service Health</h2>
            <span className="mono">{degradedServices.length} degraded</span>
          </div>
          <div className="panel-body">
            <div className="table-wrap">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Service</th>
                    <th>Tier</th>
                    <th>Status</th>
                    <th>SLO p99</th>
                  </tr>
                </thead>
                <tbody>
                  {services.map((svc) => (
                    <tr key={svc.id}>
                      <td className="mono">{svc.name}</td>
                      <td>{svc.tier}</td>
                      <td>
                        {svc.health_status === "healthy" ? (
                          <span className="badge badge-ok">
                            <CheckCircle2 size={12} /> healthy
                          </span>
                        ) : (
                          <span className="badge badge-critical">
                            <AlertTriangle size={12} /> {svc.health_status}
                          </span>
                        )}
                      </td>
                      <td className="mono">
                        {svc.service_metadata.slo_p99_ms
                          ? `${svc.service_metadata.slo_p99_ms} ms`
                          : "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </section>
      </div>

      <section className="panel">
        <div className="panel-header">
          <h2 className="panel-title">Recent Investigated Incidents</h2>
        </div>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Incident</th>
                <th>Severity</th>
                <th>Primary Service</th>
                <th>Governance</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody>
              {incidents.map((inc) => (
                <tr
                  key={inc.id}
                  className="clickable"
                  onClick={() => onOpenIncident(inc.id)}
                >
                  <td>
                    <strong>{inc.title}</strong>
                    <div className="mono" style={{ color: "#64748b", marginTop: 2 }}>
                      {inc.id}
                    </div>
                  </td>
                  <td>
                    <span className={severityBadgeClass(inc.severity)}>{inc.severity}</span>
                  </td>
                  <td className="mono">{inc.primary_service}</td>
                  <td>
                    {inc.governance_decision === "blocked" ? (
                      <span className="badge badge-critical">
                        <ShieldAlert size={12} /> blocked
                      </span>
                    ) : (
                      <span className="badge badge-neutral">{inc.governance_decision}</span>
                    )}
                  </td>
                  <td>
                    <span className={inc.status === "resolved" ? "badge badge-ok" : "badge badge-medium"}>
                      {inc.status}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}

interface IncidentsPageProps {
  incidents: IncidentItem[];
  scenarios: SimulatorScenarioItem[];
  busy: boolean;
  onTriggerScenario: (scenarioId: string) => void;
  onOpenIncident: (id: string) => void;
}

export function IncidentsPage({
  incidents,
  scenarios,
  busy,
  onTriggerScenario,
  onOpenIncident,
}: IncidentsPageProps) {
  const [search, setSearch] = useState("");
  const [sevFilter, setSevFilter] = useState("all");
  const [selectedScenario, setSelectedScenario] = useState(scenarios[0]?.scenario_id || "");

  const filtered = incidents.filter((inc) => {
    const matchesSearch =
      !search.trim() ||
      inc.title.toLowerCase().includes(search.toLowerCase()) ||
      inc.primary_service.toLowerCase().includes(search.toLowerCase());
    const matchesSev = sevFilter === "all" || inc.severity === sevFilter;
    return matchesSearch && matchesSev;
  });

  return (
    <>
      <section className="panel">
        <div className="panel-header">
          <h2 className="panel-title">Trigger Reproducible Simulator Scenario (Isolated Sandbox)</h2>
        </div>
        <div className="panel-body">
          <div className="toolbar">
            <select
              aria-label="Select failure scenario"
              className="select"
              style={{ flex: 1, minWidth: 260 }}
              value={selectedScenario}
              onChange={(e) => setSelectedScenario(e.target.value)}
            >
              {scenarios.map((sc) => (
                <option key={sc.scenario_id} value={sc.scenario_id}>
                  #{String(sc.number).padStart(2, "0")} {sc.name} ({sc.severity.toUpperCase()} · {sc.expected_risk_level} risk)
                </option>
              ))}
            </select>
            <button
              type="button"
              id="trigger-scenario-btn"
              className="btn btn-primary"
              disabled={busy}
              onClick={() => onTriggerScenario(selectedScenario)}
            >
              <Play size={14} /> Inject Fault &amp; Investigate
            </button>
          </div>
        </div>
      </section>

      <section className="panel">
        <div className="panel-header">
          <h2 className="panel-title">Incident Queue ({filtered.length})</h2>
          <div className="toolbar">
            <div style={{ position: "relative", display: "flex", alignItems: "center" }}>
              <Search size={14} style={{ position: "absolute", left: 9, color: "#64748b" }} />
              <input
                type="search"
                aria-label="Search incidents"
                className="input"
                style={{ paddingLeft: 28 }}
                placeholder="Filter by title or service..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
              />
            </div>
            <select
              aria-label="Filter by severity"
              className="select"
              value={sevFilter}
              onChange={(e) => setSevFilter(e.target.value)}
            >
              <option value="all">All Severities</option>
              <option value="critical">Critical</option>
              <option value="high">High</option>
              <option value="medium">Medium</option>
              <option value="low">Low</option>
            </select>
          </div>
        </div>
        {filtered.length === 0 ? (
          <div className="empty-state">No incidents match the current filter criteria.</div>
        ) : (
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Title &amp; Category</th>
                  <th>Severity</th>
                  <th>Primary Service</th>
                  <th>Status</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {filtered.map((inc) => (
                  <tr key={inc.id}>
                    <td>
                      <strong>{inc.title}</strong>
                      <div style={{ color: "#64748b", fontSize: 12, marginTop: 2 }}>
                        {inc.description}
                      </div>
                    </td>
                    <td>
                      <span className={severityBadgeClass(inc.severity)}>{inc.severity}</span>
                    </td>
                    <td className="mono">{inc.primary_service}</td>
                    <td>
                      <span className={inc.status === "resolved" ? "badge badge-ok" : "badge badge-neutral"}>
                        {inc.status}
                      </span>
                    </td>
                    <td>
                      <button
                        type="button"
                        className="btn btn-sm btn-primary"
                        onClick={() => onOpenIncident(inc.id)}
                      >
                        Investigate
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </>
  );
}
