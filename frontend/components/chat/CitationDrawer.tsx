"use client";

import { useState, useRef, useEffect } from "react";
import { X, ExternalLink, ChevronDown, Video, FileText } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import type { Citation } from "@/lib/api";

interface Props {
  citations: Citation[] | null;
  onClose: () => void;
  /** When set, auto-scroll to the citation at this 1-based index */
  scrollToIndex?: number | null;
}

/** Detect whether a URL points to YouTube. */
function isYouTubeUrl(url: string): boolean {
  return /youtube\.com|youtu\.be/i.test(url);
}

/** Truncate text to `max` chars, returning [truncated, wasTruncated]. */
function truncate(text: string, max: number): [string, boolean] {
  if (text.length <= max) return [text, false];
  return [text.slice(0, max).trimEnd() + "…", true];
}

export function CitationDrawer({ citations, onClose, scrollToIndex }: Props) {
  /** Track which snippet cards are expanded (by index). */
  const [expanded, setExpanded] = useState<Set<number>>(new Set());
  const listRef = useRef<HTMLUListElement>(null);

  // Auto-scroll to a specific citation when scrollToIndex changes
  useEffect(() => {
    if (scrollToIndex == null || !listRef.current) return;
    const el = listRef.current.children[scrollToIndex - 1] as HTMLElement | undefined;
    el?.scrollIntoView({ behavior: "smooth", block: "center" });
  }, [scrollToIndex]);

  if (!citations) return null;

  function toggle(i: number) {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(i)) next.delete(i);
      else next.add(i);
      return next;
    });
  }

  return (
    <div className="fixed inset-y-0 right-0 z-40 w-full max-w-md border-l border-zinc-800 bg-zinc-950/95 backdrop-blur p-4 overflow-y-auto">
      <div className="flex items-center justify-between mb-4">
        <h2 className="font-semibold">Sources ({citations.length})</h2>
        <Button variant="ghost" size="icon" onClick={onClose}>
          <X className="h-4 w-4" />
        </Button>
      </div>
      <ul ref={listRef} className="space-y-3">
        {citations.map((c, i) => {
          const isExpanded = expanded.has(i);
          const [preview, canExpand] = truncate(c.snippet, 120);
          const hasUrl = !!c.url;
          const isYT = hasUrl && isYouTubeUrl(c.url!);

          return (
            <li
              key={c.chunk_id}
              id={`citation-${i + 1}`}
              className={cn(
                "rounded-lg border border-zinc-800 bg-zinc-900 p-3 text-sm transition-colors",
                scrollToIndex === i + 1 && "ring-1 ring-amber-500/60",
              )}
            >
              {/* Header row: title + link */}
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <span className="text-amber-400 font-mono text-xs">[{i + 1}]</span>{" "}
                  <span className="font-medium">{c.title}</span>
                  {c.section && (
                    <div className="text-zinc-400 text-xs mt-0.5">{c.section}</div>
                  )}
                  {c.page != null && (
                    <div className="text-zinc-500 text-xs">p. {c.page}</div>
                  )}
                  {c.timestamp_start != null && (
                    <div className="text-zinc-500 text-xs">
                      @ {Math.floor(c.timestamp_start)}s
                    </div>
                  )}
                </div>

                {/* External link button — only show when URL exists */}
                {hasUrl && (
                  <a
                    href={c.url!}
                    target="_blank"
                    rel="noopener noreferrer"
                    className={cn(
                      "shrink-0 inline-flex items-center gap-1 text-xs font-medium rounded-md px-2 py-1 transition-colors",
                      isYT
                        ? "text-red-400 hover:text-red-300 hover:bg-red-500/10"
                        : "text-zinc-400 hover:text-amber-400 hover:bg-amber-500/10",
                    )}
                  >
                    {isYT ? (
                      <>
                        <Video className="h-3.5 w-3.5" />
                        Watch on YouTube
                      </>
                    ) : (
                      <ExternalLink className="h-4 w-4" />
                    )}
                  </a>
                )}
              </div>

              {/* Source info badge for citations without URLs */}
              {!hasUrl && (
                <div className="mt-1.5 inline-flex items-center gap-1 rounded-md bg-zinc-800/70 px-2 py-0.5 text-xs text-zinc-400">
                  <FileText className="h-3 w-3" />
                  <span className="font-medium">{c.title}</span>
                  {c.page != null && <span>· p. {c.page}</span>}
                </div>
              )}

              {/* Snippet with expand/collapse */}
              <div className="mt-2">
                <p className="text-zinc-300 text-xs leading-relaxed">
                  {isExpanded ? c.snippet : preview}
                </p>
                {canExpand && (
                  <button
                    onClick={() => toggle(i)}
                    className="mt-1 flex items-center gap-0.5 text-xs text-zinc-500 hover:text-zinc-300 transition-colors"
                  >
                    <ChevronDown
                      className={cn(
                        "h-3 w-3 transition-transform",
                        isExpanded && "rotate-180",
                      )}
                    />
                    {isExpanded ? "Show less" : "Show more"}
                  </button>
                )}
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
