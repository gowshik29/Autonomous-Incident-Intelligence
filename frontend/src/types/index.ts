export type Severity = "low" | "medium" | "high" | "critical";
export type RiskLevel = "LOW" | "MEDIUM" | "HIGH" | "CRITICAL";
export type IncidentStatus =
  | "open"
  | "investigating"
  | "awaiting_approval"
  | "remediating"
  | "resolved"
  | "closed";

export type NavSection =
  | "overview"
  | "incidents"
  | "workspace"
  | "topology"
  | "approvals"
  | "mcp"
  | "audit"
  | "evaluation"
  | "config";

export interface ConfirmedFact {
  statement: string;
  evidence_ids: string[];
  source_type: "log" | "metric" | "trace" | "runbook" | "dependency";
}

export interface RootCauseHypothesis {
  rank: number;
  root_cause: string;
  affected_service: string;
  confidence: number;
  supporting_evidence_ids: string[];
  reasoning: string;
}

export interface RcaOutput {
  confirmed_facts: ConfirmedFact[];
  probable_causes: RootCauseHypothesis[];
  missing_evidence: string[];
  abstained: boolean;
  abstention_reason?: string | null;
}

export interface RemediationStep {
  order: number;
  action_type: string;
  target_service: string;
  risk_level?: RiskLevel;
  parameters: Record<string, unknown>;
  expected_outcome: string;
  runbook_citation_id?: string | null;
}

export interface PlanDraft {
  summary: string;
  steps: RemediationStep[];
  prerequisites: string[];
  rollback_plan: Record<string, unknown>;
  manual_investigation_only: boolean;
}

export interface VerificationResult {
  verification_id?: string;
  service_name: string;
  before_metrics: Record<string, number>;
  after_metrics: Record<string, number>;
  verdict: "resolved" | "partial_recovery" | "failed" | "unverified_no_telemetry";
  recovery_score: number;
}

export interface AgentTimelineEntry {
  agent: string;
  latency_ms: number;
  mode?: string;
  model_name?: string | null;
  prompt_tokens?: number | null;
  completion_tokens?: number | null;
  decision?: string;
  abstained?: boolean;
  details?: string;
}

export interface EvidenceCitation {
  id: string;
  source_type: "log" | "metric" | "trace" | "runbook";
  title: string;
  excerpt: string;
  version?: number;
  score?: number;
}

export interface IncidentItem {
  id: string;
  title: string;
  description: string | null;
  severity: Severity;
  status: IncidentStatus;
  primary_service: string;
  category: string | null;
  created_at: string;
  resolved_at: string | null;
  rca: RcaOutput | null;
  plan_draft: PlanDraft | null;
  governance_decision: string;
  blocked_reasons: string[];
  verification: VerificationResult | null;
  timeline: AgentTimelineEntry[];
  citations: EvidenceCitation[];
  blast_radius_services: string[];
}

export interface ServiceNode {
  id: string;
  name: string;
  tier: "edge" | "core" | "async" | "datastore" | "messaging" | string;
  health_status: "healthy" | "degraded" | "recovering" | string;
  description: string | null;
  service_metadata: Record<string, unknown>;
}

export interface DependencyEdge {
  source: string;
  target: string;
  dependency_type: string;
  criticality: string;
}

export interface ApprovalItem {
  id: string;
  plan_id: string;
  incident_id: string;
  action_type: string;
  risk_level: RiskLevel;
  canonical_args: Record<string, unknown>;
  args_sha256: string;
  idempotency_key: string;
  status: "pending" | "approved" | "consumed" | "rejected" | "expired" | "rolled_back";
  requested_by: string | null;
  decided_by: string | null;
  decision_reason: string | null;
  expires_at: string;
  created_at: string;
  approval_token?: string;
  requires_four_eyes?: boolean;
}

export interface McpToolItem {
  name: string;
  category: "read_only" | "advisory_write" | "state_changing";
  risk_level: RiskLevel;
  allowed_roles: string[];
  description: string;
}

export interface ToolInvocationItem {
  id: string;
  tool_name: string;
  risk_level: RiskLevel;
  authorized: boolean;
  latency_ms: number;
  invoked_at: string;
  arguments: Record<string, unknown>;
}

export interface AuditEventItem {
  seq_id: number;
  event_id: string;
  event_type: string;
  actor_id: string;
  actor_role: string;
  resource_type: string;
  resource_id: string;
  outcome: string;
  prev_hash: string;
  event_hash: string;
  created_at: string;
}

export interface SimulatorScenarioItem {
  scenario_id: string;
  number: number;
  name: string;
  severity: Severity;
  primary_service: string;
  root_cause_service: string;
  category: string;
  description: string;
  degraded_services: string[];
  expected_remediation_action: string;
  expected_risk_level: RiskLevel;
}

export interface RetrievalBenchmarkRow {
  mode: string;
  recall_at_5: number;
  recall_at_10: number;
  precision_at_3: number;
  precision_at_5: number;
  mrr_at_10: number;
  ndcg_at_5: number;
  ndcg_at_10: number;
  latency_p50_ms: number;
  latency_p95_ms: number;
}

export interface AuditedModelItem {
  model_id: string;
  family: string;
  license_spdx: string;
  capability_mode: string;
  supports_native_tools: boolean;
  supports_json_schema: boolean;
  max_context_tokens: number;
  recommended_ram_gb: number;
  quantization: string;
}
