"use client";

import { useEffect } from "react";
import { create } from "zustand";
import { persist } from "zustand/middleware";
import type { ChatTurn } from "@/lib/api";

interface VoiceTranscriptEntry {
  role: string;
  text: string;
  ts: string;
}

interface TwinState {
  userId: string;
  sessionId: string | null;
  era: string;
  voiceActive: boolean;
  voiceTranscript: VoiceTranscriptEntry[];
  _hydrated: boolean;
  setSession: (id: string | null) => void;
  setEra: (era: string) => void;
  setVoiceActive: (v: boolean) => void;
  addVoiceTranscript: (entry: VoiceTranscriptEntry) => void;
  clearVoiceTranscript: () => void;
  resetUser: () => void;
  _ensureUserId: () => void;
  _markHydrated: () => void;
  currentTurns: ChatTurn[];
  streaming: boolean;
  setCurrentTurns: (turns: ChatTurn[]) => void;
  updateTurnContent: (id: string, delta: string) => void;
  updateTurnThinking: (id: string, delta: string) => void;
  setTurnMeta: (id: string, field: Partial<ChatTurn>) => void;
  setStreaming: (v: boolean) => void;
  clearCurrentTurns: () => void;
}

function newUserId(): string {
  return `u_${crypto.randomUUID().replace(/-/g, "").slice(0, 16)}`;
}

export const useTwinStore = create<TwinState>()(
  persist(
    (set, get) => ({
      userId: "",
      sessionId: null,
      era: "default",
      voiceActive: false,
      voiceTranscript: [],
      _hydrated: false,
      setSession: (id) => set({ sessionId: id }),
      setEra: (era) => set({ era }),
      setVoiceActive: (v) => set({ voiceActive: v }),
      addVoiceTranscript: (entry) =>
        set((s) => ({ voiceTranscript: [...s.voiceTranscript, entry] })),
      clearVoiceTranscript: () => set({ voiceTranscript: [] }),
      resetUser: () => set({ userId: newUserId(), sessionId: null }),
      _ensureUserId: () => {
        if (!get().userId) set({ userId: newUserId() });
      },
      _markHydrated: () => set({ _hydrated: true }),
      currentTurns: [],
      streaming: false,
      setCurrentTurns: (turns) => set({ currentTurns: turns }),
      updateTurnContent: (id, delta) =>
        set((s) => ({
          currentTurns: s.currentTurns.map((t) =>
            t.id === id ? { ...t, content: t.content + delta } : t,
          ),
        })),
      updateTurnThinking: (id, delta) =>
        set((s) => ({
          currentTurns: s.currentTurns.map((t) =>
            t.id === id ? { ...t, thinking: (t.thinking ?? "") + delta } : t,
          ),
        })),
      setTurnMeta: (id, field) =>
        set((s) => ({
          currentTurns: s.currentTurns.map((t) =>
            t.id === id ? { ...t, ...field } : t,
          ),
        })),
      setStreaming: (v) => set({ streaming: v }),
      clearCurrentTurns: () => set({ currentTurns: [] }),
    }),
    {
      name: "feynman-twin-state",
      partialize: (s) => ({ userId: s.userId, era: s.era, sessionId: s.sessionId }),
      onRehydrateStorage: () => (state) => {
        state?._markHydrated();
        state?._ensureUserId();
      },
    },
  ),
);

/** Call inside a client component to defer rendering until persisted state has loaded.
 *  This prevents server/client mismatches and the `userId === ""` race. */
export function useHydratedStore<T>(selector: (s: TwinState) => T): T | undefined {
  const value = useTwinStore(selector);
  const hydrated = useTwinStore((s) => s._hydrated);
  // run one-shot ensureUserId on first client paint (in case rehydrate noop'd)
  useEffect(() => {
    useTwinStore.getState()._ensureUserId();
  }, []);
  return hydrated ? value : undefined;
}
