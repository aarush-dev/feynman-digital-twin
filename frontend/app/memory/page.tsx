"use client";

import { useState, useMemo, useCallback } from "react";
import { useQuery } from "@tanstack/react-query";
import { Search, SlidersHorizontal } from "lucide-react";
import { useHydratedStore } from "@/lib/store";
import { fetchMemory } from "@/lib/api";
import type { MemoryFact, UmapPoint } from "@/lib/api";
import { FactList } from "@/components/memory/FactList";
import { EmbeddingMap } from "@/components/memory/EmbeddingMap";
import type { Point } from "@/components/memory/EmbeddingMap";
import { cn } from "@/lib/utils";

/** Filter category definition with color mapping. */
const FILTER_CATEGORIES = [
  { id: "semantic_user", label: "About you", color: "#f59e0b", bgClass: "bg-amber-500/15 text-amber-400 border-amber-500/30" },
  { id: "procedural", label: "Preferences", color: "#22c55e", bgClass: "bg-green-500/15 text-green-400 border-green-500/30" },
  { id: "episodic", label: "Past conversations", color: "#06b6d4", bgClass: "bg-cyan-500/15 text-cyan-400 border-cyan-500/30" },
  { id: "knowledge", label: "Feynman Knowledge", color: "#a855f7", bgClass: "bg-purple-500/15 text-purple-400 border-purple-500/30" },
] as const;

type CategoryId = (typeof FILTER_CATEGORIES)[number]["id"];

export default function MemoryPage() {
  const userId = useHydratedStore((s) => s.userId);

  // Filter state
  const [activeCategories, setActiveCategories] = useState<Set<CategoryId>>(
    new Set(["semantic_user", "procedural", "episodic"]),
  );
  const [confidenceThreshold, setConfidenceThreshold] = useState(0);
  const [searchQuery, setSearchQuery] = useState("");

  // Whether knowledge is toggled on — drives query params
  const includeKnowledge = activeCategories.has("knowledge");

  const { data, isLoading, error } = useQuery({
    queryKey: ["memory", userId, includeKnowledge],
    queryFn: () => fetchMemory(userId!, includeKnowledge),
    enabled: !!userId,
  });

  const toggleCategory = useCallback((id: CategoryId) => {
    setActiveCategories((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }, []);

  // Filter facts by active categories, confidence, and search
  const filteredFacts = useMemo(() => {
    if (!data?.facts) return [];
    const search = searchQuery.toLowerCase().trim();
    return data.facts.filter((f: MemoryFact) => {
      if (!activeCategories.has(f.category as CategoryId)) return false;
      if (f.confidence < confidenceThreshold / 100) return false;
      if (search && !f.fact_text.toLowerCase().includes(search)) return false;
      return true;
    });
  }, [data?.facts, activeCategories, confidenceThreshold, searchQuery]);

  // Build the combined UMAP points from both user facts and knowledge nodes
  const filteredPoints: Point[] = useMemo(() => {
    const allUmap: UmapPoint[] = [...(data?.umap ?? [])];

    // Merge knowledge nodes when toggled on
    if (includeKnowledge && data?.knowledge_nodes) {
      allUmap.push(...data.knowledge_nodes);
    }

    const search = searchQuery.toLowerCase().trim();
    return allUmap
      .filter((p) => {
        if (!activeCategories.has(p.category as CategoryId)) return false;
        const conf = p.confidence ?? 1;
        if (conf < confidenceThreshold / 100) return false;
        if (search) {
          const text = (p.fact_text ?? p.label ?? "").toLowerCase();
          if (!text.includes(search)) return false;
        }
        return true;
      })
      .map((p) => ({
        id: p.id,
        x: p.x,
        y: p.y,
        category: p.category,
        label: p.label,
        fact_text: p.fact_text,
        confidence: p.confidence,
        access_count: p.access_count,
      }));
  }, [data?.umap, data?.knowledge_nodes, activeCategories, confidenceThreshold, searchQuery, includeKnowledge]);

  return (
    <div className="mx-auto max-w-6xl w-full px-4 py-8">
      <header className="mb-6">
        <h1 className="text-2xl font-semibold tracking-tight">Memory</h1>
        <p className="text-sm text-zinc-400 mt-1">
          What the twin remembers about you across sessions. Facts are extracted at session
          end and embedded for semantic recall on every turn.
        </p>
      </header>

      {/* ── Filter toolbar ── */}
      <div className="mb-6 rounded-lg border border-zinc-800 bg-zinc-900/50 p-4 space-y-4">
        <div className="flex items-center gap-2 text-xs text-zinc-500 font-medium uppercase tracking-wider">
          <SlidersHorizontal className="h-3.5 w-3.5" />
          Filters
        </div>

        {/* Category toggles */}
        <div className="flex flex-wrap gap-2">
          {FILTER_CATEGORIES.map((cat) => {
            const active = activeCategories.has(cat.id);
            return (
              <button
                key={cat.id}
                onClick={() => toggleCategory(cat.id)}
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-medium transition-all",
                  active
                    ? cat.bgClass
                    : "border-zinc-700 bg-zinc-900 text-zinc-500 hover:text-zinc-300 hover:border-zinc-600",
                )}
              >
                <span
                  className={cn(
                    "h-2 w-2 rounded-full transition-opacity",
                    !active && "opacity-40",
                  )}
                  style={{ background: cat.color }}
                />
                {cat.label}
              </button>
            );
          })}
        </div>

        {/* Confidence slider + search row */}
        <div className="flex flex-col sm:flex-row gap-4">
          {/* Confidence slider */}
          <div className="flex items-center gap-3 flex-1 min-w-0">
            <label className="text-xs text-zinc-500 whitespace-nowrap">
              Min confidence
            </label>
            <input
              type="range"
              min={0}
              max={100}
              step={1}
              value={confidenceThreshold}
              onChange={(e) => setConfidenceThreshold(Number(e.target.value))}
              className="flex-1 h-1.5 appearance-none rounded-full bg-zinc-700 accent-amber-500 cursor-pointer [&::-webkit-slider-thumb]:appearance-none [&::-webkit-slider-thumb]:h-3.5 [&::-webkit-slider-thumb]:w-3.5 [&::-webkit-slider-thumb]:rounded-full [&::-webkit-slider-thumb]:bg-amber-500 [&::-webkit-slider-thumb]:border-0 [&::-webkit-slider-thumb]:shadow-md"
            />
            <span className="text-xs text-amber-400 font-mono w-9 text-right">
              {confidenceThreshold}%
            </span>
          </div>

          {/* Search box */}
          <div className="relative flex-1 min-w-0 max-w-xs">
            <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 h-3.5 w-3.5 text-zinc-500" />
            <input
              type="text"
              placeholder="Search facts…"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              className="w-full rounded-md border border-zinc-700 bg-zinc-800 pl-8 pr-3 py-1.5 text-sm text-zinc-200 placeholder:text-zinc-500 focus:outline-none focus:ring-1 focus:ring-amber-500/50 focus:border-amber-500/50"
            />
          </div>
        </div>

        {/* Active filter summary */}
        {data && (
          <div className="text-xs text-zinc-600">
            Showing {filteredFacts.length} of {data.facts.length} facts
            {includeKnowledge && data.knowledge_nodes
              ? ` · ${filteredPoints.length} points on map (incl. ${data.knowledge_nodes.length} knowledge nodes)`
              : ` · ${filteredPoints.length} points on map`}
          </div>
        )}
      </div>

      {isLoading && <p className="text-zinc-500">Loading memory…</p>}
      {error && <p className="text-red-400">Error: {(error as Error).message}</p>}

      {data && (
        <div className="grid gap-6 md:grid-cols-[1fr_1fr]">
          <FactList facts={filteredFacts} />
          <EmbeddingMap points={filteredPoints} />
        </div>
      )}

      {data?.session_summaries && data.session_summaries.length > 0 && (
        <section className="mt-8">
          <h2 className="text-lg font-semibold mb-3">Recent session summaries</h2>
          <ul className="space-y-2">
            {data.session_summaries.map((s) => (
              <li
                key={s.id}
                className="rounded-lg border border-zinc-800 bg-zinc-900 p-3 text-sm"
              >
                <div className="flex justify-between text-xs text-zinc-500 mb-1">
                  <span>{new Date(s.started_at).toLocaleString()}</span>
                  <span className="text-amber-400">{s.era}</span>
                </div>
                <p className="text-zinc-200">{s.summary}</p>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
