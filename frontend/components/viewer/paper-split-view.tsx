"use client";

import { useState } from "react";
import { useAgentSessionStore } from "@/stores/agent-session-store";
import { useViewerStore } from "@/stores/viewer-store";
import { useViewerPaper } from "@/hooks/use-viewer-paper";
import { ArxivPdfFrame } from "@/components/viewer/arxiv-pdf-frame";
import { CitedExcerptsPane } from "@/components/viewer/cited-excerpts-pane";
import { cn } from "@/lib/utils";
import { arxivAbsUrl } from "@/lib/arxiv-links";

const EMPTY_CHUNK_IDS: readonly string[] = [];

/** Layout + header for the #29 viewer region: `arxiv-pdf-frame.tsx` (reading
 * surface) | `cited-excerpts-pane.tsx` (what the agent cited), under a
 * header that D-3 (DECISIONS.md) requires ALWAYS show the abs-page link and
 * an "open on arXiv" button (§6b link-back) — regardless of which D9 rung
 * the PDF pane is on, even mid-load or on a 404. Mounted by `app/demo/page.tsx`
 * only when `viewer-store`'s `paper` is set; reads that store plus
 * `agent-session-store`'s citation capture (#29 wiring gap) directly, no
 * props — the same region-composition role as `chat-panel.tsx`. */
export function PaperSplitView() {
  const paper = useViewerStore((state) => state.paper);
  const page = useViewerStore((state) => state.page);
  const setPaper = useViewerStore((state) => state.setPaper);
  const setPage = useViewerStore((state) => state.setPage);
  const chunkIds = useAgentSessionStore((state) =>
    paper ? (state.citationsByPaper.get(paper) ?? EMPTY_CHUNK_IDS) : EMPTY_CHUNK_IDS,
  );

  // Corpus first, citation graph second (use-viewer-paper.ts): the
  // dashboard links works we cite but never held, and their PDFs are
  // arXiv's to serve either way. `isError` now means neither record
  // exists, which is the only case with nothing to render.
  const { data, isPending, isError } = useViewerPaper(paper, chunkIds);
  // Stacked layout only (the region narrower than `@2xl`): the pane is a
  // bottom disclosure there. Open to start with, because there are excerpts
  // only for a paper the agent just drew on, and they are why the reader came;
  // capped low, so the PDF (the reading surface, D9) keeps most of the screen.
  // Side by side, it is the docked right column and this flag does nothing.
  const [excerptsOpen, setExcerptsOpen] = useState(true);

  if (!paper) return null;

  const absUrl = arxivAbsUrl(paper, data?.version);
  const excerpts = data?.excerpts ?? [];

  return (
    // `@container`: the PDF|excerpts split keys on THIS region's width
    // (`@2xl:` = 672px of it), not the viewport's. With the rail and the agent
    // docked, a 1440px window leaves the viewer 756px: a 260px pane fits
    // beside the PDF there, and widens once the region can spare it.
    <div className="@container bg-paper flex h-full min-w-0 flex-col">
      <div className="border-line bg-panel flex flex-col gap-1 border-b px-4 py-3 sm:px-5">
        <div className="flex items-center gap-2.5">
          <button
            type="button"
            onClick={() => setPaper(null)}
            className="text-muted hover:text-ink -ml-2 flex h-9 items-center px-2 font-mono text-[11px]"
          >
            ← corpus
          </button>
          <span className="bg-teal-soft text-teal-ink rounded px-1.5 py-0.5 font-mono text-[10.5px]">
            {/* §6b pins the PDF to a version; what a reader needs from that is
                WHICH version they're reading, not the word "pinned". */}
            {data?.version ? `version ${data.version.replace(/^v/, "")}` : "latest version"}
          </span>
        </div>
        <h2 className="text-ink font-serif text-[18px] leading-tight font-semibold">
          {isPending ? "Loading…" : (data?.title ?? `Paper ${paper}`)}
        </h2>
        {/* Clamped: on a phone the header is what the PDF has to fit under,
            and a full affiliation list pushed the first page below the
            fold. The full string is a hover away. */}
        {data?.authors && (
          <p className="text-muted line-clamp-1 text-[12px] sm:line-clamp-2" title={data.authors}>
            {data.authors}
          </p>
        )}
        <div className="text-muted mt-1 flex flex-wrap items-center gap-x-1.5 gap-y-1 text-[12px]">
          {/* Each field guards itself: a cited work we never held can be
              missing a year or a category, and an unguarded separator would
              leave a stray "·" where the value should be. */}
          {data?.year && (
            <>
              <span>{data.year}</span>
              <span>·</span>
            </>
          )}
          {data?.primary_category && (
            <>
              <span className="bg-teal-soft text-teal-ink rounded px-1.5 py-0.5 font-mono text-[10.5px]">
                {data.primary_category}
              </span>
              <span>·</span>
            </>
          )}
          {/* §6b: the abs-page link + "open on arXiv" CTA are ALWAYS present
              (D-3) — even before paper-detail resolves or if it 404s, since
              `paper` (the arxiv id) alone is enough to build both URLs. */}
          <a
            href={absUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="text-teal-ink hover:underline"
          >
            abs page ↗
          </a>
          <a
            href={absUrl}
            target="_blank"
            rel="noopener noreferrer"
            className="border-teal-ink text-teal-ink hover:bg-teal-soft ml-1 rounded border px-2 py-0.5 font-mono text-[10.5px]"
          >
            open on arXiv ↗
          </a>
        </div>
      </div>

      {/* h-full (not just flex-1): a CSS grid's implicit row auto-sizes to
          its tallest item's content by default, which would let the PDF
          pane's many stacked pages grow the row (and the whole document)
          instead of scrolling internally — h-full pins the row to the
          flex parent's remaining height so each grid item's own
          overflow-auto region is what scrolls. */}
      {/* No excerpts, no pane: the PDF takes the whole region. Most papers
          have none, and with the agent off none ever do. Narrower than
          `@2xl` the pane is a second ROW that folds to its header. */}
      <div
        className={cn(
          "grid h-full min-h-0 flex-1 grid-cols-1",
          excerpts.length > 0 && "grid-rows-[1fr_auto] @2xl:grid-cols-[1fr_260px] @2xl:grid-rows-1 @4xl:grid-cols-[1fr_320px]",
        )}
      >
        {isPending ? (
          <div className="text-surround-text flex h-full items-center justify-center bg-surround font-mono text-[11px]">
            loading…
          </div>
        ) : isError ? (
          <div className="text-surround-text flex h-full items-center justify-center bg-surround p-6 text-center font-mono text-[11px]">
            Couldn&apos;t load this paper. We hold no record of arXiv:{paper}.
          </div>
        ) : (
          // `key={paper}`: a fresh mount per paper resets ALL local rung/scroll
          // state (arxiv-pdf-frame.tsx) cleanly — a fallback chosen for one
          // paper must not stick to the next. Simpler and lint-clean versus an
          // effect that calls setState synchronously on `idv` change.
          <ArxivPdfFrame key={paper} arxivId={paper} version={data?.version ?? null} page={page} />
        )}
        {/* ONE pane instance in both layouts: it mints DOM ids per chunk for
            its section jump-links, and a second copy would make
            getElementById pick whichever rendered first. */}
        {excerpts.length > 0 && (
          <section className="border-line bg-panel flex min-h-0 flex-col border-t @2xl:border-t-0 @2xl:border-l">
            <button
              type="button"
              onClick={() => setExcerptsOpen((open) => !open)}
              aria-expanded={excerptsOpen}
              className="text-muted hover:text-ink flex h-11 shrink-0 items-center gap-2 px-3.5 font-mono text-[10.5px] font-semibold tracking-[0.12em] uppercase @2xl:hidden"
            >
              Cited excerpts
              <span className="bg-teal-soft text-teal-ink rounded px-1.5 py-0.5 text-[10.5px]">
                {excerpts.length}
              </span>
              <span aria-hidden="true" className="ml-auto">
                {excerptsOpen ? "▾" : "▴"}
              </span>
            </button>
            <div
              className={cn(
                // Expanded, THIS box scrolls: its height is content-driven up to
                // the cap, so the pane's own `h-full` has no definite parent to
                // resolve against and its overflow would never trigger. Docked,
                // the row has a real height and the pane scrolls itself.
                "min-h-0 flex-1 overflow-y-auto @2xl:block @2xl:max-h-none @2xl:overflow-visible",
                excerptsOpen ? "max-h-[22vh]" : "hidden @2xl:block",
              )}
            >
              <CitedExcerptsPane
                excerpts={excerpts}
                excerptsTruncated={data?.excerpts_truncated ?? false}
                onJumpToPage={(target) => setPage(target)}
              />
            </div>
          </section>
        )}
      </div>
    </div>
  );
}
