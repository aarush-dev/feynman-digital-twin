"use client";

import { cn } from "@/lib/utils";
import type { Era } from "@/lib/api";

interface Props {
  era: Era;
  active: boolean;
  onSelect: () => void;
}

export function EraCard({ era, active, onSelect }: Props) {
  return (
    <button
      onClick={onSelect}
      className={cn(
        "text-left rounded-lg border p-4 transition",
        active
          ? "border-amber-500 bg-amber-500/5"
          : "border-zinc-800 bg-zinc-900/50 hover:border-zinc-700",
      )}
    >
      <div className="flex items-baseline justify-between mb-1">
        <h3 className="font-semibold">{era.label}</h3>
        <span className="text-xs text-zinc-500">
          {era.start_year}–{era.end_year}
        </span>
      </div>
      <p className="text-sm text-zinc-400 whitespace-pre-line line-clamp-4">
        {era.persona_block || "Default — no temporal restriction."}
      </p>
      {era.source_count != null && (
        <div className="mt-2 text-xs text-zinc-500">
          {era.source_count} source{era.source_count === 1 ? "" : "s"} available
        </div>
      )}
    </button>
  );
}
