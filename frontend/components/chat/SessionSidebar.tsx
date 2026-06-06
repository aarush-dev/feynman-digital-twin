"use client";

import { useEffect, useState } from "react";
import { MessageSquare, Plus } from "lucide-react";
import { cn } from "@/lib/utils";
import { fetchSessions, type SessionSummary } from "@/lib/api";
import { Button } from "@/components/ui/button";

interface Props {
  userId: string;
  activeSessionId: string | null;
  onSelectSession: (sessionId: string) => void;
  onNewSession: () => void;
  refreshKey: number;
}

function formatDate(iso: string) {
  const d = new Date(iso);
  const now = new Date();
  const diffDays = Math.floor((now.getTime() - d.getTime()) / 86400000);
  if (diffDays === 0) return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  if (diffDays === 1) return "Yesterday";
  if (diffDays < 7) return d.toLocaleDateString([], { weekday: "short" });
  return d.toLocaleDateString([], { month: "short", day: "numeric" });
}

export function SessionSidebar({ userId, activeSessionId, onSelectSession, onNewSession, refreshKey }: Props) {
  const [sessions, setSessions] = useState<SessionSummary[]>([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    if (!userId) return;
    setLoading(true);
    fetchSessions(userId)
      .then(setSessions)
      .catch(() => setSessions([]))
      .finally(() => setLoading(false));
  }, [userId, refreshKey]);

  return (
    <aside className="w-56 shrink-0 flex flex-col border-r border-zinc-800 bg-zinc-950">
      <div className="px-3 py-3 border-b border-zinc-800">
        <Button variant="outline" size="sm" className="w-full gap-2" onClick={onNewSession}>
          <Plus className="h-3.5 w-3.5" /> New session
        </Button>
      </div>

      <div className="flex-1 overflow-y-auto py-2 space-y-0.5 px-2">
        {loading && (
          <p className="text-xs text-zinc-600 px-2 py-4 text-center">Loading…</p>
        )}
        {!loading && sessions.length === 0 && (
          <p className="text-xs text-zinc-600 px-2 py-4 text-center">No sessions yet</p>
        )}
        {sessions.map((sess) => {
          const isActive = sess.id === activeSessionId;
          return (
            <button
              key={sess.id}
              onClick={() => onSelectSession(sess.id)}
              className={cn(
                "w-full text-left rounded-lg px-2.5 py-2 text-xs transition-colors",
                isActive
                  ? "bg-zinc-800 text-zinc-100"
                  : "text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200",
              )}
            >
              <div className="flex items-center gap-1.5 mb-0.5">
                <MessageSquare className="h-3 w-3 shrink-0 opacity-60" />
                <span className="font-medium truncate">
                  {sess.era === "default" ? "General" : sess.era}
                </span>
                <span className="ml-auto shrink-0 opacity-50">{formatDate(sess.started_at)}</span>
              </div>
              {sess.rolling_summary ? (
                <p className="truncate opacity-50 pl-4">{sess.rolling_summary}</p>
              ) : (
                <p className="opacity-40 pl-4">{sess.turn_count} turn{sess.turn_count !== 1 ? "s" : ""}</p>
              )}
            </button>
          );
        })}
      </div>
    </aside>
  );
}
