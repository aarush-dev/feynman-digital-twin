"use client";

import { useState } from "react";
import { cn } from "@/lib/utils";
import type { MemoryFact } from "@/lib/api";

const CATEGORIES = [
  { id: "semantic_user", label: "About you" },
  { id: "procedural", label: "Preferences" },
  { id: "episodic", label: "Past conversations" },
] as const;

interface Props {
  facts: MemoryFact[];
}

export function FactList({ facts }: Props) {
  const [tab, setTab] = useState<(typeof CATEGORIES)[number]["id"]>("semantic_user");
  const visible = facts.filter((f) => f.category === tab);

  return (
    <section className="rounded-lg border border-zinc-800 bg-zinc-900/50 p-4">
      <div className="flex gap-1 mb-3 border-b border-zinc-800">
        {CATEGORIES.map((c) => {
          const count = facts.filter((f) => f.category === c.id).length;
          return (
            <button
              key={c.id}
              onClick={() => setTab(c.id)}
              className={cn(
                "px-3 py-1.5 text-sm font-medium border-b-2 transition",
                tab === c.id
                  ? "border-amber-500 text-amber-400"
                  : "border-transparent text-zinc-500 hover:text-zinc-300",
              )}
            >
              {c.label}{" "}
              <span className="text-xs text-zinc-600">({count})</span>
            </button>
          );
        })}
      </div>

      {visible.length === 0 ? (
        <p className="text-sm text-zinc-500 py-4">No facts in this category yet.</p>
      ) : (
        <ul className="space-y-2">
          {visible.map((f) => (
            <li
              key={f.id}
              className={cn(
                "rounded-md border p-2.5 text-sm",
                f.superseded_by
                  ? "border-zinc-800 bg-zinc-950 text-zinc-500 line-through"
                  : "border-zinc-700 bg-zinc-900 text-zinc-100",
              )}
            >
              <div>{f.fact_text}</div>
              <div className="mt-1 flex gap-3 text-xs text-zinc-500">
                <span>conf {(f.confidence * 100).toFixed(0)}%</span>
                <span>seen {f.access_count}×</span>
                <span title={f.last_accessed_at}>
                  {new Date(f.last_accessed_at).toLocaleDateString()}
                </span>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
