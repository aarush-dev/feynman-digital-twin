"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Send, Mic, MicOff, Square, ChevronDown } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { useTwinStore, useHydratedStore } from "@/lib/store";
import {
  postChatStream,
  fetchTurns,
  endSession,
  type ChatTurn,
  type Citation,
  backendUrl,
} from "@/lib/api";
import { MessageBubble } from "./MessageBubble";
import { CitationDrawer } from "./CitationDrawer";
import { SessionSidebar } from "./SessionSidebar";
import { usePCMStream } from "@/components/voice/usePCMStream";
import { Marquee } from "@/components/magicui/marquee";
import { AnimatedShinyText } from "@/components/magicui/animated-shiny-text";

export function ChatPanel() {
  const userId = useHydratedStore((s) => s.userId);
  const sessionId = useTwinStore((s) => s.sessionId);
  const era = useHydratedStore((s) => s.era) ?? "default";
  const setSession = useTwinStore((s) => s.setSession);
  const setVoiceActive = useTwinStore((s) => s.setVoiceActive);

  const turns = useTwinStore((s) => s.currentTurns);
  const streaming = useTwinStore((s) => s.streaming);
  const setCurrentTurns = useTwinStore((s) => s.setCurrentTurns);
  const updateTurnContent = useTwinStore((s) => s.updateTurnContent);
  const updateTurnThinking = useTwinStore((s) => s.updateTurnThinking);
  const setTurnMeta = useTwinStore((s) => s.setTurnMeta);
  const setStreaming = useTwinStore((s) => s.setStreaming);
  const clearCurrentTurns = useTwinStore((s) => s.clearCurrentTurns);

  const [draft, setDraft] = useState("");
  const [drawerCitations, setDrawerCitations] = useState<Citation[] | null>(null);
  const [drawerScrollTo, setDrawerScrollTo] = useState<number | null>(null);
  const [sidebarRefreshKey, setSidebarRefreshKey] = useState(0);
  const [showScrollBtn, setShowScrollBtn] = useState(false);
  const scrollRef = useRef<HTMLDivElement | null>(null);
  const isCreatingSession = useRef(false);
  const abortRef = useRef<AbortController | null>(null);
  const atBottomRef = useRef(true);

  // Voice refs
  const voiceUserId = useRef<string | null>(null);
  const voiceAsstId = useRef<string | null>(null);
  const wsUrl = useMemo(() => {
    const http = backendUrl("/api/voice/ws");
    return http.replace(/^http/, "ws");
  }, []);

  // Load turns whenever sessionId changes (handles page refresh & sidebar click)
  useEffect(() => {
    if (!sessionId) {
      clearCurrentTurns();
      return;
    }
    if (isCreatingSession.current) {
      isCreatingSession.current = false;
      return;
    }
    fetchTurns(sessionId)
      .then(setCurrentTurns)
      .catch(() => clearCurrentTurns());
  }, [sessionId]);

  useEffect(() => {
    if (atBottomRef.current) {
      scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
    }
  }, [turns]);

  // Trigger memory extraction before the tab closes
  useEffect(() => {
    const handle = () => {
      if (sessionId) endSession(sessionId).catch(() => {});
    };
    window.addEventListener("beforeunload", handle);
    return () => window.removeEventListener("beforeunload", handle);
  }, [sessionId]);

  // Trigger memory extraction when tab is hidden (e.g. navigating away)
  useEffect(() => {
    const handleVisibilityChange = () => {
      if (document.hidden && sessionId && turns.length > 0) {
        endSession(sessionId).catch(() => {});
      }
    };
    document.addEventListener("visibilitychange", handleVisibilityChange);
    return () => document.removeEventListener("visibilitychange", handleVisibilityChange);
  }, [sessionId, turns.length]);

  const voice = usePCMStream({
    onTranscript: (role, text, partial) => {
      const refKey = role === "user" ? voiceUserId : voiceAsstId;
      let openId = refKey.current;
      if (!openId) {
        openId = crypto.randomUUID();
        refKey.current = openId;
        const current = useTwinStore.getState().currentTurns;
        useTwinStore.getState().setCurrentTurns([...current, { id: openId, role, content: text }]);
      } else {
        updateTurnContent(openId, text);
      }
      if (!partial) {
        if (role === "user") voiceUserId.current = null;
        else voiceAsstId.current = null;
      }
    },
    onTurnComplete: (citations) => {
      voiceUserId.current = null;
      const cits = citations as Citation[];
      const current = useTwinStore.getState().currentTurns;
      const last = [...current].reverse().find((t) => t.role === "assistant");
      if (last) {
        setTurnMeta(last.id, { citations: cits });
      }
      voiceAsstId.current = null;
    },
    onSession: (id) => {
      if (!sessionId) setSession(id);
    },
    onError: (e) => console.error("voice error:", e),
  });

  const stopGeneration = () => {
    abortRef.current?.abort();
    abortRef.current = null;
    setStreaming(false);
  };

  async function send() {
    const text = draft.trim();
    if (!text || streaming) return;
    setDraft("");
    setStreaming(true);

    const ac = new AbortController();
    abortRef.current = ac;

    const userTurnId = crypto.randomUUID();
    const asstId = crypto.randomUUID();

    if (!sessionId) {
      isCreatingSession.current = true;
    }

    useTwinStore.getState().setCurrentTurns([
      ...useTwinStore.getState().currentTurns,
      { id: userTurnId, role: "user", content: text },
      { id: asstId, role: "assistant", content: "", thinking: "" },
    ]);

    try {
      await postChatStream(
        { user_id: userId!, session_id: sessionId, message: text, era },
        (tok) => {
          updateTurnContent(asstId, tok);
        },
        (meta) => {
          if (meta.session_id && !sessionId) {
            setSession(meta.session_id);
            setSidebarRefreshKey((k) => k + 1);
          }
          setTurnMeta(asstId, { citations: meta.citations });
        },
        (newSessionId) => {
          // start event — session confirmed, refresh sidebar
          if (!sessionId) {
            setSession(newSessionId);
            setSidebarRefreshKey((k) => k + 1);
          }
        },
        (thoughtTok) => {
          updateTurnThinking(asstId, thoughtTok);
        },
        (doneData) => {
          // Attach used_citations (only the ones referenced with [N] in the text)
          if (doneData.used_citations) {
            setTurnMeta(asstId, { usedCitations: doneData.used_citations });
          }
        },
        ac.signal,
      );
    } catch (e) {
      if ((e as Error).name === "AbortError") {
        // User stopped — partial text preserved in store
        return;
      }
      setDraft(text);
      setTurnMeta(asstId, { content: `[chat failed: ${(e as Error).message}]`, thinking: undefined });
    } finally {
      abortRef.current = null;
      setStreaming(false);
      setSidebarRefreshKey((k) => k + 1);
    }
  }

  const handleSelectSession = useCallback(
    async (newSessionId: string) => {
      if (newSessionId === sessionId) return;
      // Extract facts from outgoing session before switching
      if (sessionId) endSession(sessionId).catch(() => {});
      setSession(newSessionId);
      // turns will reload via the useEffect on sessionId
    },
    [sessionId, setSession],
  );

  const handleNewSession = useCallback(() => {
    if (sessionId) {
      endSession(sessionId)
        .catch(() => {})
        .finally(() => setSidebarRefreshKey((k) => k + 1));
    }
    clearCurrentTurns();
    setSession(null);
  }, [sessionId, setSession, clearCurrentTurns]);

  if (!userId) {
    return (
      <div className="flex flex-1 items-center justify-center text-zinc-500 text-sm">
        Loading…
      </div>
    );
  }

  return (
    <div className="flex flex-1 overflow-hidden">
      <SessionSidebar
        userId={userId!}
        activeSessionId={sessionId}
        onSelectSession={handleSelectSession}
        onNewSession={handleNewSession}
        refreshKey={sidebarRefreshKey}
      />

      <div className="flex flex-1 flex-col min-w-0 relative">
        <div className="border-b border-zinc-800 px-4 py-2 text-xs text-zinc-500 flex items-center justify-between">
          <span>
            Era:{" "}
            <span className="text-amber-400 font-medium">{era}</span> · Session:{" "}
            <span className="font-mono">{sessionId?.slice(0, 8) ?? "new"}</span>
          </span>
        </div>

        <div
          ref={scrollRef}
          className="flex-1 overflow-y-auto px-4 py-6"
          onScroll={() => {
            const el = scrollRef.current;
            if (!el) return;
            const atBottom = el.scrollHeight - el.scrollTop - el.clientHeight < 100;
            atBottomRef.current = atBottom;
            setShowScrollBtn(!atBottom);
          }}
        >
          <div className="mx-auto max-w-3xl space-y-6">
            {turns.length === 0 && (
              <div className="text-center text-zinc-500 mt-12 space-y-6">
                <AnimatedShinyText className="text-xl">
                  &ldquo;What I cannot create, I do not understand.&rdquo;
                </AnimatedShinyText>
                <p className="text-sm">Ask Feynman about physics, life, or his own work.</p>
                <Marquee pauseOnHover className="[--duration:40s] mt-12 opacity-60">
                  {[
                    "Nobody really understands quantum mechanics.",
                    "There's plenty of room at the bottom.",
                    "The first principle is that you must not fool yourself.",
                    "I learned very early the difference between knowing the name of something and knowing something.",
                    "What I cannot create, I do not understand.",
                    "Physics isn't the most important thing. Love is.",
                  ].map((q, i) => (
                    <span
                      key={i}
                      className="text-sm italic text-zinc-500 px-4 whitespace-nowrap"
                    >
                      &ldquo;{q}&rdquo;
                    </span>
                  ))}
                </Marquee>
              </div>
            )}
            {turns.map((t) => (
              <MessageBubble key={t.id} turn={t} onShowCitations={(c, scrollTo) => { setDrawerCitations(c); setDrawerScrollTo(scrollTo ?? null); }} />
            ))}
          </div>
        </div>

        {showScrollBtn && (
          <button
            className="absolute bottom-20 right-6 z-10 flex h-8 w-8 items-center justify-center rounded-full bg-zinc-800 border border-zinc-700 text-zinc-400 hover:text-zinc-200 shadow-lg"
            onClick={() => {
              atBottomRef.current = true;
              setShowScrollBtn(false);
              scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight, behavior: "smooth" });
            }}
          >
            <ChevronDown className="h-4 w-4" />
          </button>
        )}

        <div className="border-t border-zinc-800 bg-zinc-950/80 backdrop-blur px-4 py-3">
          <div className="mx-auto flex max-w-3xl gap-2">
            <Button
              variant={voice.active ? "accent" : "outline"}
              size="icon"
              onClick={async () => {
                if (voice.active) {
                  await voice.stop();
                  setVoiceActive(false);
                } else {
                  await voice.start({ userId: userId!, sessionId, era, wsUrl });
                  setVoiceActive(true);
                }
              }}
              title={voice.active ? "Stop voice" : "Start voice"}
            >
              {voice.active ? <Mic className="h-4 w-4" /> : <MicOff className="h-4 w-4" />}
            </Button>
            <Input
              value={draft}
              onChange={(e) => setDraft(e.target.value)}
              placeholder="Ask Feynman a question…"
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void send();
                }
              }}
              disabled={streaming}
            />
            {streaming ? (
              <Button
                variant="outline"
                size="icon"
                onClick={stopGeneration}
                title="Stop generation"
                className="border-red-800 text-red-400 hover:bg-red-950"
              >
                <Square className="h-4 w-4 fill-current" />
              </Button>
            ) : (
              <Button onClick={send} disabled={streaming || !draft.trim()}>
                <Send className="h-4 w-4" />
              </Button>
            )}
          </div>
        </div>

        <CitationDrawer
          citations={drawerCitations}
          onClose={() => { setDrawerCitations(null); setDrawerScrollTo(null); }}
          scrollToIndex={drawerScrollTo}
        />
      </div>
    </div>
  );
}
