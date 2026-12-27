"use client";

import Link from "next/link";
import { createContext, useContext, useMemo } from "react";
import ReactMarkdown, { defaultUrlTransform, type Components } from "react-markdown";
import remarkGfm from "remark-gfm";

import { usePaperDetail } from "@/hooks/use-paper-detail";
import { CITATION_SCHEME, paperLinkText, remarkPaperLinks } from "@/lib/paper-mentions";

/** Where a paper named in an answer opens. The page decides, as it does for a
 * list's cards: the demo opens it in place, beside the chat. */
export interface PaperLink {
  href: (arxivId: string) => string;
  /** For a page that following the link would leave, chat and all. */
  newTab?: boolean;
  /** Called as the paper opens in place, for whatever covers the reader. */
  onOpen?: () => void;
}

interface MessageMarkdownProps {
  text: string;
  verifiedPaperIds: ReadonlySet<string>;
  paperLink: PaperLink;
}

/** The answer a link sits in, for `paperLinkText`. A context, because the
 * renderers below must not change with each piece of text that arrives. */
const AnswerText = createContext("");

function CitationLink({
  paperId,
  words,
  paperLink: { href, newTab, onOpen },
}: {
  paperId: string;
  words: string;
  paperLink: PaperLink;
}) {
  const answer = useContext(AnswerText);
  const title = usePaperDetail(paperId).data?.title;
  return (
    <Link
      href={href(paperId)}
      title={title}
      {...(newTab ? { target: "_blank", rel: "noopener noreferrer" } : { onClick: onOpen })}
      className="text-machine-accent decoration-machine-accent/40 hover:decoration-machine-accent font-medium break-words underline underline-offset-2 transition-colors motion-reduce:transition-none"
    >
      {paperLinkText({ id: paperId, words, title, answer })}
    </Link>
  );
}

/** Block styles for the tags an answer uses. Preflight strips paragraph
 * margins and list bullets, so without these a multi-paragraph answer ran
 * together as one block and a list lost its markers. Styling only: each
 * override renders the same allow-listed tag react-markdown would. */
const BLOCKS: Components = {
  // An image is a request to whatever host the answer names, with whatever the
  // answer put in the address. Its words are kept; nothing is fetched.
  img: ({ alt }) => <span>{alt}</span>,
  p: ({ children }) => <p className="[&:not(:first-child)]:mt-3">{children}</p>,
  ul: ({ children }) => <ul className="mt-2 list-disc space-y-1 pl-5">{children}</ul>,
  ol: ({ children }) => <ol className="mt-2 list-decimal space-y-1 pl-5">{children}</ol>,
  li: ({ children }) => <li className="marker:text-machine-muted pl-0.5">{children}</li>,
  strong: ({ children }) => <strong className="font-semibold">{children}</strong>,
  code: ({ children }) => (
    <code className="bg-machine-2 rounded px-1 py-px font-mono text-[12.5px]">{children}</code>
  ),
  // Fits the panel when it can, and scrolls in place when it has too many
  // columns, so the conversation itself never moves sideways.
  table: ({ children }) => (
    <div className="mt-3 overflow-x-auto">
      <table className="w-full border-collapse text-left text-[13px] leading-snug">
        {children}
      </table>
    </div>
  ),
  th: ({ children }) => (
    <th className="border-machine-line border-b py-1.5 pr-3 font-semibold last:pr-0">{children}</th>
  ),
  td: ({ children }) => (
    <td className="border-machine-line border-b py-1.5 pr-3 align-top last:pr-0">{children}</td>
  ),
  h1: ({ children }) => <p className="mt-4 font-semibold first:mt-0">{children}</p>,
  h2: ({ children }) => <p className="mt-4 font-semibold first:mt-0">{children}</p>,
  h3: ({ children }) => <p className="mt-3 font-semibold first:mt-0">{children}</p>,
};

function citationUrlTransform(url: string, verifiedPaperIds: ReadonlySet<string>): string {
  // react-markdown's defaultUrlTransform allow-lists http(s)/irc(s)/mailto/
  // xmpp and drops everything else (including our synthetic scheme) — this
  // is the one, explicit exception, everything else still goes through the
  // library's own safe-URL check. The scheme is only ours when the id is: an
  // answer can write `[x](citation:anything)` itself.
  const isOurs =
    url.startsWith(CITATION_SCHEME) && verifiedPaperIds.has(url.slice(CITATION_SCHEME.length));
  return isOurs ? url : defaultUrlTransform(url);
}

/** react-markdown + remark-gfm, NO rehype-raw, `skipHtml: true`, NO
 * `dangerouslySetInnerHTML` — hostile HTML in answer text (e.g. a
 * prompt-injection attempt echoed back from fenced, untrusted corpus
 * content, §6) is never parsed as markup, only ever as inert text. This
 * holds by construction: there is no code path in this component capable of
 * turning a string into a DOM element other than react-markdown's own
 * allow-listed tag renderers below. */
export function MessageMarkdown({ text, verifiedPaperIds, paperLink }: MessageMarkdownProps) {
  // Memoized: a new `a` each render is a new component type, and React would
  // replace every link in the answer with each word that arrives.
  const components = useMemo<Components>(
    () => ({
      ...BLOCKS,
      a: ({ href, children }) =>
        href?.startsWith(CITATION_SCHEME) ? (
          <CitationLink
            paperId={href.slice(CITATION_SCHEME.length)}
            words={typeof children === "string" ? children : ""}
            paperLink={paperLink}
          />
        ) : (
          // Any other link the answer text happens to contain (e.g. a URL
          // quoted from untrusted, fenced corpus content, §5/§6) renders as
          // plain text: no link askRAG didn't construct itself. It may break
          // anywhere, or one long address would set the width of a table.
          <span className="[overflow-wrap:anywhere]">{children}</span>
        ),
    }),
    [paperLink],
  );

  return (
    <div className="text-machine-text text-[14px] leading-relaxed">
      <AnswerText value={text}>
        <ReactMarkdown
          remarkPlugins={[remarkGfm, [remarkPaperLinks, verifiedPaperIds]]}
          skipHtml
          urlTransform={(url) => citationUrlTransform(url, verifiedPaperIds)}
          components={components}
        >
          {text}
        </ReactMarkdown>
      </AnswerText>
      {/* §6c: every answer carries this label, unconditionally. */}
      <div className="text-machine-muted mt-3 font-mono text-[9.5px] tracking-wide uppercase">
        AI-generated
      </div>
    </div>
  );
}
