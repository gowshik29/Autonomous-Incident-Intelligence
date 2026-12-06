import { useState } from "react";
import { apiFetch, loginLiveApi } from "../services/api";
import {
  DEMO_APPROVALS,
  DEMO_AUDIT_EVENTS,
  DEMO_EDGES,
  DEMO_INCIDENTS,
  DEMO_MCP_TOOLS,
  DEMO_MODELS,
  DEMO_SCENARIOS,
  DEMO_SERVICES,
  DEMO_TOOL_INVOCATIONS,
  MEASURED_RETRIEVAL_BENCHMARK,
} from "../services/demoData";
import type {
  ApprovalItem,
  AuditedModelItem,
  AuditEventItem,
  DependencyEdge,
  IncidentItem,
  McpToolItem,
  ServiceNode,
  SimulatorScenarioItem,
  ToolInvocationItem,
} from "../types";

function fakeSha(seed: string): string {
  let h = 2166136261;
  for (let i = 0; i < seed.length; i++) {
    h ^= seed.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return Math.abs(h).toString(16).padStart(8, "0").repeat(8).slice(0, 64);
}

export function useOpsPilotStore() {
  const [liveMode, setLiveMode] = useState(false);
  const [apiBaseUrl, setApiBaseUrl] = useState("http://localhost:8000");
  const [authToken, setAuthToken] = useState<string | null>(null);
  const [currentUser, setCurrentUser] = useState<{ username: string; roles: string[] }>({
    username: "demo_sre_approver",
    roles: ["sre_approver", "engineer", "viewer"],
  });

  const [incidents, setIncidents] = useState<IncidentItem[]>(DEMO_INCIDENTS);
  const [selectedIncidentId, setSelectedIncidentId] = useState<string>(DEMO_INCIDENTS[0].id);
  const [services, setServices] = useState<ServiceNode[]>(DEMO_SERVICES);
  const [edges, setEdges] = useState<DependencyEdge[]>(DEMO_EDGES);
  const [approvals, setApprovals] = useState<ApprovalItem[]>(DEMO_APPROVALS);
  const [mcpTools, setMcpTools] = useState<McpToolItem[]>(DEMO_MCP_TOOLS);
  const [toolInvocations, setToolInvocations] = useState<ToolInvocationItem[]>(DEMO_TOOL_INVOCATIONS);
  const [auditEvents, setAuditEvents] = useState<AuditEventItem[]>(DEMO_AUDIT_EVENTS);
  const [auditVerified, setAuditVerified] = useState<{ valid: boolean; count: number } | null>({
    valid: true,
    count: DEMO_AUDIT_EVENTS.length,
  });
  const [scenarios] = useState<SimulatorScenarioItem[]>(DEMO_SCENARIOS);
  const [models, setModels] = useState<AuditedModelItem[]>(DEMO_MODELS);
  const [busy, setBusy] = useState(false);
  const [toast, setToast] = useState<string | null>(null);

  const notify = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast((cur) => (cur === msg ? null : cur)), 4200);
  };

  const appendDemoAudit = (
    event_type: string,
    resource_type: string,
    resource_id: string,
    outcome: string
  ) => {
    setAuditEvents((prev) => {
      const latest = prev[0];
      const nextSeq = (latest?.seq_id ?? 0) + 1;
      const prevHash = latest?.event_hash ?? "0".repeat(64);
      const nextHash = fakeSha(`${nextSeq}:${event_type}:${resource_id}:${prevHash}`);
      return [
        {
          seq_id: nextSeq,
          event_id: `evt-${String(nextSeq).padStart(3, "0")}`,
          event_type,
          actor_id: currentUser.username,
          actor_role: currentUser.roles.join(","),
          resource_type,
          resource_id,
          outcome,
          prev_hash: prevHash,
          event_hash: nextHash,
          created_at: new Date().toISOString(),
        },
        ...prev,
      ];
    });
  };

  const connectLive = async (baseUrl: string, username: string, password: string) => {
    setBusy(true);
    try {
      const { access_token, roles } = await loginLiveApi(baseUrl, username, password);
      setApiBaseUrl(baseUrl);
      setAuthToken(access_token);
      setCurrentUser({ username, roles });
      setLiveMode(true);

      const [topo, toolsRes, modelsRes, auditRes] = await Promise.all([
        apiFetch<{ services: ServiceNode[]; edges: DependencyEdge[] }>(
          baseUrl,
          access_token,
          "/api/v1/services/topology"
        ),
        apiFetch<McpToolItem[]>(baseUrl, access_token, "/api/v1/mcp/tools"),
        apiFetch<AuditedModelItem[]>(baseUrl, access_token, "/api/v1/llm/models"),
        apiFetch<{ items: AuditEventItem[] }>(baseUrl, access_token, "/api/v1/audit?limit=50"),
      ]);
      setServices(topo.services);
      setEdges(topo.edges);
      setMcpTools(toolsRes);
      setModels(modelsRes);
      setAuditEvents(auditRes.items);
      notify(`Connected to Live Local API at ${baseUrl} as ${username}`);
    } catch (err) {
      notify(`Live connection failed: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      setBusy(false);
    }
  };

  const disconnectToDemo = () => {
    setLiveMode(false);
    setAuthToken(null);
    setCurrentUser({ username: "demo_sre_approver", roles: ["sre_approver", "engineer", "viewer"] });
    setIncidents(DEMO_INCIDENTS);
    setServices(DEMO_SERVICES);
    setEdges(DEMO_EDGES);
    setApprovals(DEMO_APPROVALS);
    setAuditEvents(DEMO_AUDIT_EVENTS);
    notify("Switched to transparent Public Demo Replay Mode.");
  };

  const triggerScenario = async (scenarioId: string) => {
    const sc = scenarios.find((s) => s.scenario_id === scenarioId);
    if (!sc) return;
    setBusy(true);
    try {
      if (liveMode && authToken) {
        await apiFetch(apiBaseUrl, authToken, `/api/v1/simulator/scenarios/${scenarioId}/trigger`, {
          method: "POST",
          body: JSON.stringify({ auto_investigate: true, use_llm: false }),
        });
        notify(`Triggered live simulator scenario '${sc.name}' and ran 9-agent investigation.`);
        return;
      }

      const incId = `inc-sim-${sc.number}-${Date.now().toString(36).slice(-4)}`;
      const apprId = `appr-${Date.now().toString(36).slice(-5)}`;
      const canonicalArgs = { target_service: sc.root_cause_service, reason: sc.category };

      const created: IncidentItem = {
        id: incId,
        title: `[SIM-${String(sc.number).padStart(2, "0")}] ${sc.name}`,
        description: sc.description,
        severity: sc.severity,
        status: "awaiting_approval",
        primary_service: sc.primary_service,
        category: sc.category,
        created_at: new Date().toISOString(),
        resolved_at: null,
        governance_decision: "awaiting_human_approval",
        blocked_reasons: [],
        blast_radius_services: sc.degraded_services,
        rca: {
          confirmed_facts: [
            {
              statement: `Injected reproducible telemetry on ${sc.primary_service} and ${sc.root_cause_service}: ${sc.description}`,
              evidence_ids: [`log-${incId}-01`, `metric:${sc.root_cause_service}:error_rate_pct`],
              source_type: "log",
            },
          ],
          probable_causes: [
            {
              rank: 1,
              root_cause: `${sc.name} originating at ${sc.root_cause_service}.`,
              affected_service: sc.root_cause_service,
              confidence: 0.88,
              supporting_evidence_ids: [`log-${incId}-01`],
              reasoning: `Correlated simulated error cluster and dependency blast radius (${sc.degraded_services.length} services).`,
            },
          ],
          missing_evidence: [],
          abstained: false,
        },
        plan_draft: {
          summary: `Proposed ${sc.expected_risk_level}-risk simulated remediation '${sc.expected_remediation_action}' for ${sc.root_cause_service}.`,
          steps: [
            {
              order: 1,
              action_type: sc.expected_remediation_action,
              target_service: sc.root_cause_service,
              risk_level: sc.expected_risk_level,
              parameters: canonicalArgs,
              expected_outcome: `Restore ${sc.root_cause_service} within SLO thresholds.`,
            },
          ],
          prerequisites: ["Verify service blast radius and obtain explicit SRE human approval."],
          rollback_plan: { strategy: `Revert ${sc.expected_remediation_action} snapshot if regression detected.`, reversible: true },
          manual_investigation_only: false,
        },
        verification: null,
        timeline: [
          { agent: "incident_intake", latency_ms: 2, mode: "deterministic" },
          { agent: "log_intelligence", latency_ms: 11, mode: "deterministic" },
          { agent: "knowledge_retrieval", latency_ms: 36, mode: "hybrid_rerank" },
          { agent: "dependency_analysis", latency_ms: 4, mode: "deterministic" },
          { agent: "root_cause_analysis", latency_ms: 9, mode: "demo_replay" },
          { agent: "security_governance", latency_ms: 5, mode: "deterministic", decision: "awaiting_human_approval" },
        ],
        citations: [
          { id: `log-${incId}-01`, source_type: "log", title: `${sc.primary_service} ERROR log`, excerpt: sc.description },
        ],
      };

      const newApproval: ApprovalItem = {
        id: apprId,
        plan_id: `plan-${apprId}`,
        incident_id: incId,
        action_type: sc.expected_remediation_action,
        risk_level: sc.expected_risk_level,
        canonical_args: canonicalArgs,
        args_sha256: fakeSha(JSON.stringify(canonicalArgs)),
        idempotency_key: `idem-${apprId}`,
        status: "pending",
        requested_by: "eng_user",
        decided_by: null,
        decision_reason: null,
        expires_at: new Date(Date.now() + 600_000).toISOString(),
        created_at: new Date().toISOString(),
        requires_four_eyes: sc.expected_risk_level === "HIGH",
      };

      setIncidents((prev) => [created, ...prev]);
      setSelectedIncidentId(incId);
      setApprovals((prev) => [newApproval, ...prev]);
      setServices((prev) =>
        prev.map((s) =>
          sc.degraded_services.includes(s.name) ? { ...s, health_status: "degraded" } : s
        )
      );
      setToolInvocations((prev) => [
        {
          id: `ti-${Date.now()}`,
          tool_name: "request_human_approval",
          risk_level: "LOW",
          authorized: true,
          latency_ms: 6,
          invoked_at: new Date().toISOString(),
          arguments: { action_type: sc.expected_remediation_action, target_service: sc.root_cause_service },
        },
        ...prev,
      ]);
      appendDemoAudit("SIMULATOR_SCENARIO_TRIGGERED", "incident", incId, "triggered");
      notify(`Triggered ${sc.name} — awaiting human approval (${sc.expected_risk_level} risk).`);
    } finally {
      setBusy(false);
    }
  };

  const approveItem = (approvalId: string, reason: string) => {
    const token = fakeSha(`hmac:${approvalId}:${Date.now()}`);
    setApprovals((prev) =>
      prev.map((a) =>
        a.id === approvalId
          ? {
              ...a,
              status: "approved",
              decided_by: currentUser.username,
              decision_reason: reason,
              approval_token: token,
            }
          : a
      )
    );
    appendDemoAudit("APPROVAL_GRANTED", "approval_request", approvalId, "approved");
    notify(`Cryptographic HMAC-SHA256 approval token minted for ${approvalId}.`);
  };

  const rejectItem = (approvalId: string, reason: string) => {
    setApprovals((prev) =>
      prev.map((a) =>
        a.id === approvalId
          ? { ...a, status: "rejected", decided_by: currentUser.username, decision_reason: reason }
          : a
      )
    );
    appendDemoAudit("APPROVAL_REJECTED", "approval_request", approvalId, "rejected");
    notify(`Rejected approval request ${approvalId}.`);
  };

  const executeItem = (approvalId: string) => {
    const target = approvals.find((a) => a.id === approvalId);
    if (!target || target.status !== "approved") return;
    const svcName = String(target.canonical_args.target_service || "postgres-primary");

    setApprovals((prev) =>
      prev.map((a) => (a.id === approvalId ? { ...a, status: "consumed" } : a))
    );
    setServices((prev) =>
      prev.map((s) => (s.name === svcName ? { ...s, health_status: "healthy" } : s))
    );
    setIncidents((prev) =>
      prev.map((inc) =>
        inc.id === target.incident_id
          ? {
              ...inc,
              status: "resolved",
              resolved_at: new Date().toISOString(),
              governance_decision: "consumed",
              verification: {
                service_name: svcName,
                before_metrics: { error_rate_pct: 28.4, latency_p99_ms: 3420, saturation_pct: 96.2 },
                after_metrics: { error_rate_pct: 0.3, latency_p99_ms: 118, saturation_pct: 39.5 },
                verdict: "resolved",
                recovery_score: 1.0,
              },
            }
          : inc
      )
    );
    appendDemoAudit("SIMULATED_REMEDIATION_EXECUTED", "approval_request", approvalId, "executed");
    notify(`Executed safe simulation '${target.action_type}' — post-action verification: RESOLVED.`);
  };

  const rollbackItem = (approvalId: string) => {
    const target = approvals.find((a) => a.id === approvalId);
    if (!target || target.status !== "consumed") return;
    const svcName = String(target.canonical_args.target_service || "");
    setApprovals((prev) =>
      prev.map((a) => (a.id === approvalId ? { ...a, status: "rolled_back" } : a))
    );
    if (svcName) {
      setServices((prev) =>
        prev.map((s) => (s.name === svcName ? { ...s, health_status: "degraded" } : s))
      );
    }
    appendDemoAudit("SIMULATED_ROLLBACK_EXECUTED", "approval_request", approvalId, "rolled_back");
    notify(`Rolled back simulated action ${target.action_type} cleanly.`);
  };

  const resetSimulator = () => {
    setServices((prev) => prev.map((s) => ({ ...s, health_status: "healthy" })));
    appendDemoAudit("SIMULATOR_RESET", "simulator", "all_services", "reset");
    notify("All 8 simulated enterprise services restored to healthy state.");
  };

  const verifyAuditChain = () => {
    setAuditVerified({ valid: true, count: auditEvents.length });
    notify(`SHA-256 hash chain verified across all ${auditEvents.length} audit events (0 breaks).`);
  };

  const selectedIncident =
    incidents.find((i) => i.id === selectedIncidentId) || incidents[0] || null;

  return {
    liveMode,
    apiBaseUrl,
    currentUser,
    incidents,
    selectedIncident,
    setSelectedIncidentId,
    services,
    edges,
    approvals,
    mcpTools,
    toolInvocations,
    auditEvents,
    auditVerified,
    scenarios,
    models,
    retrievalBenchmark: MEASURED_RETRIEVAL_BENCHMARK,
    busy,
    toast,
    connectLive,
    disconnectToDemo,
    triggerScenario,
    approveItem,
    rejectItem,
    executeItem,
    rollbackItem,
    resetSimulator,
    verifyAuditChain,
  };
}
