import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";

import { describeStep } from "@/lib/agent-steps";

const TOOLS = join(__dirname, "../../backend/askrag/tools");
const source = (file: string) => readFileSync(join(TOOLS, file), "utf8");
const found = (file: string, pattern: RegExp) =>
  [...source(file).matchAll(pattern)].map((match) => match[1]);

const tool = (name: string, args: Record<string, unknown> = {}) =>
  describeStep(
    { type: "tool_call", name, args },
    { topic: args.category ? "Robotics" : undefined },
  );
const action = (name: string, args: Record<string, unknown> = {}) =>
  describeStep({ type: "ui_action", action: name, args });

describe("describeStep", () => {
  it("has words and an icon of its own for every tool, lookup and page action the backend has", () => {
    const tools = found("registry.py", /^ {4}"(\w+)": ToolSpec\(/gm);
    const lookups = found("query_metadata.py", /op: Literal\["(\w+)"\]/g);
    const actions = found("drive_ui.py", /action: Literal\["(\w+)"\]/g);
    expect(tools).toContain("search_corpus");
    expect(lookups).toContain("corpus_stats");
    expect(actions).toContain("open_paper");

    const unknown = tool("something_new").done;
    const plainTools = tools.filter((name) => name !== "query_metadata" && name !== "drive_ui");
    for (const name of plainTools) expect(tool(name).done, name).not.toBe(unknown);
    for (const op of lookups) expect(tool("query_metadata", { op }).done, op).not.toBe(unknown);
    const otherAction = action("something_new").done;
    for (const name of actions) expect(action(name).done, name).not.toBe(otherAction);

    const icons = [
      ...plainTools.map((name) => tool(name).icon),
      ...lookups.map((op) => tool("query_metadata", { op }).icon),
      ...actions.map((name) => action(name).icon),
    ];
    expect(new Set(icons).size).toBe(icons.length);
    expect(icons).not.toContain(tool("something_new").icon);
  });

  it.each([
    [{ query: "robot arms" }, "“robot arms”"],
    [{ query: "robot arms", k: 10 }, "“robot arms”"],
    [{ query: "robot arms", category: "cs.RO" }, "“robot arms” in Robotics"],
    [{ query: "arms", year_min: 2025 }, "“arms”, from 2025"],
    [{ query: "arms", year_max: 2024 }, "“arms”, up to 2024"],
    [{ query: "arms", year_min: 2024, year_max: 2026 }, "“arms”, 2024 to 2026"],
    [{ query: "arms", year_min: 2026, year_max: 2026 }, "“arms”, 2026"],
  ])("says what a search looked for: %j", (args, detail) => {
    expect(tool("search_corpus", args)).toMatchObject({
      doing: "Searching papers",
      done: "Searched papers",
      detail,
    });
  });

  it.each([
    [{}, "2602.02985"],
    [{ page_start: 5, page_end: 13 }, "2602.02985, pages 5 to 13"],
    [{ page_start: 5, page_end: 5 }, "2602.02985, page 5"],
    [{ page_start: 5 }, "2602.02985, from page 5"],
    [{ page_end: 3 }, "2602.02985, up to page 3"],
  ])("says which pages were read: %j", (args, detail) => {
    expect(tool("read_paper", { paper_id: "2602.02985", ...args }).detail).toBe(detail);
  });

  it("names a paper by its title when it is known", () => {
    const read = { type: "tool_call" as const, name: "read_paper" };
    const args = { paper_id: "2602.02985", page_start: 5, page_end: 13 };
    expect(describeStep({ ...read, args }, { paper: "A Study of Arms" }).detail).toBe(
      "A Study of Arms, pages 5 to 13",
    );
  });

  it.each([
    [{ group_by: "category" }, "by topic"],
    [{ group_by: "year", category: "cs.RO" }, "by year, in Robotics"],
    [{ has_license: false }, "without a license"],
    [{}, ""],
  ])("says what was counted: %j", (args, detail) => {
    expect(tool("query_metadata", { op: "count_papers", ...args }).detail).toBe(detail);
  });

  it("says where the reader was taken", () => {
    expect(action("goto_page", { paper_id: "2401.00001", page: 7 })).toMatchObject({
      done: "Turned to page 7",
      detail: "2401.00001",
    });
    expect(action("set_filters", { category: null }).done).toBe("Cleared the filter");
  });

  it("gives a step whose arguments were refused a row of its own", () => {
    // turn_guard.py sends those with the arguments left out.
    expect(tool("search_corpus")).toMatchObject({ doing: "Searching papers", detail: "" });
    expect(tool("query_metadata").doing).toBe("Working");
    expect(action("drive_ui").doing).toBe("Changing the page");
  });
});
