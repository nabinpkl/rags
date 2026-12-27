import type { ToolCallEvent, UiActionEvent } from "@/lib/sse";

/** One step of the agent's work, in words. `doing` is for a step that is still
 * running or failed, `done` for one that worked: a failed step did not search
 * anything, so it never says it did. */
export interface StepWords {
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

/** `topicName` turns an arXiv category code into its name. Anything the page
 * has no words for, a tool the backend gained first included, still gets a
 * row: the step happened. `tests/agent-steps.test.ts` holds this list to the
 * backend's tools. */
export function describeStep(
  call: ToolCallEvent | UiActionEvent,
  topicName: (code: string) => string = (code) => code,
): StepWords {
  const args: Args = call.args ?? {};
  const topic = text(args.category) && topicName(text(args.category));
  const inTopic = topic && `in ${topic}`;
  const paper = text(args.paper_id);
  const list = (...parts: string[]) => parts.filter(Boolean).join(", ");

  if (call.type === "ui_action") {
    switch (call.action) {
      case "open_paper":
        return { doing: "Opening paper", done: "Opened paper", detail: paper };
      case "goto_page": {
        const page = isNumber(args.page) ? `to page ${args.page}` : "the page";
        return { doing: `Turning ${page}`, done: `Turned ${page}`, detail: paper };
      }
      case "set_filters":
        return topic
          ? { doing: "Filtering the list", done: "Filtered the list", detail: topic }
          : { doing: "Clearing the filter", done: "Cleared the filter", detail: "" };
      default:
        return { doing: "Changing the page", done: "Changed the page", detail: "" };
    }
  }

  switch (call.name) {
    case "search_corpus": {
      const query = text(args.query) && `“${text(args.query)}”`;
      return {
        doing: "Searching papers",
        done: "Searched papers",
        detail: list([query, inTopic].filter(Boolean).join(" "), years(args)),
      };
    }
    case "read_paper":
      return { doing: "Reading paper", done: "Read paper", detail: list(paper, pages(args)) };
    case "query_metadata":
      switch (args.op) {
        case "count_papers": {
          const group = text(args.group_by);
          const licensed = { true: "with a license", false: "without a license" };
          return {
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
            doing: "Looking up paper details",
            done: "Looked up paper details",
            detail: paper,
          };
        case "corpus_stats":
          return {
            doing: "Checking the size of the collection",
            done: "Checked the size of the collection",
            detail: "",
          };
      }
  }
  return { doing: "Working", done: "Finished a step", detail: "" };
}
