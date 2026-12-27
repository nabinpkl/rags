// The empty panel is the first thing a new visitor sees of the agent, and a
// blank composer is a blank page. The starters have one hard rule: they fill
// the composer and never submit — a turn costs money against the D11 caps,
// so spending one must always be the visitor's own keypress.
import { beforeEach, describe, expect, it, vi } from "vitest";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render as renderPlain, screen, within } from "@testing-library/react";
import type { ReactElement, ReactNode } from "react";
import { ChatPanel } from "@/components/agent-panel/chat-panel";
import { ApiError } from "@/lib/api-client";
import { useAgentSessionStore } from "@/stores/agent-session-store";

const ask = vi.fn();
vi.mock("@/hooks/use-agent-stream", () => ({
  useAgentStream: () => ({ ask }),
}));

vi.mock("@/lib/api-client", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api-client")>();
  return {
    ...real,
    fetchPaperDetail: vi.fn(async (id: string) => {
      throw new ApiError(`/api/papers/${id}`, 404);
    }),
  };
});

function render(ui: ReactElement) {
  const client = new QueryClient();
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  );
  return renderPlain(ui, { wrapper });
}

beforeEach(() => {
  useAgentSessionStore.getState().reset();
  ask.mockReset();
});

describe("ChatPanel", () => {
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

describe("ChatPanel disclaimer", () => {
  const disclaimer = "AI can make mistakes. Do not enter personal details.";

  it("stays with the question box, before and after an answer", () => {
    render(<ChatPanel />);
    const box = screen.getByRole("textbox", { name: /question for the agent/i });
    expect(box).toHaveAccessibleDescription(disclaimer);

    act(() => {
      const { startTurn, applyEvent } = useAgentSessionStore.getState();
      startTurn("what is attention?");
      applyEvent({ type: "text", text: "Attention weighs tokens by relevance." });
    });
    expect(screen.getByText("Attention weighs tokens by relevance.")).toBeInTheDocument();
    expect(box).toHaveAccessibleDescription(disclaimer);
  });
});

describe("ChatPanel about one paper's citations", () => {
  it("names the papers its answers come from", () => {
    render(
      <ChatPanel
        scope={{ foundationId: "1706.03762", label: "the papers that cite it", starters: [] }}
      />,
    );
    expect(screen.getByText("Answers come from the papers that cite it.")).toBeInTheDocument();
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
