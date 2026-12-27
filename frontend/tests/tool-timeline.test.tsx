import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render as renderPlain, screen, waitFor } from "@testing-library/react";
import type { ReactElement } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ToolTimeline } from "@/components/agent-panel/tool-timeline";
import { ApiError, fetchCatalogFacets, fetchPaperDetail } from "@/lib/api-client";
import type { TimelineEntry } from "@/stores/agent-session-store";

vi.mock("@/lib/api-client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/api-client")>()),
  fetchCatalogFacets: vi.fn(),
  fetchPaperDetail: vi.fn(),
}));

const TITLES: Record<string, string> = { "2401.00001": "Chains of Thought" };

beforeEach(() => {
  vi.mocked(fetchPaperDetail).mockImplementation(async (id) => {
    if (!(id in TITLES)) throw new ApiError(`/api/papers/${id}`, 404);
    return { arxiv_id: id, title: TITLES[id] } as Awaited<ReturnType<typeof fetchPaperDetail>>;
  });
});

function render(ui: ReactElement) {
  return renderPlain(<QueryClientProvider client={new QueryClient()}>{ui}</QueryClientProvider>);
}

describe("ToolTimeline", () => {
  it("renders tool_call and ui_action entries in order, resolved to ok/error only", () => {
    const entries: TimelineEntry[] = [
      {
        id: 1,
        call: { type: "tool_call", name: "search_corpus", args: { query: "chain of thought" } },
        result: { type: "tool_result_summary", name: "search_corpus", ok: true, error: null },
      },
      {
        id: 2,
        call: {
          type: "ui_action",
          action: "open_paper",
          args: { action: "open_paper", paper_id: "2401.00001" },
        },
        result: null,
      },
    ];
    render(<ToolTimeline entries={entries} />);

    const rows = screen.getAllByRole("listitem");
    expect(rows).toHaveLength(2);
    expect(rows[0]).toHaveTextContent("Searched papers“chain of thought”");
    expect(rows[0]).toHaveTextContent("done");
    // §6c: never a chunk count, score, row, or payload — only the step and ok.
    expect(rows[0]).not.toHaveTextContent(/chunk|score/i);
    expect(rows[1]).toHaveTextContent("Opening paper2401.00001");
    expect(rows[1]).toHaveTextContent("running"); // no paired result yet
  });

  it("names a paper by its title, and one we do not hold by its number", async () => {
    const read = (id: number, paperId: string): TimelineEntry => ({
      id,
      call: { type: "tool_call", name: "read_paper", args: { paper_id: paperId } },
      result: { type: "tool_result_summary", name: "read_paper", ok: true, error: null },
    });
    render(<ToolTimeline entries={[read(1, "2401.00001"), read(2, "9999.99999")]} />);

    expect(await screen.findByText("Chains of Thought")).toBeInTheDocument();
    await waitFor(() =>
      expect(fetchPaperDetail).toHaveBeenCalledWith("9999.99999", expect.anything()),
    );
    expect(screen.queryByText("2401.00001")).not.toBeInTheDocument();
    expect(screen.getByText("9999.99999")).toBeInTheDocument();
  });

  it("renders a failed result's error text", () => {
    const entries: TimelineEntry[] = [
      {
        id: 1,
        call: { type: "tool_call", name: "read_paper", args: { paper_id: "9999.99999" } },
        result: {
          type: "tool_result_summary",
          name: "read_paper",
          ok: false,
          error: "no such paper",
        },
      },
    ];
    render(<ToolTimeline entries={entries} />);
    // A failed step never says it did the thing.
    expect(screen.getByRole("listitem")).toHaveTextContent("Reading paper9999.99999");
    expect(screen.getByRole("listitem")).toHaveTextContent("no such paper");
    expect(screen.getByRole("listitem")).toHaveTextContent("failed");
  });

  it("does not crash on an unrecognized future call shape (forward-compat)", () => {
    const entries = [
      {
        id: 1,
        call: { type: "some_future_event", args: {} } as unknown as TimelineEntry["call"],
        result: null,
      },
    ] satisfies TimelineEntry[];

    expect(() => render(<ToolTimeline entries={entries} />)).not.toThrow();
    expect(screen.getByRole("listitem")).toBeInTheDocument();
  });

  it("names a topic in words, and by its code until the name is known", async () => {
    vi.mocked(fetchCatalogFacets).mockResolvedValue({
      holdings: [],
      categories: [{ value: "cs.RO", papers: 96, name: "Robotics" }],
      months: [],
      total: 96,
      updated: "2026-10-17",
    });
    const entries: TimelineEntry[] = [
      {
        id: 1,
        call: {
          type: "ui_action",
          action: "set_filters",
          args: { action: "set_filters", category: "cs.RO" },
        },
        result: { type: "tool_result_summary", name: "drive_ui", ok: true, error: null },
      },
    ];
    render(<ToolTimeline entries={entries} />);
    expect(screen.getByRole("listitem")).toHaveTextContent("Filtered the listcs.RO");
    expect(await screen.findByText("Robotics")).toBeInTheDocument();
  });

  it("renders nothing for an empty timeline", () => {
    const { container } = render(<ToolTimeline entries={[]} />);
    expect(container).toBeEmptyDOMElement();
  });
});
