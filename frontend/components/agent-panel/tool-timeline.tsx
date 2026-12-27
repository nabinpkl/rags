import { Check, Loader2, MousePointerClick, Wrench, X } from "lucide-react";
import { useTopicName } from "@/hooks/use-topic-name";
import { describeStep } from "@/lib/agent-steps";
import { cn } from "@/lib/utils";
import type { TimelineEntry } from "@/stores/agent-session-store";

interface ToolTimelineProps {
  entries: TimelineEntry[];
}

/** The step's state as a glyph, with the word for screen readers. The glyph
 * carries the state at a glance; colour only repeats it. */
function ResultMark({ result }: { result: TimelineEntry["result"] }) {
  if (result === null) {
    return (
      <span className="text-machine-muted">
        <Loader2 className="size-3.5 motion-safe:animate-spin" aria-hidden />
        <span className="sr-only">running</span>
      </span>
    );
  }
  if (result.ok) {
    return (
      <span className="text-machine-accent">
        <Check className="size-3.5" aria-hidden />
        <span className="sr-only">done</span>
      </span>
    );
  }
  return (
    <span className="text-machine-rust">
      <X className="size-3.5" aria-hidden />
      <span className="sr-only">failed</span>
    </span>
  );
}

interface StepTextProps {
  entry: TimelineEntry;
  topicName?: (code: string) => string;
}

function StepText({ entry, topicName }: StepTextProps) {
  const words = describeStep(entry.call, topicName);
  return (
    <div className="min-w-0 flex-1 text-[13px] leading-snug">
      <span
        className={cn(
          "font-medium",
          entry.call.type === "ui_action" ? "text-machine-amber" : "text-machine-text",
        )}
      >
        {entry.result?.ok ? words.done : words.doing}
      </span>
      {words.detail && (
        <span className="text-machine-muted block break-words whitespace-pre-wrap">
          {words.detail}
        </span>
      )}
      {entry.result && !entry.result.ok && (
        <span className="text-machine-rust block break-words">{entry.result.error ?? "error"}</span>
      )}
    </div>
  );
}

/** A step about one topic. On its own so that only such a step asks for the
 * topic's name. */
function TopicStepText({ entry, code }: { entry: TimelineEntry; code: string }) {
  const name = useTopicName(code);
  return <StepText entry={entry} topicName={() => name} />;
}

/** The agent's steps in plain words (lib/agent-steps.ts), each resolving to
 * ok/error and nothing else (DECISIONS.md 2026-07-08). `tool_result_summary`
 * never carries a content field, so there is nothing richer to show: no
 * chunk counts, no scores, no rows, no payloads.
 *
 * One bordered box for the whole run of steps, so a turn's work reads as one
 * object between the question and the answer. A step that drove the reader's
 * screen (`ui_action`) is marked amber with a pointer glyph: it changed what
 * the reader sees, which a search does not. */
export function ToolTimeline({ entries }: ToolTimelineProps) {
  if (entries.length === 0) return null;

  return (
    <ol className="border-machine-line flex flex-col gap-2 rounded-lg border px-3 py-2.5">
      {entries.map((entry) => {
        const drivesUi = entry.call.type === "ui_action";
        const Kind = drivesUi ? MousePointerClick : Wrench;
        const topic = entry.call.args?.category;
        return (
          <li key={entry.id} className="flex items-start gap-2.5">
            <Kind
              className={cn(
                "mt-0.5 size-3.5 shrink-0",
                drivesUi ? "text-machine-amber" : "text-machine-muted",
              )}
              aria-hidden
            />
            {typeof topic === "string" ? (
              <TopicStepText entry={entry} code={topic} />
            ) : (
              <StepText entry={entry} />
            )}
            <span className="mt-0.5 shrink-0">
              <ResultMark result={entry.result} />
            </span>
          </li>
        );
      })}
    </ol>
  );
}
