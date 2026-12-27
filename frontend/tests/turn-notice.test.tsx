import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import { TurnNotice } from "@/components/agent-panel/turn-notice";

const LIVE = { kind: "live" } as const;
const IDLE = { kind: "idle" } as const;
const noop = () => {};

describe("TurnNotice", () => {
  it("says a replay is a recording, and why", () => {
    const reason = "The live demo's daily budget is spent. Live chat resumes tomorrow.";
    render(<TurnNotice mode={{ kind: "replay", reason }} status={IDLE} onNewSession={noop} />);
    expect(screen.getByRole("status")).toHaveTextContent(
      `You're watching a recorded question and answer. ${reason} Your question is back in the box below.`,
    );
  });

  it("gives the reason as it came, never blaming the budget for another limit", () => {
    const reason = "You've reached today's usage limit for your network.";
    render(
      <TurnNotice mode={LIVE} status={{ kind: "unanswered", reason }} onNewSession={noop} />,
    );
    expect(screen.getByRole("status")).toHaveTextContent(reason);
    expect(screen.getByRole("status")).toHaveTextContent(/your question is back in the box/i);
    expect(screen.queryByText(/budget/i)).toBeNull();
    expect(screen.queryByRole("button")).toBeNull();
  });

  it("offers a new session only when the session is what ran out", async () => {
    const onNewSession = vi.fn();
    render(
      <TurnNotice
        mode={LIVE}
        status={{ kind: "unanswered", reason: "15-message limit.", sessionOver: true }}
        onNewSession={onNewSession}
      />,
    );
    screen.getByRole("button", { name: "New session" }).click();
    expect(onNewSession).toHaveBeenCalledOnce();
  });

  it("shows nothing while a live turn runs", () => {
    render(<TurnNotice mode={LIVE} status={{ kind: "streaming" }} onNewSession={noop} />);
    expect(screen.getByRole("status")).toBeEmptyDOMElement();
  });
});
