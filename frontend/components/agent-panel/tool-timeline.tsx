import { Check, Loader2, X } from "lucide-react";
import { usePaperDetail } from "@/hooks/use-paper-detail";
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

interface StepRowProps {
  entry: TimelineEntry;
  /** What the step's topic code and paper number stand for, when known. */
  names?: { topic?: string; paper?: string };
}

function StepRow({ entry, names }: StepRowProps) {
  const { icon: Icon, doing, done, detail } = describeStep(entry.call, names);
  const drivesUi = entry.call.type === "ui_action";
  return (
    <li className="flex items-start gap-2.5">
      <Icon
        className={cn(
          "mt-0.5 size-3.5 shrink-0",
          drivesUi ? "text-machine-amber" : "text-machine-muted",
        )}
        aria-hidden
      />
      <div className="min-w-0 flex-1 text-[13px] leading-snug">
        <span className={cn("font-medium", drivesUi ? "text-machine-amber" : "text-machine-text")}>
          {entry.result?.ok ? done : doing}
        </span>
        {detail && (
          <span className="text-machine-muted block break-words whitespace-pre-wrap">{detail}</span>
        )}
        {entry.result && !entry.result.ok && (
          <span className="text-machine-rust block break-words">
            {entry.result.error ?? "error"}
          </span>
        )}
      </div>
      <span className="mt-0.5 shrink-0">
        <ResultMark result={entry.result} />
      </span>
    </li>
  );
}

// A step about a topic or a paper is a row of its own kind, so that only such
// a step asks for the name. No step is about both.

function TopicStepRow({ entry, code }: { entry: TimelineEntry; code: string }) {
  return <StepRow entry={entry} names={{ topic: useTopicName(code) }} />;
}

/** The title is the one the reader shows, from the same request. A paper we do
 * not hold keeps its number. */
function PaperStepRow({ entry, paperId }: { entry: TimelineEntry; paperId: string }) {
  return <StepRow entry={entry} names={{ paper: usePaperDetail(paperId).data?.title }} />;
}

/** The agent's steps in plain words (lib/agent-steps.ts), each resolving to
 * ok/error and nothing else (DECISIONS.md 2026-07-08). `tool_result_summary`
 * never carries a content field, so there is nothing richer to show: no
 * chunk counts, no scores, no rows, no payloads.
 *
 * One bordered box for the whole run of steps, so a turn's work reads as one
 * object between the question and the answer. A step that drove the reader's
 * screen (`ui_action`) is marked amber: it changed what the reader sees, which
 * a search does not. */
export function ToolTimeline({ entries }: ToolTimelineProps) {
  if (entries.length === 0) return null;

  return (
    <ol className="border-machine-line flex flex-col gap-2 rounded-lg border px-3 py-2.5">
      {entries.map((entry) => {
        const { category, paper_id: paperId } = entry.call.args ?? {};
        if (typeof category === "string") {
          return <TopicStepRow key={entry.id} entry={entry} code={category} />;
        }
        if (typeof paperId === "string") {
          return <PaperStepRow key={entry.id} entry={entry} paperId={paperId} />;
        }
        return <StepRow key={entry.id} entry={entry} />;
      })}
    </ol>
  );
}
