"use client";

import Link from "next/link";
import { useEffect, useRef } from "react";
import { usePathname } from "next/navigation";
import { Atom, Brain, Clock, MessagesSquare, Phone } from "lucide-react";
import { cn } from "@/lib/utils";
import { useTwinStore } from "@/lib/store";
import { endSession } from "@/lib/api";

const links = [
  { href: "/", label: "Chat", icon: MessagesSquare },
  { href: "/voice", label: "Voice", icon: Phone },
  { href: "/memory", label: "Memory", icon: Brain },
  { href: "/timeline", label: "Timeline", icon: Clock },
];

export function Nav() {
  const pathname = usePathname();
  const sessionId = useTwinStore((s) => s.sessionId);
  const prevPathRef = useRef(pathname);

  useEffect(() => {
    const prev = prevPathRef.current;
    prevPathRef.current = pathname;
    // When navigating away from the chat page, end the current session
    if (prev === "/" && pathname !== "/" && sessionId) {
      endSession(sessionId).catch(() => {});
    }
  }, [pathname, sessionId]);

  return (
    <header className="border-b border-zinc-200 bg-white/80 backdrop-blur dark:border-zinc-800 dark:bg-zinc-950/80">
      <div className="mx-auto flex max-w-6xl items-center gap-6 px-4 py-3">
        <div className="flex items-center gap-2">
          <Atom className="h-5 w-5 text-amber-500" />
          <span className="font-semibold tracking-tight">Feynman · Digital Twin</span>
        </div>
        <nav className="flex gap-1">
          {links.map((l) => {
            const active = pathname === l.href;
            const Icon = l.icon;
            return (
              <Link
                key={l.href}
                href={l.href}
                className={cn(
                  "inline-flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium",
                  active
                    ? "bg-zinc-100 text-zinc-900 dark:bg-zinc-800 dark:text-zinc-50"
                    : "text-zinc-600 hover:bg-zinc-100 dark:text-zinc-400 dark:hover:bg-zinc-800",
                )}
              >
                <Icon className="h-4 w-4" />
                {l.label}
              </Link>
            );
          })}
        </nav>
      </div>
    </header>
  );
}
