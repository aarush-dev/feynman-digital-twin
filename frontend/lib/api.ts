const BACKEND = process.env.NEXT_PUBLIC_BACKEND_URL || "http://localhost:8000";

export function backendUrl(path: string): string {
  return `${BACKEND}${path}`;
}

export async function fetchHealth(): Promise<{
  status: string;
  profile: string;
  text_model: string;
  live_audio_model: string;
  embedding_model: string;
}> {
  const r = await fetch(backendUrl("/api/health"));
  if (!r.ok) throw new Error("health check failed");
  return r.json();
}

export interface Citation {
  n?: number;
  chunk_id: string;
  title: string;
  section?: string;
  page?: number;
  timestamp_start?: number;
  timestamp_end?: number;
  url?: string;
  snippet: string;
  source_type?: string;
}

export interface ChatTurn {
  id: string;
  role: "user" | "assistant";
  content: string;
  thinking?: string;
  citations?: Citation[];
  usedCitations?: Citation[];
}

export interface ChatRequest {
  user_id: string;
  session_id: string | null;
  message: string;
  era?: string;
}

export async function postChatStream(
  req: ChatRequest,
  onToken: (t: string) => void,
  onMeta: (meta: { session_id: string; turn_id: string; citations: Citation[] }) => void,
  onStart?: (sessionId: string) => void,
  onThinking?: (t: string) => void,
  onDone?: (data: { used_citations?: Citation[] }) => void,
  signal?: AbortSignal,
): Promise<void> {
  const r = await fetch(backendUrl("/api/chat"), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(req),
    signal,
  });
  if (!r.ok || !r.body) {
    throw new Error(`chat failed: ${r.status}`);
  }
  const reader = r.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    const lines = buf.split("\n\n");
    buf = lines.pop() || "";
    for (const block of lines) {
      const line = block.trim();
      if (!line.startsWith("data:")) continue;
      const payload = line.slice(5).trim();
      if (!payload) continue;
      try {
        const data = JSON.parse(payload);
        if (data.type === "start") onStart?.(data.session_id);
        else if (data.type === "token") onToken(data.token);
        else if (data.type === "thinking") onThinking?.(data.token);
        else if (data.type === "meta") onMeta(data);
        else if (data.type === "done") { onDone?.(data); return; }
        else if (data.type === "error") throw new Error(data.error);
      } catch {
        // ignore malformed lines
      }
    }
  }
}

export interface SessionSummary {
  id: string;
  era: string;
  turn_count: number;
  started_at: string;
  ended_at: string | null;
  rolling_summary: string;
}

export async function fetchSessions(userId: string): Promise<SessionSummary[]> {
  const r = await fetch(backendUrl(`/api/chat/sessions/${userId}`));
  if (!r.ok) throw new Error("failed to fetch sessions");
  const data = await r.json();
  return data.sessions as SessionSummary[];
}

export async function fetchTurns(sessionId: string): Promise<ChatTurn[]> {
  const r = await fetch(backendUrl(`/api/chat/session/${sessionId}/turns`));
  if (!r.ok) throw new Error("failed to fetch turns");
  const data = await r.json();
  return (data.turns as Array<{ id: string; role: "user" | "assistant"; content: string; thinking: string; citations: Citation[] }>).map((t) => ({
    id: t.id,
    role: t.role,
    content: t.content,
    thinking: t.thinking || undefined,
    citations: t.citations.length ? t.citations : undefined,
  }));
}

export interface Era {
  era_id: string;
  label: string;
  start_year: number;
  end_year: number;
  persona_block: string;
  source_count?: number;
}

export async function fetchTimeline(): Promise<{ eras: Era[] }> {
  const r = await fetch(backendUrl("/api/timeline"));
  if (!r.ok) throw new Error("timeline fetch failed");
  return r.json();
}

export interface MemoryFact {
  id: string;
  fact_text: string;
  category: "semantic_user" | "episodic" | "procedural";
  confidence: number;
  created_at: string;
  last_accessed_at: string;
  access_count: number;
  superseded_by?: string;
}

export interface UmapPoint {
  id: string;
  x: number;
  y: number;
  category: string;
  fact_text?: string;
  confidence?: number;
  access_count?: number;
  label?: string;
  chunk_count?: number;
  sample_text?: string;
  source_title?: string;
}

export interface MemoryView {
  user_id: string;
  facts: MemoryFact[];
  session_summaries: { id: string; summary: string; started_at: string; era: string }[];
  umap?: UmapPoint[];
  knowledge_nodes?: UmapPoint[];
}

export async function fetchMemory(userId: string, includeKnowledge = false): Promise<MemoryView> {
  const params = includeKnowledge ? "?include_knowledge=true" : "";
  const r = await fetch(backendUrl(`/api/memory/${userId}${params}`));
  if (!r.ok) throw new Error("memory fetch failed");
  return r.json();
}

export async function endSession(sessionId: string): Promise<void> {
  await fetch(backendUrl(`/api/chat/end-session/${sessionId}`), { method: "POST" });
}
