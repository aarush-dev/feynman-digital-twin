"use client";

import { useEffect, useRef } from "react";

interface AudioVisualizerProps {
  /** Whether a call is currently active (mic streaming). */
  active: boolean;
  /** Whether the assistant is currently speaking (playback). */
  speaking: boolean;
  /** Normalised audio level 0‒1 (from mic RMS or playback amplitude). */
  audioLevel: number;
}

/* ── colour palette ─────────────────────────────────────────────── */
const IDLE_RING = "rgba(63, 63, 70, 0.45)"; // zinc-700 / 45 %
const ACTIVE_RING = "rgba(245, 158, 11, "; // amber-500 – alpha appended
const SPEAKING_RING = "rgba(251, 191, 36, "; // amber-400 – alpha appended
const CENTER_INNER = "#18181b"; // zinc-900
const CENTER_OUTER = "#27272a"; // zinc-800
const GLOW_COLOR = "rgba(245, 158, 11, 0.12)"; // soft amber glow

/* ── constants ──────────────────────────────────────────────────── */
const SIZE = 280;
const HALF = SIZE / 2;
const NUM_RINGS = 5;
const BASE_RADIUS = 36;
const RING_GAP = 22;

export function AudioVisualizer({ active, speaking, audioLevel }: AudioVisualizerProps) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const rafRef = useRef<number>(0);
  /** Smoothed audio level (lerped) to avoid jitter. */
  const smoothLevel = useRef(0);
  /** Clock for animation phase. */
  const clock = useRef(0);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d")!;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = SIZE * dpr;
    canvas.height = SIZE * dpr;
    ctx.scale(dpr, dpr);

    let prev = performance.now();

    function draw(now: number) {
      const dt = (now - prev) / 1000; // seconds
      prev = now;
      clock.current += dt;

      // Smooth audio level towards target
      const target = audioLevel;
      smoothLevel.current += (target - smoothLevel.current) * Math.min(1, dt * 12);
      const level = smoothLevel.current;

      ctx.clearRect(0, 0, SIZE, SIZE);

      // ── ambient glow when active ──────────────────────────────
      if (active || speaking) {
        const glowRadius = HALF * (0.65 + level * 0.35);
        const glow = ctx.createRadialGradient(HALF, HALF, 0, HALF, HALF, glowRadius);
        glow.addColorStop(0, GLOW_COLOR);
        glow.addColorStop(1, "transparent");
        ctx.fillStyle = glow;
        ctx.fillRect(0, 0, SIZE, SIZE);
      }

      // ── concentric rings ──────────────────────────────────────
      for (let i = NUM_RINGS - 1; i >= 0; i--) {
        const t = clock.current;
        const ringIndex = i + 1;
        const baseR = BASE_RADIUS + i * RING_GAP;

        let radius: number;
        let strokeColor: string;
        let lineWidth: number;

        if (!active && !speaking) {
          // Idle: gentle breathing
          const breath = Math.sin(t * 1.2 + i * 0.5) * 0.5 + 0.5; // 0‒1
          radius = baseR + breath * 3;
          strokeColor = IDLE_RING;
          lineWidth = 1.2;
        } else if (speaking) {
          // Assistant speaking: rhythmic outward pulse
          const pulse = Math.sin(t * 4.0 - i * 0.7) * 0.5 + 0.5;
          const expand = pulse * level * 12;
          radius = baseR + expand;
          const alpha = 0.2 + pulse * 0.5;
          strokeColor = `${SPEAKING_RING}${alpha.toFixed(2)})`;
          lineWidth = 1.5 + pulse * level * 2;
        } else {
          // Active (user talking / listening)
          const wave = Math.sin(t * 3.0 + i * 0.9) * 0.5 + 0.5;
          const expand = level * 16 * wave;
          radius = baseR + expand;
          const alpha = 0.15 + level * 0.55 * wave;
          strokeColor = `${ACTIVE_RING}${alpha.toFixed(2)})`;
          lineWidth = 1.2 + level * 2.5 * wave;
        }

        // Optional ring wobble for organic feel
        ctx.beginPath();
        const segments = 120;
        for (let s = 0; s <= segments; s++) {
          const angle = (s / segments) * Math.PI * 2;
          const wobble =
            active || speaking
              ? Math.sin(angle * (3 + ringIndex) + t * 2) * level * 3
              : Math.sin(angle * 3 + t * 0.8 + i) * 0.8;
          const r = radius + wobble;
          const x = HALF + Math.cos(angle) * r;
          const y = HALF + Math.sin(angle) * r;
          if (s === 0) ctx.moveTo(x, y);
          else ctx.lineTo(x, y);
        }
        ctx.closePath();
        ctx.strokeStyle = strokeColor;
        ctx.lineWidth = lineWidth;
        ctx.stroke();
      }

      // ── centre circle with gradient ───────────────────────────
      const centerR = BASE_RADIUS - 6;
      const grad = ctx.createRadialGradient(HALF, HALF - 4, 0, HALF, HALF, centerR);
      grad.addColorStop(0, CENTER_OUTER);
      grad.addColorStop(1, CENTER_INNER);
      ctx.beginPath();
      ctx.arc(HALF, HALF, centerR, 0, Math.PI * 2);
      ctx.fillStyle = grad;
      ctx.fill();

      // Subtle inner ring highlight
      ctx.beginPath();
      ctx.arc(HALF, HALF, centerR, 0, Math.PI * 2);
      ctx.strokeStyle =
        active || speaking
          ? `rgba(245,158,11,${(0.25 + level * 0.35).toFixed(2)})`
          : "rgba(82,82,91,0.3)";
      ctx.lineWidth = 1.5;
      ctx.stroke();

      rafRef.current = requestAnimationFrame(draw);
    }

    rafRef.current = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(rafRef.current);
  }, [active, speaking, audioLevel]);

  return (
    <canvas
      ref={canvasRef}
      className="pointer-events-none"
      style={{ width: SIZE, height: SIZE }}
    />
  );
}
