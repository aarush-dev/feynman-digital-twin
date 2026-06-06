# Feynman · Digital Twin

> *"The first principle is that you must not fool yourself — and you are the easiest person to fool."*

A full-stack digital twin of **Richard P. Feynman** built for the AIMS DTU Summer 2026 assignment *Digital Twin of a Scientist*. Talk to him in text or voice, watch him cite his own lectures, and see him remember you across sessions.

**Five evaluation dimensions addressed:** persona consistency · technical accuracy · short + long-term memory · RAG quality · overall user experience.

---

## Deliverables

| # | Deliverable | Location |
|---|---|---|
| 1 | Clean, reproducible code | This repo — `backend/`, `frontend/` |
| 2 | Working interactive demo | `make dev` (see Quick start) |
| 3 | Architecture diagram | [`ARCHITECTURE.md`](./ARCHITECTURE.md) · [`docs/architecture.mmd`](./docs/architecture.mmd) |
| 4 | Ten sample conversations | [`docs/sample-conversations/`](./docs/sample-conversations/) |
| 5 | Approach & design decisions | [`docs/design-decisions.md`](./docs/design-decisions.md) |

---

## What it does

Three pillars power the twin:

- **RAG** — hybrid dense (Gemini embeddings) + BM25 + Reciprocal Rank Fusion over Feynman's lectures, speeches, interviews, and papers. Sources are declared in `data/sources.manifest.yaml`; the ingest pipeline is fully reproducible.
- **Memory** — short-term (rolling 20-turn buffer + overflow summaries) and long-term (structured facts extracted at session end, retrieved semantically per turn). Cross-session recall is demonstrated in conversations 9 and 10.
- **Persona** — layered system prompt with identity, voice guide, reasoning style, few-shot examples, era-specific blocks, and retrieved source material. Graded by an LLM-judge rubric (Recall@8 = 91.7 %, persona in-voice ≈ 90 %).

Plus three bonus features:

- **Voice** — Gemini 2.5 Flash Native Audio Dialog proxied through a backend WebSocket. Raw 16 kHz PCM captured by `AudioWorkletNode`, 24 kHz playback. Voice path runs the same RAG and memory tools as the text path.
- **Memory dashboard** — `/memory` page shows all long-term facts by category, per-fact access counts, superseded-fact history, and a UMAP 2-D projection of fact embeddings.
- **Timeline awareness** — pick an era (e.g., "Caltech 1961–1965") and the twin retrieves only sources up to that year and adopts the matching persona block. Asking 1965 Feynman about the Challenger O-rings triggers an in-character refusal.

---

## Quick start

### Prerequisites

- Python 3.11+, [`uv`](https://docs.astral.sh/uv/) (or pip)
- Node.js 20+
- A Google AI Studio API key with access to `gemini-2.5-flash` and `gemini-embedding-001`

### 1. Backend

```bash
cd backend
uv venv --python 3.11 .venv
source .venv/bin/activate      # Windows: .venv\Scripts\activate
uv pip install -e .[dev]

cp .env.testing.example .env.testing
# Open .env.testing and set GOOGLE_API_KEY=<your key>

APP_ENV=testing uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

Health check: `curl http://localhost:8000/api/health`

For production (uses `gemini-2.5-flash` instead of Gemma):

```bash
cp .env.production.example .env.production
# Set GOOGLE_API_KEY in .env.production
APP_ENV=production uvicorn app.main:app --host 0.0.0.0 --port 8000
```

### 2. Frontend

```bash
cd frontend
cp .env.local.example .env.local
npm install
npm run dev
```

Open <http://localhost:3000>.

### 3. Ingest the corpus

```bash
cd backend
APP_ENV=testing python -m scripts.ingest_all
```

This downloads sources declared in `data/sources.manifest.yaml` into `data/raw/`, then chunks (500–800 tokens, 80-token overlap), embeds via `gemini-embedding-001`, and upserts into ChromaDB at `data/chroma/`. Re-runs are idempotent.

> **Note on Caltech Lectures:** `feynmanlectures.caltech.edu` is behind Cloudflare and returns 403 to automated fetches. The 17 Vol I chapters already captured are kept in `data/raw/` and re-parsed locally with `parser: html_local` — no re-fetch needed.

### 4. Evaluate

```bash
cd backend
APP_ENV=testing python -m scripts.eval_rag        # Recall@8 + MRR on 12 queries
APP_ENV=testing python -m scripts.eval_persona    # LLM-judge rubric on 10 prompts
```

### 5. Regenerate sample conversations

```bash
cd backend
APP_ENV=testing python -m scripts.generate_sample_conversations
# Output → docs/sample-conversations/01..10
```

---

## Models

Configured per-profile in `backend/.env.testing` / `backend/.env.production`:

| Role | Testing | Production |
|---|---|---|
| User-facing chat | `gemma-4-31b-it` (fallback `gemma-3-27b-it`) | `gemini-2.5-flash` |
| Structured utility (memory extraction, summarisation) | `gemini-2.5-flash` | `gemini-2.5-flash` |
| Live audio (both profiles) | `gemini-2.5-flash-native-audio-latest` | same |
| Embeddings (both profiles) | `gemini-embedding-001` (3072-d) | same |

Gemma does not reliably emit valid JSON via `response_schema`, so structured tasks always use `gemini-2.5-flash` via the `UTILITY_MODEL` setting. See [`docs/design-decisions.md §2`](./docs/design-decisions.md).

---

## Repository layout

```
backend/
  app/
    agent/        loop.py (turn pipeline), prompts.py (layered prompt assembly)
    api/          chat, citations, memory, timeline, voice endpoints
    live/         gemini_live.py — WS proxy browser ↔ Gemini Live
    memory/       extractor.py, long_term.py, short_term.py, models.py
    persona/      feynman.py (era blocks + voice guide), few_shots.json
    rag/          retrieve.py (hybrid search), embed.py, chunking.py, parsers/
  scripts/        ingest_all.py, eval_rag.py, eval_persona.py, generate_sample_conversations.py
  tests/          chunking, BM25, HTML parser, memory API

frontend/
  components/     chat, memory dashboard, timeline selector, voice PCM hooks
  app/            Next.js App Router pages (/, /memory, /timeline)

data/
  sources.manifest.yaml   ← committed; all raw data is gitignored
  raw/, chroma/, sqlite/  ← gitignored (populated by make ingest)

docs/
  architecture.mmd          Mermaid source for the architecture diagram
  design-decisions.md       17 numbered design rationale entries
  persona-style-guide.md    Voice rubric — used by system prompt and LLM judge
  evaluation.md             Eval methodology, baselines, scoring
  sample-conversations/     10 conversations + README

dataset_new/
  *.sh                      Groq transcription pipeline scripts (for re-ingesting audio)
  feynman_data/             ← gitignored (4 GB audio + transcripts)

infra/
  Makefile                  make dev / make ingest / make eval shortcuts
```

Eight critical files:

| File | What it does |
|---|---|
| `backend/app/agent/loop.py` | Turn pipeline: classify → retrieve → memory → prompt → stream → persist |
| `backend/app/agent/prompts.py` | 9-section layered prompt assembly |
| `backend/app/rag/retrieve.py` | Hybrid dense + BM25 + RRF with era/author filters |
| `backend/app/memory/extractor.py` | Pydantic-typed Gemini call extracting facts at session end |
| `backend/app/memory/long_term.py` | Semantic memory retrieval per turn |
| `backend/app/live/gemini_live.py` | WS proxy for Gemini Native Audio Dialog |
| `backend/app/persona/feynman.py` | Era blocks + voice guide source of truth |
| `frontend/components/voice/usePCMStream.ts` | Raw 16 kHz PCM capture + 24 kHz playback |

---

## Corpus

456 chunks across 8 source types, 4 eras:

| Source | Era | Chunks |
|---|---|---|
| Feynman Lectures Vol I (17 chapters, local HTML) | caltech-lectures | 291 |
| Messenger Lectures at Cornell (7 lectures, YouTube) | caltech-lectures | 87 |
| Nobel Lecture 1965 (HTML) | nobel-laureate | 23 |
| Cargo Cult Science 1974 (HTML) | nobel-laureate | 7 |
| Yorkshire TV interview 1972 (YouTube) | nobel-laureate | 9 |
| Fun to Imagine BBC 1983 (YouTube) | qed-book | 23 |
| Auckland QED Lectures 1979 (YouTube) | qed-book | 5 |
| Rogers Commission Appendix F 1986 (HTML) | challenger | 11 |

---

## Evaluation baseline

- **RAG** — Recall@8 = **91.7 %**, MRR = **0.799** on 12 held-out queries.
- **Persona** — LLM-judge: analogy_use, first_principles, humor_humility, plain_language, no_ai_leak (each 1–5) + in_voice boolean. See [`docs/evaluation.md`](./docs/evaluation.md).

---

## Licensing

Educational, non-commercial project. Corpus manifest references public sources (Caltech Lectures, Nobel Foundation, NASA archive, YouTube transcripts via `youtube-transcript-api`). Copyrighted books (*Surely You're Joking…*, *QED*) are **not** redistributed — supply your own legally-obtained PDF in `data/raw/books/` and uncomment the matching entry in `data/sources.manifest.yaml`.

Sample conversations and persona prompts paraphrase Feynman within fair-use limits for educational evaluation.
