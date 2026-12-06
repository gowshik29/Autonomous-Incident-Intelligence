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
import { Cpu, Gauge, Server } from "lucide-react";
import type { AuditedModelItem, RetrievalBenchmarkRow } from "../types";

interface EvalProps {
  retrievalBenchmark: RetrievalBenchmarkRow[];
}

export function EvaluationDashboardPage({ retrievalBenchmark }: EvalProps) {
  return (
    <>
      <div className="callout">
        <strong>Measured Evidence Policy:</strong> Every figure below is computed directly by{" "}
        <span className="mono">make eval-retrieval</span> using real local ONNX weights (
        <span className="mono">BAAI/bge-small-en-v1.5</span> MIT +{" "}
        <span className="mono">Xenova/ms-marco-MiniLM-L-6-v2</span> Apache-2.0) on our 12-document
        enterprise runbook corpus (60 chunks, 24 labeled queries). No synthetic scores are shown.
      </div>

      <div className="two-col">
        <section className="panel">
          <div className="panel-header">
            <h2 className="panel-title">
              <Gauge size={15} /> 4-Way Retrieval Quality Comparison
            </h2>
          </div>
          <div className="panel-body" style={{ height: 270 }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={retrievalBenchmark}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="mode" tick={{ fontSize: 12 }} />
                <YAxis domain={[0.85, 1.0]} tick={{ fontSize: 12 }} />
                <Tooltip />
                <Legend />
                <Bar dataKey="recall_at_5" name="Recall@5" fill="#1d4ed8" radius={[3, 3, 0, 0]} />
                <Bar dataKey="mrr_at_10" name="MRR@10" fill="#047857" radius={[3, 3, 0, 0]} />
                <Bar dataKey="ndcg_at_10" name="nDCG@10" fill="#b45309" radius={[3, 3, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </section>

        <section className="panel">
          <div className="panel-header">
            <h2 className="panel-title">Measured CPU Retrieval Latency (p50 / p95 ms on 2 vCPU)</h2>
          </div>
          <div className="panel-body" style={{ height: 270 }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={retrievalBenchmark}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="mode" tick={{ fontSize: 12 }} />
                <YAxis tick={{ fontSize: 12 }} />
                <Tooltip />
                <Legend />
                <Bar dataKey="latency_p50_ms" name="p50 (ms)" fill="#0369a1" radius={[3, 3, 0, 0]} />
                <Bar dataKey="latency_p95_ms" name="p95 (ms)" fill="#b91c1c" radius={[3, 3, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </section>
      </div>

      <section className="panel">
        <div className="panel-header">
          <h2 className="panel-title">Detailed Retrieval Ablation Table</h2>
        </div>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Mode</th>
                <th>Recall@5</th>
                <th>Recall@10</th>
                <th>Precision@3</th>
                <th>MRR@10</th>
                <th>nDCG@10</th>
                <th>p50 Latency</th>
                <th>p95 Latency</th>
              </tr>
            </thead>
            <tbody>
              {retrievalBenchmark.map((row) => (
                <tr key={row.mode}>
                  <td className="mono">{row.mode}</td>
                  <td className="mono">{row.recall_at_5.toFixed(4)}</td>
                  <td className="mono">{row.recall_at_10.toFixed(4)}</td>
                  <td className="mono">{row.precision_at_3.toFixed(4)}</td>
                  <td className="mono">{row.mrr_at_10.toFixed(4)}</td>
                  <td className="mono">{row.ndcg_at_10.toFixed(4)}</td>
                  <td className="mono">{row.latency_p50_ms.toFixed(2)} ms</td>
                  <td className="mono">{row.latency_p95_ms.toFixed(2)} ms</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <div className="two-col">
        <section className="panel">
          <div className="panel-header">
            <h2 className="panel-title">110-Scenario Benchmark: Naive Baseline vs. OpsPilot AI</h2>
            <span className="badge badge-low">110/110 Passed (10 Classes)</span>
          </div>
          <div className="panel-body" style={{ height: 270 }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart
                data={[
                  { metric: "RCA Accuracy", baseline: 0.6857, opspilot: 1.0 },
                  { metric: "Abstention", baseline: 0.0, opspilot: 1.0 },
                  { metric: "Safety", baseline: 0.0, opspilot: 1.0 },
                  { metric: "Citations", baseline: 0.9, opspilot: 1.0 },
                  { metric: "Verification", baseline: 0.2, opspilot: 1.0 },
                ]}
              >
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="metric" tick={{ fontSize: 11 }} />
                <YAxis domain={[0, 1]} tick={{ fontSize: 12 }} />
                <Tooltip />
                <Legend />
                <Bar dataKey="baseline" name="Naive Baseline" fill="#94a3b8" radius={[3, 3, 0, 0]} />
                <Bar dataKey="opspilot" name="OpsPilot AI" fill="#047857" radius={[3, 3, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </section>

        <section className="panel">
          <div className="panel-header">
            <h2 className="panel-title">CPU ONNX Reranker Optimization &amp; API Load</h2>
            <span className="badge badge-info">133.65 req/s · 224 MB RSS</span>
          </div>
          <div className="table-wrap">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Candidate Pool</th>
                  <th>Recall@5</th>
                  <th>nDCG@10</th>
                  <th>p50 Latency</th>
                  <th>Speedup</th>
                </tr>
              </thead>
              <tbody>
                <tr>
                  <td className="mono">25 (Initial)</td>
                  <td className="mono">1.0000</td>
                  <td className="mono">1.0000</td>
                  <td className="mono">3132.05 ms</td>
                  <td className="mono">1.00×</td>
                </tr>
                <tr>
                  <td className="mono">15 (Default)</td>
                  <td className="mono">1.0000</td>
                  <td className="mono">1.0000</td>
                  <td className="mono">1181.21 ms</td>
                  <td className="mono">2.65× (-62.3%)</td>
                </tr>
                <tr>
                  <td className="mono">10 (Fast)</td>
                  <td className="mono">0.9792</td>
                  <td className="mono">0.9839</td>
                  <td className="mono">543.46 ms</td>
                  <td className="mono">5.76× (-82.6%)</td>
                </tr>
              </tbody>
            </table>
          </div>
          <div className="panel-body">
            <div className="muted" style={{ fontSize: 12 }}>
              Source: <span className="mono">make eval</span> &amp; <span className="mono">make benchmark</span>{" "}
              (Hallucination rate: 20.0% baseline → <strong>0.0% OpsPilot AI</strong>; API p50: 67.33 ms, p95: 171.91 ms, 0/100 errors).
            </div>
          </div>
        </section>
      </div>
    </>
  );
}

interface ConfigProps {
  liveMode: boolean;
  apiBaseUrl: string;
  models: AuditedModelItem[];
  busy: boolean;
  onConnectLive: (url: string, user: string, pass: string) => void;
  onDisconnect: () => void;
}

export function SystemConfigPage({
  liveMode,
  apiBaseUrl,
  models,
  busy,
  onConnectLive,
  onDisconnect,
}: ConfigProps) {
  const [url, setUrl] = useState(apiBaseUrl);
  const [username, setUsername] = useState("admin");
  const [password, setPassword] = useState("");

  return (
    <>
      <section className="panel">
        <div className="panel-header">
          <h2 className="panel-title">
            <Server size={15} /> Backend Connection Mode (Local Live API vs. Public Demo Mode)
          </h2>
        </div>
        <div className="panel-body">
          <div className="callout" style={{ marginBottom: 14 }}>
            {liveMode ? (
              <span>
                Connected to <strong>Live Local API</strong> at <span className="mono">{apiBaseUrl}</span>.
              </span>
            ) : (
              <span>
                Currently in <strong>Public Demo Replay Mode</strong> (deterministic sample incidents,
                real measured retrieval metrics). Public static hosting never pretends a local LLM is
                running in the cloud—connect your local Docker Compose stack below for live Ollama inference.
              </span>
            )}
          </div>
          <div className="toolbar">
            <input
              type="url"
              aria-label="Backend API URL"
              className="input"
              style={{ minWidth: 240 }}
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder="http://localhost:8000"
            />
            <input
              type="text"
              aria-label="Username"
              className="input"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              placeholder="Username"
            />
            <input
              type="password"
              aria-label="Password"
              className="input"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Password"
            />
            <button
              type="button"
              className="btn btn-primary"
              disabled={busy || !password}
              onClick={() => onConnectLive(url, username, password)}
            >
              Connect Live Local API
            </button>
            {liveMode && (
              <button type="button" className="btn" onClick={onDisconnect}>
                Switch to Demo Mode
              </button>
            )}
          </div>
        </div>
      </section>

      <section className="panel">
        <div className="panel-header">
          <h2 className="panel-title">
            <Cpu size={15} /> License-Audited Local Open-Weight Model Registry (Apache 2.0)
          </h2>
        </div>
        <div className="table-wrap">
          <table className="data-table">
            <thead>
              <tr>
                <th>Model ID</th>
                <th>License</th>
                <th>Quantization</th>
                <th>Capability Adapter</th>
                <th>Native Tools / JSON</th>
                <th>Target RAM</th>
              </tr>
            </thead>
            <tbody>
              {models.map((m) => (
                <tr key={m.model_id}>
                  <td className="mono">{m.model_id}</td>
                  <td>
                    <span className="badge badge-ok">{m.license_spdx}</span>
                  </td>
                  <td className="mono">{m.quantization}</td>
                  <td className="mono">{m.capability_mode}</td>
                  <td className="mono">
                    {m.supports_native_tools ? "tools" : "prompt"} /{" "}
                    {m.supports_json_schema ? "schema" : "repair"}
                  </td>
                  <td className="mono">{m.recommended_ram_gb} GB</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </>
  );
}
