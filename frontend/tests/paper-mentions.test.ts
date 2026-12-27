import { describe, expect, it } from "vitest";

import { paperLinkText } from "@/lib/paper-mentions";

const DARTREE = "DARTree: Speculative Diffusion Decoding with Autoregressive Draft Trees";
const link = (words: string, answer = "", title: string | undefined = DARTREE) =>
  paperLinkText({ id: "2608.13524", words, title, answer });

describe("paperLinkText", () => {
  it.each(["DARTree", "dartree", "Speculative Diffusion Decoding", DARTREE])(
    "keeps the answer's words when the title holds them: %s",
    (words) => expect(link(words)).toBe(words),
  );

  it.each(["Attention Is All You Need", "DART", "arXiv 2608.13524", "[…]"])(
    "shows the title over words that are not the paper's: %s",
    (words) => expect(link(words)).toBe(DARTREE),
  );

  it("turns a number into the title", () => {
    expect(link("", "2608.13524 drafts a tree.")).toBe(DARTREE);
  });

  it("keeps the number where the answer already names the paper", () => {
    expect(link("", "**DARTree** (2608.13524) drafts a tree.")).toBe("2608.13524");
    expect(link("", `| 2608.13524 | ${DARTREE} |`)).toBe("2608.13524");
  });

  it("falls back to what the answer wrote while the title is unknown", () => {
    expect(
      paperLinkText({ id: "2608.13524", words: "DARTree", title: undefined, answer: "" }),
    ).toBe("DARTree");
    expect(paperLinkText({ id: "2608.13524", words: "", title: undefined, answer: "" })).toBe(
      "2608.13524",
    );
  });
});
