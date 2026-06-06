"use client";

import { useState, useMemo, useCallback, useEffect, type ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { BookOpen, Brain } from "lucide-react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import type { ChatTurn, Citation } from "@/lib/api";

interface Props {
  turn: ChatTurn;
  /** Open the citation drawer with all citations, optionally scrolled to a 1-based index. */
  onShowCitations: (c: Citation[], scrollTo?: number) => void;
}

/** Extract unique `[N]` citation markers referenced in the message text. */
function parseCitedIndices(text: string): number[] {
  const matches = text.matchAll(/\[(\d+)\]/g);
  const set = new Set<number>();
  for (const m of matches) {
    set.add(parseInt(m[1], 10));
  }
  return Array.from(set).sort((a, b) => a - b);
}

export function MessageBubble({ turn, onShowCitations }: Props) {
  const isUser = turn.role === "user";
  const isThinking = !isUser && !!turn.thinking;
  const isStreaming = !isUser && !turn.content;
  // Start open while streaming; user can toggle afterward
  const [thinkingOpen, setThinkingOpen] = useState(true);

  // Auto-close thinking once content starts streaming
  useEffect(() => {
    if (turn.content && turn.content.length > 0) {
      setThinkingOpen(false);
    }
  }, [turn.content]);

  // Parse which citation indices are actually referenced in the text
  const citedIndices = useMemo(
    () => (turn.content ? parseCitedIndices(turn.content) : []),
    [turn.content],
  );

  const totalCitations = turn.citations?.length ?? 0;
  const citedCount = citedIndices.length;

  // Click handler for inline [N] markers
  const handleInlineCitationClick = useCallback(
    (index: number) => {
      if (turn.citations) {
        onShowCitations(turn.citations, index);
      }
    },
    [turn.citations, onShowCitations],
  );

  /**
   * Custom ReactMarkdown component that intercepts `[N]` patterns in text nodes
   * and renders them as clickable citation badges.
   */
  const markdownComponents = useMemo(() => {
    // Split text on [N] patterns and return an array of text + clickable badges
    function renderTextWithCitations(text: string): ReactNode[] {
      const parts: ReactNode[] = [];
      // Split around [digit(s)] patterns, capturing the full match and the number
      const regex = /\[(\d+)\]/g;
      let lastIndex = 0;
      let match: RegExpExecArray | null;

      while ((match = regex.exec(text)) !== null) {
        // Text before the match
        if (match.index > lastIndex) {
          parts.push(text.slice(lastIndex, match.index));
        }
        const num = parseInt(match[1], 10);
        // Only make it clickable if we have citations
        if (turn.citations && num >= 1 && num <= turn.citations.length) {
          parts.push(
            <button
              key={`cit-${match.index}`}
              onClick={() => handleInlineCitationClick(num)}
              className="inline-flex items-center justify-center text-amber-400 hover:text-amber-300 font-mono text-[0.65rem] bg-amber-500/10 hover:bg-amber-500/20 rounded px-1 py-0.5 mx-0.5 transition-colors cursor-pointer align-baseline leading-none"
              title={`View source ${num}`}
            >
              {match[0]}
            </button>,
          );
        } else {
          parts.push(match[0]);
        }
        lastIndex = regex.lastIndex;
      }

      // Remaining text
      if (lastIndex < text.length) {
        parts.push(text.slice(lastIndex));
      }

      return parts;
    }

    return {
      // Override the text renderer to intercept [N] patterns
      p: ({ children, ...props }: React.ComponentProps<"p">) => {
        const processed = processChildren(children);
        return <p {...props}>{processed}</p>;
      },
      li: ({ children, ...props }: React.ComponentProps<"li">) => {
        const processed = processChildren(children);
        return <li {...props}>{processed}</li>;
      },
    };

    /** Recursively process children, replacing text nodes that contain [N]. */
    function processChildren(children: ReactNode): ReactNode {
      if (typeof children === "string") {
        return renderTextWithCitations(children);
      }
      if (Array.isArray(children)) {
        return children.map((child, idx) => {
          if (typeof child === "string") {
            return <span key={idx}>{renderTextWithCitations(child)}</span>;
          }
          return child;
        });
      }
      return children;
    }
  }, [turn.citations, handleInlineCitationClick]);

  return (
    <div className={cn("flex", isUser ? "justify-end" : "justify-start")}>
      <div
        className={cn(
          "max-w-2xl rounded-2xl px-4 py-3 text-sm leading-relaxed",
          isUser
            ? "bg-amber-500 text-zinc-950"
            : "bg-zinc-900 text-zinc-100 border border-zinc-800",
        )}
      >
        {isUser ? (
          <span>{turn.content}</span>
        ) : (
          <div className="prose prose-invert prose-sm max-w-none">
            {isThinking && (
              <details
                open={thinkingOpen}
                onToggle={(e) => setThinkingOpen((e.currentTarget as HTMLDetailsElement).open)}
                className="mb-3 not-prose"
              >
                <summary className="flex items-center gap-1.5 cursor-pointer text-xs text-zinc-500 hover:text-zinc-300 select-none list-none">
                  <Brain className="h-3 w-3 shrink-0" />
                  <span>Thinking</span>
                  {isStreaming && (
                    <span className="inline-flex gap-0.5 ml-1">
                      <span className="animate-bounce delay-0 h-1 w-1 rounded-full bg-zinc-500" />
                      <span className="animate-bounce delay-150 h-1 w-1 rounded-full bg-zinc-500" />
                      <span className="animate-bounce delay-300 h-1 w-1 rounded-full bg-zinc-500" />
                    </span>
                  )}
                </summary>
                <div className="mt-2 pl-3 border-l border-zinc-700 text-xs text-zinc-500 whitespace-pre-wrap font-mono leading-relaxed max-h-64 overflow-y-auto">
                  {turn.thinking}
                </div>
              </details>
            )}

            {isStreaming && !isThinking ? (
              <span className="inline-flex gap-0.5">
                <span className="animate-bounce delay-0 h-1.5 w-1.5 rounded-full bg-zinc-500" />
                <span className="animate-bounce delay-150 h-1.5 w-1.5 rounded-full bg-zinc-500" />
                <span className="animate-bounce delay-300 h-1.5 w-1.5 rounded-full bg-zinc-500" />
              </span>
            ) : (
              <ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>
                {turn.content || ""}
              </ReactMarkdown>
            )}

            {turn.citations && turn.citations.length > 0 && (
              <div className="mt-3 flex flex-wrap items-center gap-1.5">
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => onShowCitations(turn.citations!)}
                >
                  <BookOpen className="h-3 w-3" />
                  {citedCount > 0 ? (
                    <>
                      {citedCount} source{citedCount === 1 ? "" : "s"} cited
                    </>
                  ) : (
                    <>
                      {totalCitations} source{totalCitations === 1 ? "" : "s"}
                    </>
                  )}
                </Button>
                {citedCount > 0 && totalCitations > citedCount && (
                  <button
                    onClick={() => onShowCitations(turn.citations!)}
                    className="text-xs text-zinc-500 hover:text-zinc-300 transition-colors"
                  >
                    ({totalCitations} total retrieved)
                  </button>
                )}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
