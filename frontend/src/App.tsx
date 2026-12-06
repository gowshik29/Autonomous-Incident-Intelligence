import { useState } from "react";
import {
  Activity,
  AlertCircle,
  BarChart3,
  FileSearch,
  GitBranch,
  LayoutDashboard,
  Lock,
  RotateCcw,
  Settings,
  Shield,
  Wrench,
} from "lucide-react";
import { DependencyGraph } from "./components/DependencyGraph";
import { useOpsPilotStore } from "./hooks/useOpsPilotStore";
import { EvaluationDashboardPage, SystemConfigPage } from "./pages/EvaluationAndConfig";
import { ApprovalsQueuePage, AuditExplorerPage, McpActivityPage } from "./pages/GovernanceAndMcp";
import { InvestigationWorkspace } from "./pages/InvestigationWorkspace";
import { ExecutiveOverviewPage, IncidentsPage } from "./pages/OverviewAndIncidents";
import type { NavSection } from "./types";

const SECTION_META: Record<NavSection, { title: string; subtitle: string }> = {
  overview: {
    title: "Executive Overview",
    subtitle: "Simulated enterprise health, active incidents, cryptographic HITL status, and measured RAG fidelity.",
  },
  incidents: {
    title: "Incident Management Dashboard",
    subtitle: "Search, triage, and trigger any of the 10 reproducible enterprise failure scenarios.",
  },
  workspace: {
    title: "Incident Investigation Workspace",
    subtitle: "Epistemically partitioned RCA, verified source citations, remediation plan, agent timeline, and before/after verification.",
  },
  topology: {
    title: "Service Health & Dependency Graph",
    subtitle: "Interactive upstream/downstream topology across edge, core, async, and datastore tiers.",
  },
  approvals: {
    title: "Human Approval Queue",
    subtitle: "Fail-closed cryptographic approvals bound to canonical SHA-256 arguments and Four-Eyes rules.",
  },
  mcp: {
    title: "MCP Tool Activity & Contracts",
    subtitle: "10 strictly typed tools separated by read-only vs. state-changing policies with zero shell execution.",
  },
  audit: {
    title: "Audit Trail Explorer",
    subtitle: "Append-only SHA-256 hash-chained record of authentication, governance, and simulated execution events.",
  },
  evaluation: {
    title: "AI Evaluation Dashboard",
    subtitle: "Measured 4-way retrieval ablation benchmarks (Dense vs. BM25 vs. Hybrid vs. Hybrid+Rerank) and safety scorecards.",
  },
  config: {
    title: "System Configuration",
    subtitle: "Audited Apache-2.0 open-weight local models, hardware posture, and Live Local API connection.",
  },
};

export function App() {
  const [section, setSection] = useState<NavSection>("overview");
  const store = useOpsPilotStore();

  const pendingApprovalCount = store.approvals.filter((a) => a.status === "pending").length;
  const openIncidentCount = store.incidents.filter((i) => i.status !== "resolved").length;
  const meta = SECTION_META[section];

  const openIncidentWorkspace = (id: string) => {
    store.setSelectedIncidentId(id);
    setSection("workspace");
  };

  return (
    <div className="app-shell">
      <aside className="sidebar" aria-label="Primary Navigation">
        <div className="sidebar-brand">
          <div className="brand-title">
            <Shield size={18} /> OpsPilot AI
          </div>
          <div className="brand-sub">Incident Intelligence · Zero Paid APIs</div>
        </div>

        <nav className="sidebar-nav">
          <div className="nav-group-label">Operations</div>
          <button
            type="button"
            className={`nav-btn ${section === "overview" ? "active" : ""}`}
            onClick={() => setSection("overview")}
          >
            <span className="nav-btn-left">
              <LayoutDashboard size={15} /> Executive Overview
            </span>
          </button>
          <button
            type="button"
            className={`nav-btn ${section === "incidents" ? "active" : ""}`}
            onClick={() => setSection("incidents")}
          >
            <span className="nav-btn-left">
              <AlertCircle size={15} /> Incidents
            </span>
            <span className="nav-count">{openIncidentCount}</span>
          </button>
          <button
            type="button"
            className={`nav-btn ${section === "workspace" ? "active" : ""}`}
            onClick={() => setSection("workspace")}
          >
            <span className="nav-btn-left">
              <FileSearch size={15} /> Investigation
            </span>
          </button>
          <button
            type="button"
            className={`nav-btn ${section === "topology" ? "active" : ""}`}
            onClick={() => setSection("topology")}
          >
            <span className="nav-btn-left">
              <GitBranch size={15} /> Topology &amp; Health
            </span>
          </button>

          <div className="nav-group-label">Governance &amp; MCP</div>
          <button
            type="button"
            className={`nav-btn ${section === "approvals" ? "active" : ""}`}
            onClick={() => setSection("approvals")}
          >
            <span className="nav-btn-left">
              <Lock size={15} /> Approval Queue
            </span>
            <span className={`nav-count ${pendingApprovalCount > 0 ? "alert" : ""}`}>
              {pendingApprovalCount}
            </span>
          </button>
          <button
            type="button"
            className={`nav-btn ${section === "mcp" ? "active" : ""}`}
            onClick={() => setSection("mcp")}
          >
            <span className="nav-btn-left">
              <Wrench size={15} /> MCP Tool Activity
            </span>
          </button>
          <button
            type="button"
            className={`nav-btn ${section === "audit" ? "active" : ""}`}
            onClick={() => setSection("audit")}
          >
            <span className="nav-btn-left">
              <Activity size={15} /> Audit Trail
            </span>
          </button>

          <div className="nav-group-label">Quality &amp; Platform</div>
          <button
            type="button"
            className={`nav-btn ${section === "evaluation" ? "active" : ""}`}
            onClick={() => setSection("evaluation")}
          >
            <span className="nav-btn-left">
              <BarChart3 size={15} /> AI Evaluation
            </span>
          </button>
          <button
            type="button"
            className={`nav-btn ${section === "config" ? "active" : ""}`}
            onClick={() => setSection("config")}
          >
            <span className="nav-btn-left">
              <Settings size={15} /> Configuration
            </span>
          </button>
        </nav>

        <div className="sidebar-footer">
          <div className="mono" style={{ color: "#e2e8f0" }}>
            {store.currentUser.username}
          </div>
          <div>Roles: {store.currentUser.roles.join(", ")}</div>
        </div>
      </aside>

      <div className="main-area">
        <div className={`mode-banner ${store.liveMode ? "live" : ""}`} role="status">
          <div className="mode-banner-left">
            <Shield size={14} />
            {store.liveMode ? (
              <span>
                LIVE LOCAL MODE — Connected to {store.apiBaseUrl} (Isolated Simulator · Local Open-Weight Models)
              </span>
            ) : (
              <span>
                PUBLIC DEMO REPLAY MODE — Deterministic sample incidents &amp; real measured benchmarks. Connect local Docker Compose + Ollama in Configuration for live LLM inference.
              </span>
            )}
          </div>
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => setSection("config")}
          >
            {store.liveMode ? "Connection Settings" : "Connect Local API"}
          </button>
        </div>

        <header className="topbar">
          <div>
            <h1 className="page-title">{meta.title}</h1>
            <p className="page-subtitle">{meta.subtitle}</p>
          </div>
          <div className="toolbar">
            <button type="button" className="btn" onClick={store.resetSimulator}>
              <RotateCcw size={14} /> Reset Simulator
            </button>
          </div>
        </header>

        <main className="content">
          {section === "overview" && (
            <ExecutiveOverviewPage
              incidents={store.incidents}
              services={store.services}
              approvals={store.approvals}
              auditVerified={store.auditVerified}
              retrievalBenchmark={store.retrievalBenchmark}
              onOpenIncident={openIncidentWorkspace}
              onNavigateApprovals={() => setSection("approvals")}
            />
          )}

          {section === "incidents" && (
            <IncidentsPage
              incidents={store.incidents}
              scenarios={store.scenarios}
              busy={store.busy}
              onTriggerScenario={(id) => {
                void store.triggerScenario(id);
                setSection("workspace");
              }}
              onOpenIncident={openIncidentWorkspace}
            />
          )}

          {section === "workspace" && (
            <InvestigationWorkspace
              incidents={store.incidents}
              selectedIncident={store.selectedIncident}
              onSelectIncident={store.setSelectedIncidentId}
              services={store.services}
              edges={store.edges}
              onGoToApprovals={() => setSection("approvals")}
            />
          )}

          {section === "topology" && (
            <section className="panel">
              <div className="panel-header">
                <h2 className="panel-title">Interactive Service Dependency Graph &amp; Blast Radius</h2>
                <button type="button" className="btn btn-sm" onClick={store.resetSimulator}>
                  Restore All Healthy
                </button>
              </div>
              <div className="panel-body">
                <DependencyGraph
                  services={store.services}
                  edges={store.edges}
                  highlightedServices={store.selectedIncident?.blast_radius_services || []}
                />
              </div>
            </section>
          )}

          {section === "approvals" && (
            <ApprovalsQueuePage
              approvals={store.approvals}
              onApprove={store.approveItem}
              onReject={store.rejectItem}
              onExecute={store.executeItem}
              onRollback={store.rollbackItem}
            />
          )}

          {section === "mcp" && (
            <McpActivityPage tools={store.mcpTools} invocations={store.toolInvocations} />
          )}

          {section === "audit" && (
            <AuditExplorerPage
              events={store.auditEvents}
              verified={store.auditVerified}
              onVerifyChain={store.verifyAuditChain}
            />
          )}

          {section === "evaluation" && (
            <EvaluationDashboardPage retrievalBenchmark={store.retrievalBenchmark} />
          )}

          {section === "config" && (
            <SystemConfigPage
              liveMode={store.liveMode}
              apiBaseUrl={store.apiBaseUrl}
              models={store.models}
              busy={store.busy}
              onConnectLive={store.connectLive}
              onDisconnect={store.disconnectToDemo}
            />
          )}
        </main>
      </div>

      {store.toast && (
        <div className="toast-bar" role="alert">
          {store.toast}
        </div>
      )}
    </div>
  );
}

export default App;
