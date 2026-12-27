// The citation-verification set is the anti-hallucination guard
// (DECISIONS.md 2026-07-08) — the security-relevant behavior of this store,
// tested here directly rather than only indirectly through a component.
import { beforeEach, describe, expect, it } from "vitest";
import { useAgentSessionStore } from "@/stores/agent-session-store";
import type { SseEvent } from "@/lib/sse";

beforeEach(() => {
  useAgentSessionStore.getState().reset();
});

describe("agent-session-store — citation verification", () => {
  it("verifies a paper id read via read_paper only after an ok=true result", () => {
    const { startTurn, applyEvent } = useAgentSessionStore.getState();
    startTurn("what does this paper say?");

    expect(useAgentSessionStore.getState().verifiedPaperIds.has("2401.00001")).toBe(false);

    applyEvent({ type: "tool_call", name: "read_paper", args: { paper_id: "2401.00001" } });
    expect(useAgentSessionStore.getState().verifiedPaperIds.has("2401.00001")).toBe(false);

    applyEvent({ type: "tool_result_summary", name: "read_paper", ok: true, error: null });
    expect(useAgentSessionStore.getState().verifiedPaperIds.has("2401.00001")).toBe(true);
  });

  it("does NOT verify a paper id whose tool call failed", () => {
    const { startTurn, applyEvent } = useAgentSessionStore.getState();
    startTurn("q");

    applyEvent({ type: "tool_call", name: "read_paper", args: { paper_id: "9999.99999" } });
    applyEvent({
      type: "tool_result_summary",
      name: "read_paper",
      ok: false,
      error: "no such paper",
    });

    expect(useAgentSessionStore.getState().verifiedPaperIds.has("9999.99999")).toBe(false);
  });

  it("verifies a ui_action(open_paper)'s target, matching its paired result by 'drive_ui' (not 'open_paper')", () => {
    const { startTurn, applyEvent } = useAgentSessionStore.getState();
    startTurn("open that one");

    applyEvent({
      type: "ui_action",
      action: "open_paper",
      args: { action: "open_paper", paper_id: "1409.7842" },
    });
    applyEvent({ type: "tool_result_summary", name: "drive_ui", ok: true, error: null });

    expect(useAgentSessionStore.getState().verifiedPaperIds.has("1409.7842")).toBe(true);
  });

  it("verifies the papers a search found once the server lists them, and only those", () => {
    const { startTurn, applyEvent } = useAgentSessionStore.getState();
    startTurn("which papers do this?");
    applyEvent({ type: "tool_call", name: "search_corpus", args: { query: "decoding" } });
    applyEvent({ type: "tool_result_summary", name: "search_corpus", ok: true, error: null });
    applyEvent({ type: "text", text: "DARTree (2608.13524), unlike 2401.99999." });
    applyEvent({
      type: "done",
      stop_reason: "end_turn",
      run_id: "r1",
      retrieved: true,
      citations: [{ paper_id: "2608.13524", chunk_ids: ["c1"] }],
    });

    expect([...useAgentSessionStore.getState().verifiedPaperIds]).toEqual(["2608.13524"]);
  });

  it("keeps an earlier question's papers verified when a later one names them", () => {
    const { startTurn, applyEvent } = useAgentSessionStore.getState();
    const done = { type: "done", stop_reason: "end_turn", run_id: "r", retrieved: true } as const;
    startTurn("first");
    applyEvent({ ...done, citations: [{ paper_id: "2608.13524", chunk_ids: ["c1"] }] });
    startTurn("and which of those is fastest?");
    applyEvent({ ...done, citations: [] });

    expect(useAgentSessionStore.getState().verifiedPaperIds.has("2608.13524")).toBe(true);
  });

  it("does not verify a search's papers before the server has listed them", () => {
    const { startTurn, applyEvent } = useAgentSessionStore.getState();
    startTurn("q");

    applyEvent({ type: "tool_call", name: "search_corpus", args: { query: "chain of thought" } });
    applyEvent({ type: "tool_result_summary", name: "search_corpus", ok: true, error: null });

    expect(useAgentSessionStore.getState().verifiedPaperIds.size).toBe(0);
  });
});

describe("agent-session-store — status is one discriminated union", () => {
  it("moves idle -> streaming -> tool_running -> streaming -> idle across a turn", () => {
    const { startTurn, applyEvent } = useAgentSessionStore.getState();
    expect(useAgentSessionStore.getState().status).toEqual({ kind: "idle" });

    startTurn("q");
    expect(useAgentSessionStore.getState().status).toEqual({ kind: "streaming" });

    applyEvent({ type: "tool_call", name: "search_corpus", args: { query: "x" } });
    expect(useAgentSessionStore.getState().status).toEqual({
      kind: "tool_running",
      name: "search_corpus",
    });

    applyEvent({ type: "tool_result_summary", name: "search_corpus", ok: true, error: null });
    expect(useAgentSessionStore.getState().status).toEqual({ kind: "streaming" });

    applyEvent({ type: "text", text: "the answer" });
    applyEvent({ type: "done", stop_reason: "end_turn", run_id: "r1", retrieved: true, citations: [] });
    expect(useAgentSessionStore.getState().status).toEqual({ kind: "idle" });
    expect(useAgentSessionStore.getState().turns[0].answer).toBe("the answer");
  });

  it("starts a new paragraph when text resumes after tool steps, not mid-stream", () => {
    const { startTurn, applyEvent } = useAgentSessionStore.getState();
    startTurn("q");
    applyEvent({ type: "text", text: "Let me check." });
    applyEvent({ type: "text", text: " One more line." });
    applyEvent({ type: "tool_call", name: "search_corpus", args: { query: "x" } });
    applyEvent({ type: "tool_result_summary", name: "search_corpus", ok: true, error: null });
    applyEvent({ type: "text", text: "Two papers" });
    applyEvent({ type: "text", text: " qualify." });
    expect(useAgentSessionStore.getState().turns[0].answer).toBe(
      "Let me check. One more line.\n\nTwo papers qualify.",
    );
  });

  it("setReplay drives mode, not status", () => {
    useAgentSessionStore.getState().setReplay("showcase session", "a recorded question");
    expect(useAgentSessionStore.getState().mode).toEqual({
      kind: "replay",
      reason: "showcase session",
    });
  });
});

describe("agent-session-store — mode is orthogonal to status (round 2 regression)", () => {
  // The bug: applyEvent reassigned `status` on every event, so a `status:
  // "replay"` set in onopen was clobbered by the replayed stream's own
  // first event, hiding the replay notice for the whole replayed answer. `mode`
  // must survive a full run of lifecycle events untouched.
  it("mode stays replay across a full turn of applyEvent calls", () => {
    const { startTurn, applyEvent, setReplay } = useAgentSessionStore.getState();
    startTurn("q");
    setReplay("showcase session", "a recorded question");
    expect(useAgentSessionStore.getState().mode).toEqual({
      kind: "replay",
      reason: "showcase session",
    });

    applyEvent({ type: "tool_call", name: "search_corpus", args: { query: "x" } });
    expect(useAgentSessionStore.getState().mode).toEqual({
      kind: "replay",
      reason: "showcase session",
    });

    applyEvent({ type: "tool_result_summary", name: "search_corpus", ok: true, error: null });
    applyEvent({ type: "text", text: "a replayed answer" });
    applyEvent({ type: "done", stop_reason: "end_turn", run_id: "r1", retrieved: true, citations: [] });

    // The lifecycle status still moved normally throughout...
    expect(useAgentSessionStore.getState().status).toEqual({ kind: "idle" });
    // ...while mode, untouched by any of it, still says replay at the end.
    expect(useAgentSessionStore.getState().mode).toEqual({
      kind: "replay",
      reason: "showcase session",
    });
  });

  it("shows the recorded question over a recorded answer and gives the visitor's back", () => {
    const state = () => useAgentSessionStore.getState();
    state().startTurn("my own question");
    state().setReplay("The budget is spent.", "what is attention?");
    expect(state().turns[0]).toMatchObject({ question: "what is attention?", recorded: true });
    expect(state().draft).toBe("my own question");

    // Text typed since the question was sent is newer than the question.
    state().reset();
    state().startTurn("my own question");
    state().setDraft("something newer");
    state().setReplay("The budget is spent.", "what is attention?");
    expect(state().draft).toBe("something newer");
  });

  it("startTurn resets mode to live, so a later live turn isn't stuck replay", () => {
    const { startTurn, setReplay } = useAgentSessionStore.getState();
    startTurn("first question");
    setReplay("showcase session", "a recorded question");
    expect(useAgentSessionStore.getState().mode).toEqual({
      kind: "replay",
      reason: "showcase session",
    });

    startTurn("second question");
    expect(useAgentSessionStore.getState().mode).toEqual({ kind: "live" });
  });
});

describe("agent-session-store — citation capture (#29 seam)", () => {
  it("captures paper_id -> chunk_ids from done.citations", () => {
    const { startTurn, applyEvent } = useAgentSessionStore.getState();
    startTurn("what does this paper say?");

    applyEvent({
      type: "done",
      stop_reason: "end_turn",
      run_id: "r1",
      retrieved: true,
      citations: [{ paper_id: "1409.7842", chunk_ids: ["c1", "c2"] }],
    });

    expect(useAgentSessionStore.getState().citationsByPaper.get("1409.7842")).toEqual(["c1", "c2"]);
  });

  it("merges a later turn's citation for the same paper, deduped, first-seen order", () => {
    const { startTurn, applyEvent } = useAgentSessionStore.getState();
    startTurn("first question");
    applyEvent({
      type: "done",
      stop_reason: "end_turn",
      run_id: "r1",
      retrieved: true,
      citations: [{ paper_id: "1409.7842", chunk_ids: ["c1", "c2"] }],
    });

    startTurn("second question");
    applyEvent({
      type: "done",
      stop_reason: "end_turn",
      run_id: "r2",
      retrieved: true,
      citations: [{ paper_id: "1409.7842", chunk_ids: ["c2", "c3"] }],
    });

    expect(useAgentSessionStore.getState().citationsByPaper.get("1409.7842")).toEqual([
      "c1",
      "c2",
      "c3",
    ]);
  });

  it("never captures chunk text — citations carry ids only (§6c row 4/D-1)", () => {
    const { startTurn, applyEvent } = useAgentSessionStore.getState();
    startTurn("q");
    applyEvent({
      type: "done",
      stop_reason: "end_turn",
      run_id: "r1",
      retrieved: true,
      citations: [{ paper_id: "1409.7842", chunk_ids: ["c1"] }],
    });

    const chunkIds = useAgentSessionStore.getState().citationsByPaper.get("1409.7842");
    expect(chunkIds).toEqual(["c1"]);
    chunkIds?.forEach((id) => expect(typeof id).toBe("string"));
  });

  it("leaves citationsByPaper untouched when done carries no citations", () => {
    const { startTurn, applyEvent } = useAgentSessionStore.getState();
    startTurn("q");
    applyEvent({ type: "done", stop_reason: "end_turn", run_id: "r1", retrieved: true, citations: [] });

    expect(useAgentSessionStore.getState().citationsByPaper.size).toBe(0);
  });

  it("reset clears citationsByPaper", () => {
    const { startTurn, applyEvent, reset } = useAgentSessionStore.getState();
    startTurn("q");
    applyEvent({
      type: "done",
      stop_reason: "end_turn",
      run_id: "r1",
      retrieved: true,
      citations: [{ paper_id: "1409.7842", chunk_ids: ["c1"] }],
    });

    reset();

    expect(useAgentSessionStore.getState().citationsByPaper.size).toBe(0);
  });
});

describe("agent-session-store — confirmed ui_actions queue (D-1, issue #32)", () => {
  it("queues a paper-bearing ui_action (open_paper) only after ok=true", () => {
    const { startTurn, applyEvent } = useAgentSessionStore.getState();
    startTurn("open that one");

    applyEvent({
      type: "ui_action",
      action: "open_paper",
      args: { action: "open_paper", paper_id: "1409.7842" },
    });
    expect(useAgentSessionStore.getState().confirmedUiActions).toEqual([]);

    applyEvent({ type: "tool_result_summary", name: "drive_ui", ok: true, error: null });
    expect(useAgentSessionStore.getState().confirmedUiActions).toEqual([
      {
        type: "ui_action",
        action: "open_paper",
        args: { action: "open_paper", paper_id: "1409.7842" },
      },
    ]);
  });

  it("queues a NON-paper-bearing ui_action (set_filters) — the gap the task brief calls out", () => {
    const { startTurn, applyEvent } = useAgentSessionStore.getState();
    startTurn("show me cs.CL from 2018");

    applyEvent({
      type: "ui_action",
      action: "set_filters",
      args: { action: "set_filters", category: "cs.CL" },
    });
    applyEvent({ type: "tool_result_summary", name: "drive_ui", ok: true, error: null });

    expect(useAgentSessionStore.getState().confirmedUiActions).toHaveLength(1);
    expect(useAgentSessionStore.getState().confirmedUiActions[0].action).toBe("set_filters");
  });

  it("never queues a rejected (ok=false) ui_action — a hallucinated target never navigates", () => {
    const { startTurn, applyEvent } = useAgentSessionStore.getState();
    startTurn("open a fake one");

    applyEvent({
      type: "ui_action",
      action: "open_paper",
      args: { action: "open_paper", paper_id: "9999.99999" },
    });
    applyEvent({
      type: "tool_result_summary",
      name: "drive_ui",
      ok: false,
      error: "no such paper",
    });

    expect(useAgentSessionStore.getState().confirmedUiActions).toEqual([]);
  });

  it("accumulates multiple confirmed ui_actions across a turn if not drained", () => {
    const { startTurn, applyEvent } = useAgentSessionStore.getState();
    startTurn("open then jump");

    applyEvent({
      type: "ui_action",
      action: "open_paper",
      args: { action: "open_paper", paper_id: "1409.7842" },
    });
    applyEvent({ type: "tool_result_summary", name: "drive_ui", ok: true, error: null });

    applyEvent({
      type: "ui_action",
      action: "goto_page",
      args: { action: "goto_page", paper_id: "1409.7842", page: 3 },
    });
    applyEvent({ type: "tool_result_summary", name: "drive_ui", ok: true, error: null });

    expect(useAgentSessionStore.getState().confirmedUiActions).toHaveLength(2);
  });

  it("drainConfirmedUiActions returns and atomically clears the queue", () => {
    const { startTurn, applyEvent, drainConfirmedUiActions } = useAgentSessionStore.getState();
    startTurn("open that one");
    applyEvent({
      type: "ui_action",
      action: "open_paper",
      args: { action: "open_paper", paper_id: "1409.7842" },
    });
    applyEvent({ type: "tool_result_summary", name: "drive_ui", ok: true, error: null });

    const drained = drainConfirmedUiActions();
    expect(drained).toHaveLength(1);
    expect(useAgentSessionStore.getState().confirmedUiActions).toEqual([]);
    expect(drainConfirmedUiActions()).toEqual([]); // draining an empty queue is a no-op, not an error
  });

  it("reset clears the confirmedUiActions queue", () => {
    const { startTurn, applyEvent, reset } = useAgentSessionStore.getState();
    startTurn("open that one");
    applyEvent({
      type: "ui_action",
      action: "open_paper",
      args: { action: "open_paper", paper_id: "1409.7842" },
    });
    applyEvent({ type: "tool_result_summary", name: "drive_ui", ok: true, error: null });

    reset();

    expect(useAgentSessionStore.getState().confirmedUiActions).toEqual([]);
  });
});

describe("agent-session-store — forward-compat", () => {
  it("applyEvent does not throw on an event type unknown to this switch", () => {
    const { startTurn, applyEvent } = useAgentSessionStore.getState();
    startTurn("q");
    const futureEvent = { type: "some_future_event" } as unknown as SseEvent;
    expect(() => applyEvent(futureEvent)).not.toThrow();
  });
});

describe("agent-session-store — a transcript belongs to one scope", () => {
  it("records the scope a turn was asked under, and reset clears it", () => {
    useAgentSessionStore.getState().startTurn("about Qwen3", "2505.09388");
    expect(useAgentSessionStore.getState().scope).toBe("2505.09388");

    useAgentSessionStore.getState().reset();
    expect(useAgentSessionStore.getState().scope).toBeNull();
  });

  it("defaults to the whole indexed set when no claim is named", () => {
    useAgentSessionStore.getState().startTurn("anything");
    expect(useAgentSessionStore.getState().scope).toBeNull();
  });
});

describe("agent-session-store — a turn that ends without an answer", () => {
  const state = () => useAgentSessionStore.getState();

  it("hands the question back and drops the turn when nothing had arrived", () => {
    state().startTurn("what is attention?");
    state().failTurn("The live demo's daily budget is spent.");
    expect(state().status).toEqual({
      kind: "unanswered",
      reason: "The live demo's daily budget is spent.",
    });
    expect(state().draft).toBe("what is attention?");
    expect(state().turns).toEqual([]);
  });

  it("keeps the steps and text that did arrive, with no step left spinning", () => {
    state().startTurn("q");
    state().applyEvent({ type: "text", text: "Let me look." });
    state().applyEvent({ type: "tool_call", name: "search_corpus", args: { query: "x" } });
    state().failTurn("The connection dropped.");
    const [turn] = state().turns;
    expect(turn.answer).toBe("Let me look.");
    expect(turn.timeline[0].result).toMatchObject({ ok: false });
    expect(state().draft).toBe("q");
  });

  it.each(["error", "busy"])("treats done(%s) from the server as an unanswered turn", (reason) => {
    state().startTurn("q");
    state().applyEvent({ type: "tool_call", name: "search_corpus", args: { query: "x" } });
    state().applyEvent({
      type: "done",
      stop_reason: reason,
      run_id: "",
      citations: [],
      retrieved: false,
    });
    expect(state().status.kind).toBe("unanswered");
    expect(state().draft).toBe("q");
    // Not "no paper text was retrieved": the turn never got to say.
    expect(state().turns[0].retrieved).toBeNull();
  });

  it("starts a new session without losing the question it gave back", () => {
    state().setSessionId("s1");
    state().startTurn("answered");
    state().applyEvent({ type: "text", text: "Yes." });
    state().startTurn("one too many");
    state().failTurn("This session reached its limit.", true);
    expect(state().status).toMatchObject({ kind: "unanswered", sessionOver: true });
    state().newSession();
    expect(state()).toMatchObject({
      sessionId: null,
      turns: [],
      status: { kind: "idle" },
      draft: "one too many",
    });
  });

  it("clears the notice when the next question is asked", () => {
    state().startTurn("q");
    state().failTurn("busy");
    state().startTurn("q");
    expect(state().status).toEqual({ kind: "streaming" });
  });
});
