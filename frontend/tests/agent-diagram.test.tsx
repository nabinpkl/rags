import { readFileSync } from "node:fs";
import { join } from "node:path";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { AGENT_MODEL, AGENT_TOOLS, AgentDiagram } from "@/components/architecture/agent-diagram";

const CONFIG = readFileSync(join(__dirname, "../../backend/askrag/config.py"), "utf8");

describe("AgentDiagram", () => {
  it("lists every agent tool", () => {
    render(<AgentDiagram />);
    for (const tool of AGENT_TOOLS) expect(screen.getByText(tool)).toBeInTheDocument();
  });

  it("shows the budget gate before the model and the quote caps on the answer", () => {
    render(<AgentDiagram />);
    expect(screen.getByText("Budget gate")).toBeInTheDocument();
    expect(screen.getByText(/quotes ≤ 50 words, ≤ 3 per paper/)).toBeInTheDocument();
  });

  it("names the model the agent runs on", () => {
    // The page once kept naming a model the agent had left behind.
    const configured = CONFIG.match(/agent_model: str = "([^"]+)"/)?.[1];
    expect(AGENT_MODEL.toLowerCase().replace(/[ .]/g, "-")).toBe(configured);
    render(<AgentDiagram />);
    expect(screen.getByRole("img")).toHaveAccessibleName(new RegExp(AGENT_MODEL));
  });
});
