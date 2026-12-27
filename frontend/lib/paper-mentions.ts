/** Papers named in an answer: finding them in its markdown, and choosing the
 * words each link shows. */

/** The scheme our own links carry from here to `message-markdown.tsx`. */
export const CITATION_SCHEME = "citation:";

const ID = String.raw`(\d{4}\.\d{4,5})(?:v\d+)?`;
const PREFIX = String.raw`(?:(?:https?:\/\/)?(?:www\.)?arxiv\.org\/(?:abs|pdf)\/|arxiv[:\s]\s*)?`;
const IN_TEXT = new RegExp(String.raw`${PREFIX}\b${ID}\b`, "gi");
const AS_ADDRESS = new RegExp(String.raw`^${PREFIX}${ID}(?:\.pdf)?$`, "i");

/** The part of a markdown tree node this file reads. */
interface Node {
  type: string;
  value?: string;
  url?: string;
  children?: Node[];
}

const textOf = (node: Node): string => node.value ?? (node.children ?? []).map(textOf).join("");

const paperLink = (id: string, words: string): Node => ({
  type: "link",
  url: `${CITATION_SCHEME}${id}`,
  children: [{ type: "text", value: words }],
});

/** A text node, with a link in place of each verified id. */
function linkIds(text: string, verified: ReadonlySet<string>): Node[] {
  const nodes: Node[] = [];
  let end = 0;
  for (const match of text.matchAll(IN_TEXT)) {
    if (!verified.has(match[1])) continue;
    nodes.push({ type: "text", value: text.slice(end, match.index) }, paperLink(match[1], ""));
    end = match.index + match[0].length;
  }
  return [...nodes, { type: "text", value: text.slice(end) }];
}

function linkPapers(node: Node, verified: ReadonlySet<string>): Node[] {
  if (node.type === "text") return linkIds(node.value ?? "", verified);
  if (node.type === "link") {
    const id = AS_ADDRESS.exec(node.url ?? "")?.[1];
    // Any other link is left for the renderer, which shows it as plain text.
    return [id && verified.has(id) ? paperLink(id, textOf(node)) : node];
  }
  if (!node.children) return [node];
  return [{ ...node, children: node.children.flatMap((child) => linkPapers(child, verified)) }];
}

/** Remark plugin: a link to a VERIFIED arXiv id, and such an id written as
 * text, become links under our scheme; the second kind has no words of its
 * own. An unverified id stays as it was written (DECISIONS.md 2026-07-08).
 * Working on the tree and not on the raw text keeps a link inside a link, or
 * inside code, from ever being written. */
export function remarkPaperLinks(verified: ReadonlySet<string>) {
  return (tree: Node) => {
    tree.children = (tree.children ?? []).flatMap((child) => linkPapers(child, verified));
  };
}

const plain = (text: string) =>
  ` ${text
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, " ")
    .trim()} `;

/** What a paper's link says. `words` are the answer's own and may be anything,
 * so they stand only when the paper's title holds them; otherwise the title
 * does. A number written with no words becomes the title too, unless the
 * answer already names the paper, as in "DARTree (2608.13524)": then it keeps
 * its number and nothing is said twice. */
export function paperLinkText({
  id,
  words,
  title,
  answer,
}: {
  id: string;
  words: string;
  title: string | undefined;
  answer: string;
}): string {
  if (!title) return words || id;
  if (words.trim()) return plain(title).includes(plain(words)) ? words : title;
  const name = title.split(":")[0];
  return plain(answer).includes(plain(name)) ? id : title;
}
