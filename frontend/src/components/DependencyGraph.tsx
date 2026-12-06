import { useState } from "react";
import type { DependencyEdge, ServiceNode } from "../types";

interface Props {
  services: ServiceNode[];
  edges: DependencyEdge[];
  highlightedServices?: string[];
}

const NODE_POSITIONS: Record<string, { x: number; y: number }> = {
  "api-gateway": { x: 380, y: 48 },
  "auth-service": { x: 150, y: 165 },
  "payment-service": { x: 380, y: 165 },
  "inventory-service": { x: 610, y: 165 },
  "notification-service": { x: 650, y: 288 },
  "valkey-cache": { x: 120, y: 298 },
  "postgres-primary": { x: 380, y: 298 },
  "rabbitmq-broker": { x: 585, y: 372 },
};

export function DependencyGraph({ services, edges, highlightedServices = [] }: Props) {
  const [selectedName, setSelectedName] = useState<string | null>(
    highlightedServices[0] || "postgres-primary"
  );

  const upstream = selectedName
    ? edges.filter((e) => e.target === selectedName).map((e) => e.source)
    : [];
  const downstream = selectedName
    ? edges.filter((e) => e.source === selectedName).map((e) => e.target)
    : [];

  return (
    <div>
      <div className="table-wrap">
        <svg
          viewBox="0 0 780 420"
          role="img"
          aria-label="Simulated Enterprise Service Dependency Graph"
          style={{
            width: "100%",
            maxWidth: "780px",
            height: "auto",
            background: "#f8fafc",
            border: "1px solid #e2e8f0",
            borderRadius: "8px",
            display: "block",
          }}
        >
          <defs>
            <marker id="arrow" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto">
              <path d="M0,0 L0,6 L7,3 z" fill="#94a3b8" />
            </marker>
            <marker id="arrow-active" markerWidth="8" markerHeight="8" refX="7" refY="3" orient="auto">
              <path d="M0,0 L0,6 L7,3 z" fill="#b91c1c" />
            </marker>
          </defs>

          {/* Tier labels */}
          <text x="16" y="52" fontSize="10" fill="#64748b" fontWeight="600">EDGE</text>
          <text x="16" y="169" fontSize="10" fill="#64748b" fontWeight="600">CORE</text>
          <text x="16" y="302" fontSize="10" fill="#64748b" fontWeight="600">DATA / ASYNC</text>

          {edges.map((edge) => {
            const p1 = NODE_POSITIONS[edge.source];
            const p2 = NODE_POSITIONS[edge.target];
            if (!p1 || !p2) return null;
            const isActive = edge.source === selectedName || edge.target === selectedName;
            return (
              <g key={`${edge.source}-${edge.target}-${edge.dependency_type}`}>
                <line
                  x1={p1.x}
                  y1={p1.y + 18}
                  x2={p2.x}
                  y2={p2.y - 20}
                  stroke={isActive ? "#b91c1c" : "#cbd5e1"}
                  strokeWidth={isActive ? 2.2 : 1.4}
                  markerEnd={isActive ? "url(#arrow-active)" : "url(#arrow)"}
                />
                <text
                  x={(p1.x + p2.x) / 2}
                  y={(p1.y + p2.y) / 2 - 3}
                  fontSize="9.5"
                  fill={isActive ? "#991b1b" : "#64748b"}
                  textAnchor="middle"
                  fontFamily="JetBrains Mono, monospace"
                >
                  {edge.dependency_type}
                </text>
              </g>
            );
          })}

          {services.map((svc) => {
            const pos = NODE_POSITIONS[svc.name];
            if (!pos) return null;
            const degraded = svc.health_status !== "healthy";
            const isSelected = svc.name === selectedName;
            const inBlast = highlightedServices.includes(svc.name);

            const fill = degraded ? "#fef2f2" : "#ffffff";
            const stroke = isSelected
              ? "#1d4ed8"
              : degraded || inBlast
              ? "#b91c1c"
              : "#94a3b8";

            return (
              <g
                key={svc.name}
                transform={`translate(${pos.x - 74}, ${pos.y - 18})`}
                onClick={() => setSelectedName(svc.name)}
                style={{ cursor: "pointer" }}
              >
                <rect
                  width="148"
                  height="38"
                  rx="6"
                  fill={fill}
                  stroke={stroke}
                  strokeWidth={isSelected ? 2.2 : 1.3}
                />
                <circle
                  cx="13"
                  cy="19"
                  r="4.5"
                  fill={degraded ? "#dc2626" : "#059669"}
                />
                <text
                  x="24"
                  y="16"
                  fontSize="11.5"
                  fontWeight="600"
                  fill="#0f172a"
                  fontFamily="IBM Plex Sans, sans-serif"
                >
                  {svc.name}
                </text>
                <text
                  x="24"
                  y="30"
                  fontSize="9.5"
                  fill="#64748b"
                  fontFamily="JetBrains Mono, monospace"
                >
                  {svc.tier} · {svc.health_status}
                </text>
              </g>
            );
          })}
        </svg>
      </div>

      {selectedName && (
        <div className="callout" style={{ marginTop: 12 }}>
          <strong>Selected Service:</strong> <span className="mono">{selectedName}</span>
          {" · "}
          <strong>Upstream Callers (Blast Radius):</strong>{" "}
          <span className="mono">{upstream.length ? upstream.join(", ") : "none (edge)"}</span>
          {" · "}
          <strong>Downstream Dependencies:</strong>{" "}
          <span className="mono">{downstream.length ? downstream.join(", ") : "none (leaf)"}</span>
        </div>
      )}
    </div>
  );
}
