// The empty panel is the first thing a new visitor sees of the agent, and a
// blank composer is a blank page. The starters have one hard rule: they fill
// the composer and never submit — a turn costs money against the D11 caps,
// so spending one must always be the visitor's own keypress.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { ChatPanel } from "@/components/agent-panel/chat-panel";
import { useAgentSessionStore } from "@/stores/agent-session-store";

const ask = vi.fn();
vi.mock("@/hooks/use-agent-stream", () => ({
  useAgentStream: () => ({ ask }),
}));

beforeEach(() => {
  useAgentSessionStore.getState().reset();
  ask.mockReset();
});

describe("ChatPanel", () => {
  it("states how far unscoped answers can reach, with the count when it is known", () => {
    const { rerender } = render(<ChatPanel paperCount={811} />);
    expect(screen.getByText(/I read these 811 papers and no others/)).toBeInTheDocument();

    rerender(<ChatPanel />);
    expect(screen.getByText(/I read the papers listed here and no others/)).toBeInTheDocument();
  });

  it("offers a close control only where the panel can be put away", () => {
    const onClose = vi.fn();
    const { rerender } = render(<ChatPanel />);
    expect(screen.queryByRole("button", { name: /close agent panel/i })).not.toBeInTheDocument();

    rerender(<ChatPanel onClose={onClose} />);
    fireEvent.click(screen.getByRole("button", { name: /close agent panel/i }));
    expect(onClose).toHaveBeenCalledOnce();
  });

  it("offers example questions on first run", () => {
    render(<ChatPanel />);
    const list = screen.getByRole("list", { name: /try asking/i });
    expect(within(list).getAllByRole("button").length).toBeGreaterThanOrEqual(2);
  });

  it("fills the composer from an example and focuses it, without spending a turn", () => {
    render(<ChatPanel />);
    const [first] = within(screen.getByRole("list", { name: /try asking/i })).getAllByRole(
      "button",
    );
    fireEvent.click(first);

    const input = screen.getByRole("textbox", { name: /question for the agent/i });
    expect(input).toHaveValue(first.textContent);
    expect(input).toHaveFocus();
    expect(ask).not.toHaveBeenCalled();
    // The filled composer is submittable — the Ask button is no longer inert.
    expect(screen.getByRole("button", { name: /^ask$/i })).toBeEnabled();
  });

  it("submits the filled example only on the visitor's own submit", () => {
    render(<ChatPanel />);
    const [first] = within(screen.getByRole("list", { name: /try asking/i })).getAllByRole(
      "button",
    );
    fireEvent.click(first);
    fireEvent.submit(screen.getByRole("textbox", { name: /question for the agent/i }));
    expect(ask).toHaveBeenCalledWith(first.textContent, undefined); // unscoped: no landing claim
  });
});

describe("ChatPanel unretrieved answers", () => {
  it("says when no paper text was retrieved for an answer", () => {
    const { startTurn, applyEvent } = useAgentSessionStore.getState();
    startTurn("what is attention?");
    applyEvent({ type: "text", text: "Attention weighs tokens by relevance." });
    applyEvent({
      type: "done",
      stop_reason: "end_turn",
      run_id: "r1",
      retrieved: false,
      citations: [],
    });
    render(<ChatPanel />);
    expect(screen.getByText("No paper text was retrieved for this answer.")).toBeInTheDocument();
  });

  it("stays silent when the turn read the corpus", () => {
    const { startTurn, applyEvent } = useAgentSessionStore.getState();
    startTurn("what is attention?");
    applyEvent({ type: "text", text: "Per 1706.03762, attention weighs tokens." });
    applyEvent({
      type: "done",
      stop_reason: "end_turn",
      run_id: "r1",
      retrieved: true,
      citations: [],
    });
    render(<ChatPanel />);
    expect(screen.queryByText("No paper text was retrieved for this answer.")).toBeNull();
  });
});

describe("ChatPanel paper links", () => {
  function answerNaming(paperId: string) {
    const { startTurn, applyEvent } = useAgentSessionStore.getState();
    startTurn("which paper?");
    applyEvent({ type: "text", text: `Read ${paperId}.` });
    applyEvent({
      type: "done",
      stop_reason: "end_turn",
      run_id: "r1",
      retrieved: true,
      citations: [{ paper_id: paperId, chunk_ids: ["c1"] }],
    });
  }

  it("follow the page's own reader when it has one", () => {
    answerNaming("2608.13524");
    render(<ChatPanel paperLink={{ href: (id) => `/demo?month=2608&paper=${id}` }} />);
    expect(screen.getByRole("link", { name: "2608.13524" })).toHaveAttribute(
      "href",
      "/demo?month=2608&paper=2608.13524",
    );
  });

  it("open the demo's reader in a new tab from a page without one, keeping the chat", () => {
    answerNaming("2608.13524");
    render(<ChatPanel />);
    const link = screen.getByRole("link", { name: "2608.13524" });
    expect(link).toHaveAttribute("href", "/demo?paper=2608.13524");
    expect(link).toHaveAttribute("target", "_blank");
  });
});

describe("ChatPanel before the first question", () => {
  it("says what is saved and who processes it", () => {
    render(<ChatPanel />);
    expect(screen.getByText(/questions and answers are saved/i)).toHaveTextContent(
      /Anthropic and OpenRouter process them/,
    );
  });
});

describe("ChatPanel after a turn with no answer", () => {
  it("puts the question back in the composer, ready to send again", () => {
    render(<ChatPanel />);
    act(() => {
      useAgentSessionStore.getState().startTurn("what is attention?");
      useAgentSessionStore.getState().failTurn("The live demo is answering other questions.");
    });
    expect(screen.getByRole("textbox", { name: /question for the agent/i })).toHaveValue(
      "what is attention?",
    );
    expect(screen.getByRole("button", { name: /^ask$/i })).toBeEnabled();
    expect(screen.getByText(/answering other questions/)).toBeInTheDocument();
  });

  it("starts over from the session limit with the question kept and focused", () => {
    render(<ChatPanel />);
    act(() => {
      useAgentSessionStore.getState().startTurn("one too many");
      useAgentSessionStore.getState().failTurn("This session reached its limit.", true);
    });
    act(() => screen.getByRole("button", { name: "New session" }).click());
    const composer = screen.getByRole("textbox", { name: /question for the agent/i });
    expect(composer).toHaveValue("one too many");
    expect(composer).toHaveFocus();
    expect(screen.queryByText(/reached its limit/)).toBeNull();
  });

  it("marks a recorded turn, so it never reads as the visitor's own question", () => {
    render(<ChatPanel />);
    act(() => {
      useAgentSessionStore.getState().startTurn("mine");
      useAgentSessionStore.getState().setReplay("The budget is spent.", "what is attention?");
    });
    expect(screen.getByText("Recorded question")).toBeInTheDocument();
    expect(screen.getByText("what is attention?")).toBeInTheDocument();
  });
});
