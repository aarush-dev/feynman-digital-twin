# Architecture

A high-level view of how the Feynman digital twin is wired together. The
diagram source is in [`docs/architecture.mmd`](./docs/architecture.mmd)
(Mermaid). Render to PNG with `mmdc -i docs/architecture.mmd -o
docs/architecture.png` (requires
[`@mermaid-js/mermaid-cli`](https://github.com/mermaid-js/mermaid-cli)) or paste
the source into <https://mermaid.live>.

## Components

### Backend (`backend/`)

- **FastAPI** app (`app/main.py`) with REST routes for chat, memory, timeline, and
  citations, plus a WebSocket proxy for live audio.
- **RAG pipeline** (`app/rag/`):
  - Parsers (PDF via PyMuPDF, HTML via BeautifulSoup, YouTube transcripts).
  - Length-bounded chunker (500–800 tokens, 80-token overlap).
  - Embedder using **`gemini-embedding-001`** with a `diskcache`-backed embedding
    cache so re-ingest is cheap.
  - ChromaDB persistent client at `data/chroma/` with three collections:
    `corpus`, `memory_facts`, `session_summaries`.
  - Hybrid retrieval: dense (Chroma cosine) + BM25 (`rank_bm25` in-memory) →
    reciprocal rank fusion → top-K with metadata for citations.
- **Memory** (`app/memory/`):
  - SQLite via SQLModel tables: `users`, `sessions`, `turns`, `long_term_facts`,
    `chunks`.
  - Short-term: rolling buffer of last *N* turns + summary of older turns.
  - Long-term: structured facts in three categories (`semantic_user`, `procedural`,
    `episodic`) extracted at session end by a Pydantic-typed Gemini call.
- **Agent loop** (`app/agent/loop.py`): assembles a layered prompt
  (persona → era → RAG → memory → conversation), streams the response, captures
  citations and metrics.
- **Persona** (`app/persona/`): static identity + per-era persona blocks +
  few-shots of real Feynman quotes used in early turns.
- **Live audio** (`app/live/gemini_live.py`): backend WebSocket that proxies the
  browser to **Gemini 2.5 Flash Native Audio Dialog**. The server holds the API key
  and exposes the same `retrieve` and `recall_memory` tools so voice answers remain
  grounded.

### Frontend (`frontend/`)

- **Next.js 16 App Router** + TypeScript + Tailwind.
- **shadcn/ui** primitives + **Magic UI** polish components.
- Pages: `/` (chat), `/memory` (dashboard), `/timeline` (era selector).
- **Zustand** (persisted) for user id, current era, voice state.
- **TanStack Query** for server data.
- Chat uses Server-Sent Events from `POST /api/chat`.
- Voice uses a `WebSocket` to `/api/voice/ws` with **raw PCM** captured by an
  `AudioWorkletNode` at 16 kHz mono and played back at 24 kHz. `MediaRecorder` is
  not used because Gemini Live requires raw PCM frames.

## Data flow (text turn)

```
user types  →  POST /api/chat (SSE)
  → backend retrieves
      • RAG: hybrid search (year ≤ era end) → top-K chunks
      • memory: semantic search on memory_facts + session_summaries
  → prompt assembler (persona, era block, RAG, memory, buffer)
  → google-genai stream → SSE frames (token, meta, done)
  → frontend appends tokens to the open bubble, citations into a drawer
  → turn persisted to SQLite
```

## Data flow (voice turn)

```
mic (AudioWorklet 16kHz PCM)
  → /api/voice/ws (browser ↔ backend)
  → backend ↔ Gemini Live (Native Audio Dialog)
       • on tool_call(retrieve | recall_memory) → backend runs same code as text path → tool_response
       • on text deltas → forwarded to browser for live captions
       • on audio out (24kHz PCM) → forwarded for playback
  → AudioWorklet sink renders audio
  → turn persisted to SQLite with citations from any tool_calls
```

## Timeline awareness

`feynman_eras` is a seeded table with bracketing years and per-era persona blocks.
The selected era flows into three places:

1. Retrieval `where: year <= era.end_year`.
2. The persona prompt's `era_persona_block` interpolation.
3. The explicit knowledge-boundary rule (refuse post-era topics in character).

Every chunk carries a `year` tag at ingest, inherited from the source declaration
in `data/sources.manifest.yaml`.
