"use client";

import { fetchEventSource } from "@microsoft/fetch-event-source";
import { useCallback, useRef } from "react";
import { API_BASE_URL } from "@/lib/api-client";
import { parseSseEvent } from "@/lib/sse";
import { CONNECTION_LOST, isSessionOver, reasonForRefusal } from "@/lib/unanswered-reasons";
import { useAgentSessionStore } from "@/stores/agent-session-store";

/** The SINGLE SSE connection owner (frontend rules: state management). POSTs
 * a question to /api/chat, reads the X-AskRAG-* response headers, and
 * dispatches every parsed event into the session store. Components never
 * open a connection or parse a payload themselves — they call `ask` and read
 * store slices. Every way a turn can end without an answer goes to `failTurn`,
 * which says why and gives the question back.
 *
 * Native EventSource can't POST a body or read response headers, hence
 * @microsoft/fetch-event-source (DECISIONS.md 2026-07-08). */
export function useAgentStream() {
  const controllerRef = useRef<AbortController | null>(null);

  /** `foundationId` scopes the turn to one landing-page claim. The SERVER
   * resolves it to that claim's indexed papers (routes_chat._resolve_scope);
   * we only name the claim, never the paper set — a scope the client can
   * write is not a scope. */
  const ask = useCallback(async (question: string, foundationId?: string) => {
    controllerRef.current?.abort(); // at most one live turn per hook instance
    const controller = new AbortController();
    controllerRef.current = controller;

    const scope = foundationId ?? null;
    const before = useAgentSessionStore.getState();
    // A new scope starts a new transcript: the server will not carry this
    // session's history across it, so the panel must not show it either.
    if (before.turns.length > 0 && before.scope !== scope) before.reset();
    const { sessionId, startTurn, setSessionId, failTurn, setReplay, applyEvent } =
      useAgentSessionStore.getState();
    startTurn(question, scope);

    try {
      await fetchEventSource(`${API_BASE_URL}/api/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          question,
          session_id: sessionId ?? undefined,
          foundation_id: foundationId,
        }),
        signal: controller.signal,
        openWhenHidden: true, // a turn keeps running server-side; don't drop the connection on tab blur

        async onopen(response) {
          const newSessionId = response.headers.get("X-AskRAG-Session-Id");
          if (newSessionId) setSessionId(newSessionId);

          if (!response.ok) {
            // A refusal is a plain JSON error, not a stream (routes_chat.py),
            // or HTML when something in front of the API answered.
            const body: unknown = await response.json().catch(() => null);
            failTurn(reasonForRefusal(response.status, body), isSessionOver(body));
            throw new Error(`askrag: chat request failed with ${response.status}`);
          }

          if (response.headers.get("X-AskRAG-Mode") === "replay") {
            // Percent-encoded by routes_chat.py: neither is ASCII-only, and
            // HTTP header values are Latin-1-only.
            const decoded = (name: string) => decodeURIComponent(response.headers.get(name) ?? "");
            setReplay(decoded("X-AskRAG-Reason"), decoded("X-AskRAG-Question"));
          }
        },

        onmessage(msg) {
          const event = parseSseEvent(msg.data);
          if (event) applyEvent(event);
        },

        onerror(err) {
          // Rethrow: this is a one-shot turn, not a long-lived reconnecting
          // subscription — fetch-event-source's default is to retry
          // indefinitely on error, which would silently re-POST the question.
          throw err;
        },
      });
    } catch {
      // Either onopen already recorded a refusal, or the connection failed,
      // which the check below reports.
    }
    if (controllerRef.current !== controller) return; // a newer turn took over
    // Still running with the request over means no `done` is coming: the
    // network failed, or the stream closed early without an error.
    const { status } = useAgentSessionStore.getState();
    if (status.kind === "streaming" || status.kind === "tool_running") failTurn(CONNECTION_LOST);
  }, []);

  return { ask };
}
