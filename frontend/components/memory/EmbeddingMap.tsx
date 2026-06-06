"use client";

import { useMemo, useState, useCallback, useRef, useEffect } from "react";
import { motion, AnimatePresence } from "framer-motion";
import { cn } from "@/lib/utils";

export interface Point {
  id: string;
  x: number;
  y: number;
  category: string;
  label?: string;
  fact_text?: string;
  confidence?: number;
  access_count?: number;
}

const COLORS: Record<string, string> = {
  semantic_user: "#f59e0b",
  procedural: "#22c55e",
  episodic: "#06b6d4",
  knowledge: "#a855f7",
};

const CATEGORY_LABELS: Record<string, string> = {
  semantic_user: "About you",
  procedural: "Preferences",
  episodic: "Past conversations",
  knowledge: "Feynman Knowledge",
};

interface ScaledPoint extends Point {
  sx: number;
  sy: number;
}

export function EmbeddingMap({ points }: { points: Point[] }) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [hoveredId, setHoveredId] = useState<string | null>(null);
  const [tooltipPos, setTooltipPos] = useState({ x: 0, y: 0 });

  const w = 500;
  const h = 400;

  const scaled: ScaledPoint[] = useMemo(() => {
    if (points.length === 0) return [];
    const xs = points.map((p) => p.x);
    const ys = points.map((p) => p.y);
    const xmin = Math.min(...xs);
    const xmax = Math.max(...xs);
    const ymin = Math.min(...ys);
    const ymax = Math.max(...ys);
    const xrange = xmax - xmin || 1;
    const yrange = ymax - ymin || 1;
    const pad = 24;
    return points.map((p) => ({
      ...p,
      sx: pad + ((p.x - xmin) / xrange) * (w - 2 * pad),
      sy: pad + ((p.y - ymin) / yrange) * (h - 2 * pad),
    }));
  }, [points]);

  const handleMouseMove = useCallback(
    (e: React.MouseEvent) => {
      if (!containerRef.current) return;
      const rect = containerRef.current.getBoundingClientRect();
      setTooltipPos({
        x: e.clientX - rect.left,
        y: e.clientY - rect.top,
      });
    },
    [],
  );

  // Find the hovered/selected point for the tooltip
  const tooltipPoint = useMemo(() => {
    const id = hoveredId ?? selectedId;
    if (!id) return null;
    return scaled.find((p) => p.id === id) ?? null;
  }, [hoveredId, selectedId, scaled]);

  // Reset selection when points change (e.g., filter)
  useEffect(() => {
    setSelectedId(null);
    setHoveredId(null);
  }, [points]);

  return (
    <section className="rounded-lg border border-zinc-800 bg-zinc-900/50 p-4">
      <h3 className="text-sm font-semibold mb-3 text-zinc-300">Embedding map (UMAP-2D)</h3>
      {points.length === 0 ? (
        <div className="text-sm text-zinc-500 py-12 text-center">
          Not enough facts to project yet. Chat a bit and end the session.
        </div>
      ) : (
        <div ref={containerRef} className="relative" onMouseMove={handleMouseMove}>
          <svg
            width={w}
            height={h}
            viewBox={`0 0 ${w} ${h}`}
            className="w-full h-auto"
          >
            {/* Background */}
            <rect width={w} height={h} fill="#0a0a0a" rx={8} />

            {/* Subtle grid lines */}
            {[0.25, 0.5, 0.75].map((frac) => (
              <g key={frac} opacity={0.08}>
                <line x1={w * frac} y1={0} x2={w * frac} y2={h} stroke="#fff" />
                <line x1={0} y1={h * frac} x2={w} y2={h * frac} stroke="#fff" />
              </g>
            ))}

            {/* Glow filter */}
            <defs>
              {Object.entries(COLORS).map(([cat, color]) => (
                <filter key={cat} id={`glow-${cat}`} x="-50%" y="-50%" width="200%" height="200%">
                  <feGaussianBlur in="SourceGraphic" stdDeviation="3" result="blur" />
                  <feFlood floodColor={color} floodOpacity="0.4" />
                  <feComposite in2="blur" operator="in" />
                  <feMerge>
                    <feMergeNode />
                    <feMergeNode in="SourceGraphic" />
                  </feMerge>
                </filter>
              ))}
              <filter id="glow-selected" x="-50%" y="-50%" width="200%" height="200%">
                <feGaussianBlur in="SourceGraphic" stdDeviation="5" result="blur" />
                <feFlood floodColor="#f59e0b" floodOpacity="0.6" />
                <feComposite in2="blur" operator="in" />
                <feMerge>
                  <feMergeNode />
                  <feMergeNode in="SourceGraphic" />
                </feMerge>
              </filter>
            </defs>

            {/* Points */}
            {scaled.map((p, i) => {
              const isSelected = selectedId === p.id;
              const isHovered = hoveredId === p.id;
              const color = COLORS[p.category] ?? "#a1a1aa";
              const r = isSelected ? 10 : isHovered ? 8 : 6;

              return (
                <motion.circle
                  key={p.id}
                  cx={p.sx}
                  cy={p.sy}
                  fill={color}
                  stroke={isSelected ? "#fff" : "transparent"}
                  strokeWidth={isSelected ? 2 : 0}
                  filter={
                    isSelected
                      ? "url(#glow-selected)"
                      : `url(#glow-${p.category})`
                  }
                  className="cursor-pointer"
                  // Animate radius, opacity
                  initial={{ r: 0, opacity: 0 }}
                  animate={{
                    r,
                    opacity: isSelected || isHovered ? 1 : 0.85,
                  }}
                  transition={{
                    r: { type: "spring", stiffness: 300, damping: 20 },
                    opacity: {
                      delay: i * 0.008,
                      duration: 0.4,
                    },
                  }}
                  onMouseEnter={() => setHoveredId(p.id)}
                  onMouseLeave={() => setHoveredId(null)}
                  onClick={() => setSelectedId((prev) => (prev === p.id ? null : p.id))}
                />
              );
            })}
          </svg>

          {/* Floating tooltip */}
          <AnimatePresence>
            {tooltipPoint && (hoveredId || selectedId) && (
              <motion.div
                initial={{ opacity: 0, scale: 0.9 }}
                animate={{ opacity: 1, scale: 1 }}
                exit={{ opacity: 0, scale: 0.9 }}
                transition={{ duration: 0.15 }}
                className="pointer-events-none absolute z-10 max-w-64 rounded-lg border border-zinc-700/60 bg-zinc-900/90 backdrop-blur-xl shadow-2xl p-3"
                style={{
                  left: Math.min(tooltipPos.x + 12, (containerRef.current?.clientWidth ?? w) - 270),
                  top: tooltipPos.y - 10,
                }}
              >
                {/* Category badge */}
                <span
                  className="inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[0.65rem] font-semibold uppercase tracking-wider mb-2"
                  style={{
                    backgroundColor: `${COLORS[tooltipPoint.category] ?? "#a1a1aa"}20`,
                    color: COLORS[tooltipPoint.category] ?? "#a1a1aa",
                  }}
                >
                  <span
                    className="h-1.5 w-1.5 rounded-full"
                    style={{ background: COLORS[tooltipPoint.category] ?? "#a1a1aa" }}
                  />
                  {CATEGORY_LABELS[tooltipPoint.category] ?? tooltipPoint.category}
                </span>

                {/* Text / label */}
                <p className="text-xs text-zinc-200 leading-relaxed line-clamp-3">
                  {tooltipPoint.fact_text ?? tooltipPoint.label ?? tooltipPoint.id}
                </p>

                {/* Metadata row */}
                <div className="mt-2 flex gap-3 text-[0.65rem] text-zinc-500">
                  {tooltipPoint.confidence != null && (
                    <span>Confidence: {(tooltipPoint.confidence * 100).toFixed(0)}%</span>
                  )}
                  {tooltipPoint.access_count != null && (
                    <span>Seen {tooltipPoint.access_count}×</span>
                  )}
                </div>
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      )}

      {/* Legend */}
      <div className="mt-3 flex flex-wrap gap-3 text-xs text-zinc-500">
        {Object.entries(COLORS).map(([k, v]) => (
          <span key={k} className="flex items-center gap-1.5">
            <span className="inline-block h-2.5 w-2.5 rounded-full" style={{ background: v }} />
            {CATEGORY_LABELS[k] ?? k}
          </span>
        ))}
      </div>
    </section>
  );
}
