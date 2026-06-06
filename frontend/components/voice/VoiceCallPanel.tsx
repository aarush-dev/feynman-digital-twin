"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AnimatePresence, motion } from "framer-motion";
import {
  ArrowLeft,
  ChevronDown,
  ChevronUp,
  Mic,
  MicOff,
  Phone,
  PhoneOff,
} from "lucide-react";
import Link from "next/link";
import { cn } from "@/lib/utils";
import { backendUrl } from "@/lib/api";
import { useTwinStore, useHydratedStore } from "@/lib/store";
import { usePCMStream } from "@/components/voice/usePCMStream";
import { AudioVisualizer } from "./AudioVisualizer";

/* ── types ──────────────────────────────────────────────────────── */

type CallState = "idle" | "connecting" | "active";

interface TranscriptEntry {
  role: string;
  text: string;
  ts: string;
}

/* ── helpers ────────────────────────────────────────────────────── */

function formatTimer(seconds: number): string {
  const m = Math.floor(seconds / 60)
    .toString()
    .padStart(2, "0");
  const s = (seconds % 60).toString().padStart(2, "0");
  return `${m}:${s}`;
}

const STATUS_LABELS: Record<CallState, string> = {
  idle: "Tap to call",
  connecting: "Connecting…",
  active: "Listening…",
};

/* ── component ──────────────────────────────────────────────────── */

export function VoiceCallPanel() {
  const userId = useHydratedStore((s) => s.userId);
  const sessionId = useTwinStore((s) => s.sessionId);
  const era = useHydratedStore((s) => s.era) ?? "default";
  const setSession = useTwinStore((s) => s.setSession);
  const setVoiceActive = useTwinStore((s) => s.setVoiceActive);

  const [callState, setCallState] = useState<CallState>("idle");
  const [muted, setMuted] = useState(false);
  const [transcript, setTranscript] = useState<TranscriptEntry[]>([]);
  const [audioLevel, setAudioLevel] = useState(0);
  const [speaking, setSpeaking] = useState(false);
  const [yourTurn, setYourTurn] = useState(false);
  const [expandTranscript, setExpandTranscript] = useState(true);
  const [elapsed, setElapsed] = useState(0);

  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const transcriptEndRef = useRef<HTMLDivElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);

  // Partial transcript tracking — refs for accumulation, state for live display
  const partialUserRef = useRef<string>("");
  const partialAsstRef = useRef<string>("");
  const [liveUser, setLiveUser] = useState("");
  const [liveAsst, setLiveAsst] = useState("");

  const wsUrl = useMemo(() => {
    const http = backendUrl("/api/voice/ws");
    return http.replace(/^http/, "ws");
  }, []);

  /* ── voice stream ─────────────────────────────────────────────── */

  const voice = usePCMStream({
    onAudio: (pcm) => {
      const view = new Int16Array(pcm);
      let sum = 0;
      for (let i = 0; i < view.length; i++) sum += (view[i] / 32768) ** 2;
      const rms = Math.sqrt(sum / view.length);
      setAudioLevel(Math.min(1, rms * 4));
      // Clear "Your turn" as soon as meaningful audio is detected from the user
      if (rms > 0.008) {
        setYourTurn(false);
      }
    },
    onTranscript: (role, text, _partial) => {
      if (role === "assistant") {
        setSpeaking(true);
        setYourTurn(false);
        partialAsstRef.current += text;
        setLiveAsst(partialAsstRef.current);
      }
      if (role === "user") {
        setYourTurn(false);
        partialUserRef.current += text;
        setLiveUser(partialUserRef.current);
      }
    },
    onTurnComplete: () => {
      // Commit whatever accumulated in the partial buffers to the transcript list
      const userText = partialUserRef.current.trim();
      const asstText = partialAsstRef.current.trim();
      const now = new Date().toISOString();
      setTranscript((prev) => {
        const next = [...prev];
        if (userText) next.push({ role: "You", text: userText, ts: now });
        if (asstText) next.push({ role: "Feynman", text: asstText, ts: now });
        return next;
      });
      partialUserRef.current = "";
      partialAsstRef.current = "";
      setLiveUser("");
      setLiveAsst("");
      setSpeaking(false);
      setYourTurn(true);
    },
    onInterrupted: () => {
      // User barged in — Feynman stops mid-sentence, playback already flushed
      setSpeaking(false);
      setYourTurn(false);
      // Commit any partial assistant text that was spoken before interruption
      const spokenSoFar = partialAsstRef.current.trim();
      if (spokenSoFar) {
        setTranscript((prev) => [
          ...prev,
          { role: "Feynman", text: spokenSoFar + " [interrupted]", ts: new Date().toISOString() },
        ]);
      }
      partialAsstRef.current = "";
      setLiveAsst("");
    },
    onSession: (id) => {
      if (!sessionId) setSession(id);
    },
    onError: (e) => {
      console.error("voice error:", e);
      handleEndCall();
    },
  });

  /* ── call lifecycle ───────────────────────────────────────────── */

  const handleStartCall = useCallback(async () => {
    if (!userId) return;
    setCallState("connecting");
    setTranscript([]);
    setElapsed(0);
    partialUserRef.current = "";
    partialAsstRef.current = "";
    setLiveUser("");
    setLiveAsst("");

    try {
      await voice.start({ userId, sessionId, era, wsUrl });
      setCallState("active");
      setVoiceActive(true);

      // Start timer
      timerRef.current = setInterval(() => {
        setElapsed((e) => e + 1);
      }, 1000);
    } catch {
      setCallState("idle");
    }
  }, [userId, sessionId, era, wsUrl, voice, setVoiceActive]);

  const handleEndCall = useCallback(async () => {
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    await voice.stop();
    setVoiceActive(false);
    setCallState("idle");
    setSpeaking(false);
    setYourTurn(false);
    setAudioLevel(0);
  }, [voice, setVoiceActive]);

  const handleToggleMute = useCallback(() => {
    // Toggle audio track enabled state
    streamRef.current?.getAudioTracks().forEach((t) => {
      t.enabled = muted; // if currently muted, unmute
    });
    setMuted((m) => !m);
  }, [muted]);

  // Clean up on unmount
  useEffect(() => {
    return () => {
      if (timerRef.current) clearInterval(timerRef.current);
    };
  }, []);

  // Auto-scroll transcript on committed entries or live text updates
  useEffect(() => {
    transcriptEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [transcript, liveUser, liveAsst]);

  /* ── status label ─────────────────────────────────────────────── */

  const statusText =
    callState === "active"
      ? speaking
        ? "Feynman is speaking…"
        : yourTurn
          ? "Your turn — go ahead"
          : "Listening…"
      : STATUS_LABELS[callState];

  /* ── loading state ────────────────────────────────────────────── */

  if (!userId) {
    return (
      <div className="flex flex-1 items-center justify-center text-zinc-500 text-sm">
        Loading…
      </div>
    );
  }

  /* ── render ───────────────────────────────────────────────────── */

  return (
    <div className="relative flex flex-col h-[calc(100vh-53px)] overflow-hidden bg-zinc-950">
      {/* Radial gradient background */}
      <div
        className="pointer-events-none absolute inset-0"
        style={{
          background:
            callState !== "idle"
              ? "radial-gradient(ellipse at 50% 40%, rgba(245,158,11,0.06) 0%, transparent 60%)"
              : "radial-gradient(ellipse at 50% 40%, rgba(63,63,70,0.15) 0%, transparent 60%)",
        }}
      />

      {/* ── top bar ─────────────────────────────────────────────── */}
      <motion.div
        className="relative z-10 flex items-center justify-between px-4 py-3"
        initial={{ opacity: 0, y: -10 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.4 }}
      >
        <Link
          href="/"
          className="flex items-center gap-1.5 text-sm text-zinc-500 hover:text-zinc-300 transition-colors"
        >
          <ArrowLeft className="h-4 w-4" />
          <span>Back</span>
        </Link>

        <AnimatePresence>
          {callState !== "idle" && (
            <motion.span
              className="font-mono text-sm text-zinc-400 tabular-nums"
              initial={{ opacity: 0, scale: 0.8 }}
              animate={{ opacity: 1, scale: 1 }}
              exit={{ opacity: 0, scale: 0.8 }}
            >
              {formatTimer(elapsed)}
            </motion.span>
          )}
        </AnimatePresence>

        <span className="rounded-full bg-zinc-800/60 px-3 py-1 text-xs text-amber-400 font-medium backdrop-blur-sm">
          {era}
        </span>
      </motion.div>

      {/* ── centre hero ─────────────────────────────────────────── */}
      <div className="relative z-10 flex flex-1 flex-col items-center justify-center px-4 min-h-0">
        <motion.div
          className="flex flex-col items-center gap-4"
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.6, delay: 0.1 }}
        >
          <h1 className="text-3xl font-semibold tracking-tight text-zinc-100">
            Richard Feynman
          </h1>
          <p className="text-sm text-zinc-500">Physicist · Caltech</p>
        </motion.div>

        {/* Visualizer */}
        <motion.div
          className="my-6"
          initial={{ opacity: 0, scale: 0.9 }}
          animate={{ opacity: 1, scale: 1 }}
          transition={{ duration: 0.6, delay: 0.2 }}
        >
          <AudioVisualizer
            active={callState === "active" && !speaking}
            speaking={speaking}
            audioLevel={audioLevel}
          />
        </motion.div>

        {/* Status */}
        <AnimatePresence mode="wait">
          <motion.p
            key={statusText}
            className={cn(
              "text-sm font-medium",
              callState === "idle"
                ? "text-zinc-500"
                : yourTurn
                  ? "text-emerald-400/90"
                  : "text-amber-400/80",
            )}
            initial={{ opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: -6 }}
            transition={{ duration: 0.25 }}
          >
            {statusText}
          </motion.p>
        </AnimatePresence>

        {/* ── idle: big call button ──────────────────────────────── */}
        <AnimatePresence>
          {callState === "idle" && (
            <motion.button
              className="mt-10 flex items-center gap-3 rounded-full bg-emerald-600 px-8 py-4 text-lg font-semibold text-white shadow-lg shadow-emerald-600/20 hover:bg-emerald-500 active:scale-95 transition-all"
              onClick={handleStartCall}
              initial={{ opacity: 0, scale: 0.85 }}
              animate={{ opacity: 1, scale: 1 }}
              exit={{ opacity: 0, scale: 0.85 }}
              transition={{ duration: 0.3 }}
              whileHover={{ scale: 1.04 }}
              whileTap={{ scale: 0.96 }}
            >
              <Phone className="h-5 w-5" />
              Call
            </motion.button>
          )}
        </AnimatePresence>
      </div>

      {/* ── transcript area ─────────────────────────────────────── */}
      <AnimatePresence>
        {callState !== "idle" && expandTranscript && (
          <motion.div
            className="relative z-10 mx-4 mb-2 max-h-[25vh] overflow-y-auto rounded-2xl bg-zinc-950/60 backdrop-blur-xl border border-zinc-800/50 px-4 py-3"
            initial={{ opacity: 0, y: 30, height: 0 }}
            animate={{ opacity: 1, y: 0, height: "auto" }}
            exit={{ opacity: 0, y: 30, height: 0 }}
            transition={{ duration: 0.35 }}
          >
            {transcript.length === 0 && !liveUser && !liveAsst ? (
              <p className="text-xs text-zinc-600 italic text-center py-2">
                Live captions will appear here…
              </p>
            ) : (
              <div className="space-y-2">
                {transcript.map((entry, i) => (
                  <motion.div
                    key={`${entry.ts}-${i}`}
                    className="flex gap-2 text-sm"
                    initial={{ opacity: 0, x: -8 }}
                    animate={{ opacity: 1, x: 0 }}
                    transition={{ duration: 0.25 }}
                  >
                    <span
                      className={cn(
                        "shrink-0 font-semibold text-xs mt-0.5",
                        entry.role === "You" ? "text-zinc-400" : "text-amber-400",
                      )}
                    >
                      {entry.role}
                    </span>
                    <span className="text-zinc-300 leading-relaxed">{entry.text}</span>
                  </motion.div>
                ))}
                {/* Live partial text — streams in as Gemini transcribes */}
                {liveUser && (
                  <div className="flex gap-2 text-sm opacity-60">
                    <span className="shrink-0 font-semibold text-xs mt-0.5 text-zinc-400">You</span>
                    <span className="text-zinc-400 leading-relaxed italic">{liveUser}</span>
                  </div>
                )}
                {liveAsst && (
                  <div className="flex gap-2 text-sm opacity-80">
                    <span className="shrink-0 font-semibold text-xs mt-0.5 text-amber-400">Feynman</span>
                    <span className="text-zinc-300 leading-relaxed">{liveAsst}</span>
                  </div>
                )}
                <div ref={transcriptEndRef} />
              </div>
            )}
          </motion.div>
        )}
      </AnimatePresence>

      {/* ── control bar ─────────────────────────────────────────── */}
      <AnimatePresence>
        {callState !== "idle" && (
          <motion.div
            className="relative z-10 flex items-center justify-center gap-6 px-4 py-5 pb-8"
            initial={{ opacity: 0, y: 20 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 20 }}
            transition={{ duration: 0.35 }}
          >
            {/* Transcript toggle */}
            <button
              className="flex h-12 w-12 items-center justify-center rounded-full bg-zinc-800/70 text-zinc-400 hover:bg-zinc-700/70 hover:text-zinc-200 transition-all backdrop-blur-sm"
              onClick={() => setExpandTranscript((v) => !v)}
              title={expandTranscript ? "Hide transcript" : "Show transcript"}
            >
              {expandTranscript ? (
                <ChevronDown className="h-5 w-5" />
              ) : (
                <ChevronUp className="h-5 w-5" />
              )}
            </button>

            {/* Mute toggle */}
            <motion.button
              className={cn(
                "flex h-16 w-16 items-center justify-center rounded-full text-white shadow-lg transition-all",
                muted
                  ? "bg-zinc-700 shadow-zinc-800/30"
                  : "bg-zinc-800/80 shadow-zinc-900/30 hover:bg-zinc-700",
              )}
              onClick={handleToggleMute}
              title={muted ? "Unmute" : "Mute"}
              whileTap={{ scale: 0.92 }}
            >
              {muted ? (
                <MicOff className="h-6 w-6 text-red-400" />
              ) : (
                <Mic className="h-6 w-6" />
              )}
            </motion.button>

            {/* End call */}
            <motion.button
              className="flex h-14 w-14 items-center justify-center rounded-full bg-red-600 text-white shadow-lg shadow-red-600/25 hover:bg-red-500 transition-all"
              onClick={handleEndCall}
              title="End call"
              whileTap={{ scale: 0.9 }}
            >
              <PhoneOff className="h-5 w-5" />
            </motion.button>
          </motion.div>
        )}
      </AnimatePresence>

      {/* Voice error overlay */}
      <AnimatePresence>
        {voice.error && (
          <motion.div
            className="absolute bottom-24 left-1/2 z-20 -translate-x-1/2 rounded-lg bg-red-950/80 border border-red-800/50 px-4 py-2 text-xs text-red-300 backdrop-blur-sm"
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            exit={{ opacity: 0, y: 10 }}
          >
            {voice.error}
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
