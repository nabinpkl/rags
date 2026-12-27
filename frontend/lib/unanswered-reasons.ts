/** Why a turn produced no answer, in the visitor's words, for the cases where
 * the server could not say it itself. A refusal it does explain (a cap, the
 * spent budget, a full house) arrives as `{ reason }` and is shown as is. */

export const CONNECTION_LOST = "The connection dropped before the answer finished.";

/** `done.stop_reason` values that mean the turn has no answer
 * (sse_events.unanswered_event). */
const BY_STOP_REASON: Readonly<Record<string, string>> = {
  error: "Something went wrong on our side and the answer stopped.",
  busy: "The live demo is answering other questions. Try again shortly.",
};

export function reasonForStop(stopReason: string): string | null {
  return BY_STOP_REASON[stopReason] ?? null;
}

/** Whether a refusal is the session's own limit, which a new session lifts
 * (budgets.BudgetDecision.code). The per-network cap also answers 429, and a
 * new session would change nothing there. */
export function isSessionOver(body: unknown): boolean {
  return typeof body === "object" && body !== null && "code" in body && body.code === "session_limit";
}

export function reasonForRefusal(status: number, body: unknown): string {
  if (typeof body === "object" && body !== null && "reason" in body) {
    const { reason } = body;
    if (typeof reason === "string" && reason.length > 0) return reason;
  }
  if (status === 429) {
    // Not one of our caps, which send a reason: the edge's own rate limit.
    return "Too many questions from your network just now. Wait a minute and ask again.";
  }
  return "The live demo didn't answer. Try again shortly.";
}
