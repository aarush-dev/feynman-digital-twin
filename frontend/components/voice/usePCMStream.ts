"use client";

import { useCallback, useEffect, useRef, useState } from "react";

interface VoiceCallbacks {
  onAudio?: (pcm: ArrayBuffer) => void; // captured 16kHz frames going OUT
  onTranscript?: (role: "user" | "assistant", text: string, partial: boolean) => void;
  onTurnComplete?: (citations: unknown[]) => void;
  onInterrupted?: () => void; // user barged in; playback flushed
  onToolCall?: (name: string, args: Record<string, unknown>) => void;
  onSession?: (sessionId: string) => void;
  onError?: (err: string) => void;
}

interface OpenOptions {
  userId: string;
  sessionId: string | null;
  era: string;
  wsUrl: string;
}

function b64encode(buf: ArrayBuffer): string {
  const bytes = new Uint8Array(buf);
  let s = "";
  const chunk = 0x8000;
  for (let i = 0; i < bytes.length; i += chunk) {
    s += String.fromCharCode.apply(null, Array.from(bytes.subarray(i, i + chunk)));
  }
  return btoa(s);
}

function b64decode(b64: string): ArrayBuffer {
  const bin = atob(b64);
  const buf = new ArrayBuffer(bin.length);
  const view = new Uint8Array(buf);
  for (let i = 0; i < bin.length; i++) view[i] = bin.charCodeAt(i);
  return buf;
}

export function usePCMStream(cb: VoiceCallbacks) {
  const [active, setActive] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const wsRef = useRef<WebSocket | null>(null);
  const inCtxRef = useRef<AudioContext | null>(null);
  const outCtxRef = useRef<AudioContext | null>(null);
  const captureNodeRef = useRef<AudioWorkletNode | null>(null);
  const playbackNodeRef = useRef<AudioWorkletNode | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  // True while stop() is executing so ws.onclose knows it was intentional.
  const stoppingRef = useRef(false);

  const stop = useCallback(async () => {
    stoppingRef.current = true;
    try {
      wsRef.current?.send(JSON.stringify({ type: "hangup" }));
    } catch {}
    wsRef.current?.close();
    wsRef.current = null;
    try {
      captureNodeRef.current?.disconnect();
    } catch {}
    captureNodeRef.current = null;
    try {
      playbackNodeRef.current?.disconnect();
    } catch {}
    playbackNodeRef.current = null;
    streamRef.current?.getTracks().forEach((t) => t.stop());
    streamRef.current = null;
    try {
      await inCtxRef.current?.close();
    } catch {}
    inCtxRef.current = null;
    try {
      await outCtxRef.current?.close();
    } catch {}
    outCtxRef.current = null;
    setActive(false);
    stoppingRef.current = false;
  }, []);

  const start = useCallback(
    async (opts: OpenOptions) => {
      try {
        setError(null);

        // Capture context (browser default sample rate). Worklet downsamples to 16k.
        const inCtx = new AudioContext();
        inCtxRef.current = inCtx;
        await inCtx.audioWorklet.addModule("/audio-capture-worklet.js");

        // Playback context at Gemini Live's 24 kHz output rate.
        const outCtx = new AudioContext({ sampleRate: 24000 });
        outCtxRef.current = outCtx;
        await outCtx.audioWorklet.addModule("/audio-playback-worklet.js");

        const stream = await navigator.mediaDevices.getUserMedia({
          audio: { echoCancellation: true, noiseSuppression: true, channelCount: 1 },
        });
        streamRef.current = stream;
        const source = inCtx.createMediaStreamSource(stream);

        const capture = new AudioWorkletNode(inCtx, "capture-worklet", {
          processorOptions: { targetRate: 16000, frameMs: 20 },
        });
        captureNodeRef.current = capture;
        source.connect(capture);
        // Capture worklet does not produce audible output; do NOT connect to destination.

        const playback = new AudioWorkletNode(outCtx, "playback-worklet");
        playbackNodeRef.current = playback;
        playback.connect(outCtx.destination);

        const ws = new WebSocket(opts.wsUrl);
        wsRef.current = ws;
        ws.binaryType = "arraybuffer";

        ws.onopen = () => {
          ws.send(
            JSON.stringify({
              type: "config",
              user_id: opts.userId,
              session_id: opts.sessionId,
              era: opts.era,
            }),
          );
          capture.port.onmessage = (e) => {
            const pcm = e.data as ArrayBuffer;
            cb.onAudio?.(pcm);
            if (ws.readyState === WebSocket.OPEN) {
              // Resume capture context if the browser suspended it (autoplay policy).
              if (inCtxRef.current?.state === "suspended") {
                inCtxRef.current.resume().catch(() => {});
              }
              ws.send(JSON.stringify({ type: "audio", data: b64encode(pcm) }));
            }
          };
        };

        ws.onmessage = (e) => {
          try {
            const msg = JSON.parse(e.data);
            if (msg.type === "audio") {
              const ab = b64decode(msg.data);
              playback.port.postMessage(ab, [ab]);
            } else if (msg.type === "interrupted") {
              playback.port.postMessage("flush");
              cb.onInterrupted?.();
            } else if (msg.type === "text") {
              cb.onTranscript?.(msg.role, msg.text, !!msg.partial);
            } else if (msg.type === "turn_complete") {
              cb.onTurnComplete?.(msg.citations || []);
            } else if (msg.type === "tool_call") {
              cb.onToolCall?.(msg.name, msg.args || {});
            } else if (msg.type === "session") {
              cb.onSession?.(msg.session_id);
            } else if (msg.type === "error") {
              setError(msg.error || "voice error");
              cb.onError?.(msg.error || "voice error");
            }
          } catch (err) {
            console.warn("ws parse error", err);
          }
        };

        ws.onerror = () => {
          setError("voice websocket error");
          cb.onError?.("voice websocket error");
        };

        ws.onclose = () => {
          setActive(false);
          // If the close was not triggered by stop(), the backend dropped the
          // connection (session expired, go_away, etc.).  Notify the UI so it
          // can reset callState out of "active" and show the user what happened.
          if (!stoppingRef.current) {
            const msg = "Voice session ended — tap End and start a new call";
            setError(msg);
            cb.onError?.(msg);
          }
        };

        setActive(true);
      } catch (e) {
        const msg = (e as Error).message ?? String(e);
        setError(msg);
        cb.onError?.(msg);
        await stop();
      }
    },
    [cb, stop],
  );

  useEffect(() => () => void stop(), [stop]);

  return { start, stop, active, error };
}
