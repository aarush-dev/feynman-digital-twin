"use client";

import { cn } from "@/lib/utils";

interface Props {
  children: React.ReactNode;
  shimmerWidth?: number;
  className?: string;
}

/** Magic UI-style shimmer text. Animation defined in globals.css. */
export function AnimatedShinyText({ children, shimmerWidth = 100, className }: Props) {
  return (
    <p
      style={
        {
          "--shiny-width": `${shimmerWidth}px`,
        } as React.CSSProperties
      }
      className={cn(
        "mx-auto max-w-md text-zinc-400/70",
        "animate-shiny-text bg-clip-text bg-no-repeat [background-position:0_0] [background-size:var(--shiny-width)_100%]",
        "bg-gradient-to-r from-transparent via-amber-300 via-50% to-transparent",
        className,
      )}
    >
      {children}
    </p>
  );
}
