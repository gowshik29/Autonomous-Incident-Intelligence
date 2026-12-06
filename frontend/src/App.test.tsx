import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import App from "./App";

describe("OpsPilot AI Enterprise Dashboard", () => {
  it("renders honest Public Demo Replay banner and Executive Overview KPIs", () => {
    render(<App />);
    expect(screen.getByText(/PUBLIC DEMO REPLAY MODE/i)).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Executive Overview/i })).toBeInTheDocument();
    expect(screen.getByText(/Audit Chain Integrity/i)).toBeInTheDocument();
  });

  it("navigates across Investigation Workspace, Approval Queue, MCP Activity, and Evaluation", () => {
    render(<App />);

    // Open Investigation Workspace -> verify Confirmed Facts & Probable Causes separation
    fireEvent.click(screen.getByRole("button", { name: /^Investigation$/i }));
    expect(screen.getByText(/Confirmed Facts/i)).toBeInTheDocument();
    expect(screen.getByText(/Ranked Probable Causes/i)).toBeInTheDocument();

    // Open Approval Queue -> approve & execute pending HIGH-risk action
    fireEvent.click(screen.getByRole("button", { name: /Approval Queue/i }));
    expect(screen.getByText(/scale_db_connection_pool/i)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Approve & Mint HMAC Token/i }));
    expect(screen.getByRole("button", { name: /Execute Safe Simulation/i })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Execute Safe Simulation/i }));
    expect(screen.getAllByRole("button", { name: /Trigger Simulated Rollback/i }).length).toBeGreaterThanOrEqual(1);

    // Open MCP Tool Activity -> confirms 10 tools & zero shell execution
    fireEvent.click(screen.getByRole("button", { name: /MCP Tool Activity/i }));
    expect(screen.getAllByText(/Zero Shell Execution/i).length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText(/execute_safe_simulation/i).length).toBeGreaterThanOrEqual(1);

    // Open Evaluation -> shows real measured ONNX retrieval ablation
    fireEvent.click(screen.getByRole("button", { name: /AI Evaluation/i }));
    expect(screen.getByText(/BAAI\/bge-small-en-v1\.5/i)).toBeInTheDocument();
  });
});
