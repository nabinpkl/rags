// What a visitor gets when no live answer comes. The real SSE client runs over
// a faked `fetch`, because the failures here are its behaviour as much as ours:
// a refused response, a socket that dies mid-answer, a stream that just ends.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { renderHook } from "@testing-library/react";
import { useAgentStream } from "@/hooks/use-agent-stream";
import { useAgentSessionStore } from "@/stores/agent-session-store";

const state = () => useAgentSessionStore.getState();
const DONE = { type: "done", run_id: "r1", citations: [], retrieved: true };

function stream(events: object[], { dies = false } = {}) {
  const body = new ReadableStream({
    start(controller) {
      const encoder = new TextEncoder();
      for (const event of events) {
        controller.enqueue(encoder.encode(`data: ${JSON.stringify(event)}\n\n`));
      }
      if (!dies) controller.close();
    },
    pull(controller) {
      if (dies) controller.error(new TypeError("network error"));
    },
  });
  return new Response(body, { headers: { "Content-Type": "text/event-stream" } });
}

async function ask(respond: () => Response | Promise<Response>) {
  vi.stubGlobal("fetch", vi.fn(respond));
  const { result } = renderHook(() => useAgentStream());
  await result.current.ask("what is attention?");
}

function reason(): string {
  const { status } = state();
  if (status.kind !== "unanswered") throw new Error(`status is ${status.kind}`);
  return status.reason;
}

beforeEach(() => state().reset());
afterEach(() => vi.unstubAllGlobals());

describe("useAgentStream when no answer comes", () => {
  it.each([
    [429, "You've reached today's usage limit for your network."],
    [503, "The live demo's daily budget is spent."],
    [503, "The live demo is answering other questions."],
    [422, "That question is over 2000 characters."],
  ])("shows the server's own reason for a %i", async (status, text) => {
    await ask(() => Response.json({ reason: text }, { status }));
    expect(reason()).toBe(text);
    expect(state().draft).toBe("what is attention?");
    expect(state().turns).toEqual([]);
  });

  it("knows when the session is what ran out, and only then", async () => {
    await ask(() => Response.json({ reason: "r", code: "session_limit" }, { status: 429 }));
    expect(state().status).toMatchObject({ sessionOver: true });
    await ask(() => Response.json({ reason: "r" }, { status: 429 }));
    expect(state().status).not.toMatchObject({ sessionOver: true });
  });

  it("replays under the recorded question, percent-encoded in the header", async () => {
    await ask(() => {
      const response = stream([{ type: "text", text: "A." }, { ...DONE, stop_reason: "end_turn" }]);
      response.headers.set("X-AskRAG-Mode", "replay");
      response.headers.set("X-AskRAG-Reason", encodeURIComponent("The budget is spent."));
      response.headers.set("X-AskRAG-Question", encodeURIComponent("¿what is “cot”?"));
      return response;
    });
    expect(state().turns[0]).toMatchObject({ question: "¿what is “cot”?", recorded: true });
    expect(state().draft).toBe("what is attention?");
  });

  it("explains a 429 that is not ours (the edge rate limit answers in HTML)", async () => {
    await ask(() => new Response("<html>rate limited</html>", { status: 429 }));
    expect(reason()).toMatch(/too many questions/i);
    expect(reason()).not.toMatch(/budget/i);
  });

  it("says something for any other failure, 502 from the proxy included", async () => {
    await ask(() => new Response("", { status: 502 }));
    expect(reason()).toMatch(/didn't answer/i);
    expect(state().draft).toBe("what is attention?");
  });

  it("says the connection failed when the request never got through", async () => {
    await ask(() => Promise.reject(new TypeError("Failed to fetch")));
    expect(reason()).toMatch(/connection/i);
    expect(state().draft).toBe("what is attention?");
  });

  it("says so when the connection dies partway, and keeps what arrived", async () => {
    await ask(() => stream([{ type: "text", text: "Attention weighs" }], { dies: true }));
    expect(reason()).toMatch(/connection/i);
    expect(state().turns[0].answer).toBe("Attention weighs");
  });

  it("does not wait forever on a stream that ends without a done event", async () => {
    await ask(() => stream([{ type: "tool_call", name: "read_paper", args: {} }]));
    expect(reason()).toMatch(/connection/i);
  });

  it("reports a turn that failed on the server", async () => {
    await ask(() => stream([{ ...DONE, stop_reason: "error", run_id: "", retrieved: false }]));
    expect(reason()).toMatch(/went wrong/i);
    expect(state().draft).toBe("what is attention?");
  });

  it("leaves an answered turn alone", async () => {
    await ask(() => stream([{ type: "text", text: "Yes." }, { ...DONE, stop_reason: "end_turn" }]));
    expect(state().status).toEqual({ kind: "idle" });
    expect(state().draft).toBe("");
    expect(state().turns[0].answer).toBe("Yes.");
  });
});
