"use client";

import { useQuery } from "@tanstack/react-query";
import { fetchTimeline } from "@/lib/api";
import { useTwinStore, useHydratedStore } from "@/lib/store";
import { EraSlider } from "@/components/timeline/EraSlider";
import { EraCard } from "@/components/timeline/EraCard";

export default function TimelinePage() {
  const era = useHydratedStore((s) => s.era) ?? "default";
  const setEra = useTwinStore((s) => s.setEra);
  const { data, isLoading, error } = useQuery({
    queryKey: ["timeline"],
    queryFn: fetchTimeline,
  });

  return (
    <div className="mx-auto max-w-5xl w-full px-4 py-8">
      <header className="mb-6">
        <h1 className="text-2xl font-semibold tracking-tight">Timeline</h1>
        <p className="text-sm text-zinc-400 mt-1">
          Pick a moment in Feynman's life. The twin will only retrieve sources from on or
          before that era, and adopt the voice of that period.
        </p>
      </header>

      {isLoading && <p className="text-zinc-500">Loading timeline…</p>}
      {error && <p className="text-red-400">Error: {(error as Error).message}</p>}

      {data?.eras && (
        <>
          <EraSlider eras={data.eras} current={era} onSelect={setEra} />
          <div className="mt-8 grid gap-4 md:grid-cols-2">
            {data.eras.map((e) => (
              <EraCard key={e.era_id} era={e} active={e.era_id === era} onSelect={() => setEra(e.era_id)} />
            ))}
          </div>
        </>
      )}
    </div>
  );
}
