import { cn } from "@/lib/utils";
import type { AgentMode, AgentStatus } from "@/stores/agent-session-store";

interface TurnNoticeProps {
  mode: AgentMode;
  status: AgentStatus;
  onNewSession: () => void;
}

const QUESTION_KEPT = "Your question is back in the box below.";

function noticeText(mode: AgentMode, status: AgentStatus): string | null {
  if (status.kind === "unanswered") {
    return `${status.reason} ${QUESTION_KEPT}`;
  }
  if (mode.kind === "replay") {
    return `You're watching a recorded question and answer. ${mode.reason} ${QUESTION_KEPT}`;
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
export function TurnNotice({ mode, status, onNewSession }: TurnNoticeProps) {
  const text = noticeText(mode, status);
  const sessionOver = status.kind === "unanswered" && status.sessionOver === true;
  return (
    <div
      className={cn(
        text &&
          "bg-amber-soft border-amber text-amber-ink flex flex-wrap items-center justify-between gap-x-4 gap-y-2 border-t px-3.5 py-2.5",
      )}
    >
      <div role="status" className="min-w-0 flex-1 basis-52 text-xs leading-relaxed">
        {text}
      </div>
      {/* The one place a session ends by the visitor's hand. It clears the
          transcript, so it is offered only once that session can go no
          further, and says what it does in words. */}
      {sessionOver && (
        <button
          type="button"
          onClick={onNewSession}
          className="border-amber hover:bg-amber-ink hover:text-amber-soft min-h-11 shrink-0 rounded border px-3.5 text-sm font-semibold transition-colors active:opacity-80 motion-reduce:transition-none lg:min-h-9"
        >
          New session
        </button>
      )}
    </div>
  );
}
