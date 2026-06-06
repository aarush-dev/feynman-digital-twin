"use client";

import { cn } from "@/lib/utils";
import type { Era } from "@/lib/api";

interface Props {
  eras: Era[];
  current: string;
  onSelect: (eraId: string) => void;
}

export function EraSlider({ eras, current, onSelect }: Props) {
  const min = 1918;
  const max = 1988;
  const range = max - min;
  return (
    <div className="rounded-lg border border-zinc-800 bg-zinc-900/50 p-4">
      <div className="relative h-16">
        <div className="absolute left-0 right-0 top-1/2 h-px bg-zinc-700" />
        {eras
          .filter((e) => e.era_id !== "default")
          .map((e, i) => {
            const center = ((e.start_year + e.end_year) / 2 - min) / range;
            const width = (e.end_year - e.start_year) / range;
            const active = e.era_id === current;
            const isEven = i % 2 === 0;
            return (
              <button
                key={e.era_id}
                onClick={() => onSelect(e.era_id)}
                className={cn(
                  "absolute -translate-x-1/2 rounded px-2 py-1 text-xs font-medium transition",
                  isEven ? "top-1/2 -translate-y-full mb-1" : "top-1/2 mt-1",
                  active
                    ? "bg-amber-500 text-zinc-950 ring-2 ring-amber-400"
                    : "bg-zinc-800 text-zinc-300 hover:bg-zinc-700",
                )}
                style={{ left: `${center * 100}%`, minWidth: `${Math.max(width * 100, 8)}%` }}
                title={`${e.start_year}–${e.end_year}`}
              >
                {e.label}
              </button>
            );
          })}
      </div>
      <div className="mt-2 flex justify-between text-xs text-zinc-500">
        <span>{min}</span>
        <span>{max}</span>
      </div>
      <div className="mt-3 flex items-center justify-between">
        <span className="text-xs text-zinc-500">
          Active era: <span className="text-amber-400 font-medium">{current}</span>
        </span>
        <button
          className="text-xs text-zinc-400 hover:text-zinc-200 underline-offset-2 hover:underline"
          onClick={() => onSelect("default")}
        >
          Reset to full lifetime
        </button>
      </div>
    </div>
  );
}
