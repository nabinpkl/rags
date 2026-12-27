import {
  Bookmark,
  BookOpen,
  Database,
  FileText,
  Hash,
  ListFilter,
  type LucideIcon,
  MousePointerClick,
  Search,
  Wrench,
} from "lucide-react";

import type { ToolCallEvent, UiActionEvent } from "@/lib/sse";

/** One step of the agent's work, as a reader sees it. `doing` is for a step
 * that is still running or failed, `done` for one that worked: a failed step
 * did not search anything, so it never says it did. */
export interface Step {
  icon: LucideIcon;
  doing: string;
  done: string;
  detail: string;
}

type Args = Record<string, unknown>;

const text = (value: unknown): string => (typeof value === "string" ? value : "");
const isNumber = (value: unknown): value is number => typeof value === "number";

const GROUPS: Record<string, string> = { category: "topic" };

function years({ year_min: from, year_max: to }: Args): string {
  if (isNumber(from) && isNumber(to)) return from === to ? `${from}` : `${from} to ${to}`;
  if (isNumber(from)) return `from ${from}`;
  return isNumber(to) ? `up to ${to}` : "";
}

function pages({ page_start: from, page_end: to }: Args): string {
  if (isNumber(from) && isNumber(to))
    return from === to ? `page ${from}` : `pages ${from} to ${to}`;
  if (isNumber(from)) return `from page ${from}`;
  return isNumber(to) ? `up to page ${to}` : "";
}

/** `names` holds the topic's name and the paper's title, which a step carries
 * only as an arXiv code and number; without them it shows those. Anything the
 * page has no words for, a tool the backend gained first included, still gets
 * a row: the step happened. `tests/agent-steps.test.ts` holds this list to the
 * backend's tools. */
export function describeStep(
  call: ToolCallEvent | UiActionEvent,
  names: { topic?: string; paper?: string } = {},
): Step {
  const args: Args = call.args ?? {};
  const topic = names.topic ?? text(args.category);
  const inTopic = topic && `in ${topic}`;
  const paper = names.paper ?? text(args.paper_id);
  const list = (...parts: string[]) => parts.filter(Boolean).join(", ");

  if (call.type === "ui_action") {
    switch (call.action) {
      case "open_paper":
        return {
          icon: MousePointerClick,
          doing: "Opening paper",
          done: "Opened paper",
          detail: paper,
        };
      case "goto_page": {
        const page = isNumber(args.page) ? `to page ${args.page}` : "the page";
        return {
          icon: Bookmark,
          doing: `Turning ${page}`,
          done: `Turned ${page}`,
          detail: paper,
        };
      }
      case "set_filters":
        return topic
          ? {
              icon: ListFilter,
              doing: "Filtering the list",
              done: "Filtered the list",
              detail: topic,
            }
          : {
              icon: ListFilter,
              doing: "Clearing the filter",
              done: "Cleared the filter",
              detail: "",
            };
      default:
        return {
          icon: MousePointerClick,
          doing: "Changing the page",
          done: "Changed the page",
          detail: "",
        };
    }
  }

  switch (call.name) {
    case "search_corpus": {
      const query = text(args.query) && `“${text(args.query)}”`;
      return {
        icon: Search,
        doing: "Searching papers",
        done: "Searched papers",
        detail: list([query, inTopic].filter(Boolean).join(" "), years(args)),
      };
    }
    case "read_paper":
      return {
        icon: BookOpen,
        doing: "Reading paper",
        done: "Read paper",
        detail: list(paper, pages(args)),
      };
    case "query_metadata":
      switch (args.op) {
        case "count_papers": {
          const group = text(args.group_by);
          const licensed = { true: "with a license", false: "without a license" };
          return {
            icon: Hash,
            doing: "Counting papers",
            done: "Counted papers",
            detail: list(
              group && `by ${GROUPS[group] ?? group}`,
              inTopic,
              years(args),
              typeof args.has_license === "boolean" ? licensed[`${args.has_license}`] : "",
            ),
          };
        }
        case "paper_facets":
          return {
            icon: FileText,
            doing: "Looking up paper details",
            done: "Looked up paper details",
            detail: paper,
          };
        case "corpus_stats":
          return {
            icon: Database,
            doing: "Checking the size of the collection",
            done: "Checked the size of the collection",
            detail: "",
          };
      }
  }
  return { icon: Wrench, doing: "Working", done: "Finished a step", detail: "" };
}
