import type { AgentMode, AgentStatus } from "@/stores/agent-session-store";

interface TurnNoticeProps {
  mode: AgentMode;
  status: AgentStatus;
}

function noticeText(mode: AgentMode, status: AgentStatus): string | null {
  if (status.kind === "unanswered") {
    return `${status.reason} Your question is back in the box below.`;
  }
  if (mode.kind === "replay") {
    return `You're watching a recorded session. ${mode.reason}`;
  }
  return null;
}

/** The strip above the composer that explains an answer that is not live, or
 * did not come. The reason is a whole sentence from whoever knows it (the
 * server's refusal, or lib/unanswered-reasons.ts) and is printed as is: this
 * component once blamed the live budget for every limit.
 *
 * `mode` and `status` are read from separate fields on purpose (DECISIONS.md
 * 2026-07-09 round 2): `status` churns with every SSE event for the whole
 * replayed answer, so a replay indicator living there gets clobbered
 * mid-stream; `mode` is set once, in onopen, and `applyEvent` never touches it.
 *
 * The live region stays mounted while empty, or screen readers would miss the
 * text that arrives with it. */
export function TurnNotice({ mode, status }: TurnNoticeProps) {
  const text = noticeText(mode, status);
  return (
    <div role="status">
      {text && (
        <p className="bg-amber-soft border-amber text-amber-ink border-t px-3.5 py-2.5 text-xs leading-relaxed">
          {text}
        </p>
      )}
    </div>
  );
}
