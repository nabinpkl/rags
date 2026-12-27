import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import { TurnNotice } from "@/components/agent-panel/turn-notice";

const LIVE = { kind: "live" } as const;
const IDLE = { kind: "idle" } as const;

describe("TurnNotice", () => {
  it("says a replay is a recording, and why", () => {
    const reason = "The live demo's daily budget is spent. Live chat resumes tomorrow.";
    render(<TurnNotice mode={{ kind: "replay", reason }} status={IDLE} />);
    expect(screen.getByRole("status")).toHaveTextContent(
      `You're watching a recorded session. ${reason}`,
    );
  });

  it("gives the reason as it came, never blaming the budget for another limit", () => {
    const reason = "You've reached today's usage limit for your network.";
    render(<TurnNotice mode={LIVE} status={{ kind: "unanswered", reason }} />);
    expect(screen.getByRole("status")).toHaveTextContent(reason);
    expect(screen.getByRole("status")).toHaveTextContent(/your question is back in the box/i);
    expect(screen.queryByText(/budget/i)).toBeNull();
  });

  it("shows nothing while a live turn runs", () => {
    render(<TurnNotice mode={LIVE} status={{ kind: "streaming" }} />);
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
  });
});
