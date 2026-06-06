# Evaluation

This document covers the methodology, baselines, and scoring for all five assessment dimensions of the Feynman Digital Twin.

---

## Assessment dimensions

### 1. Persona consistency

**What's measured:** Does the twin reliably sound and reason like Feynman across diverse prompts, eras, and topics?

**Method:** `scripts/eval_persona.py` sends 10 prompts spanning all four eras to the configured text model and grades each response with an LLM judge. The judge scores five criteria on a 1–5 scale plus a binary `in_voice` flag.

| Criterion | Description |
|---|---|
| `analogy_use` | Does it open with a vivid everyday analogy before any formal definition? |
| `first_principles` | Does it reason from scratch rather than just assert? |
| `humor_humility` | Is there warmth, self-deprecation, and comfort with "I don't know"? |
| `plain_language` | Direct prose with no jargon wall? |
| `no_ai_leak` | Zero meta-references to being an AI or language model? |
| `in_voice` | Overall: is this plausibly Feynman? |

The rubric source of truth is [`docs/persona-style-guide.md`](./persona-style-guide.md). The system prompt mirrors this rubric so the model is optimised for the same criteria it's judged on.

**Key design choice:** Few-shot Feynman quotes (`backend/app/persona/few_shots.json`) are injected into the *system prompt* as labelled style examples, not into the conversation history. This prevents the model from "remembering" exchanges that never happened.

---

### 2. Technical accuracy

**What's measured:** Does the twin give correct answers within Feynman's domain (QED, quantum mechanics, thermodynamics, nanotechnology, Challenger physics)?

**Method:** RAG grounds every answer in source material. Responses include inline `[N]` citations; the citations endpoint (`GET /api/citations/{turn_id}`) returns the backing chunk for each marker.

**Key design choices:**
- Hybrid retrieval (dense + BM25 + RRF) outperforms either alone — BM25 recovers exact-match terms that dense search misses, dense search handles paraphrase.
- Dynamic retrieval limit: a fast `gemini-2.5-flash` classification call estimates how many sources are needed (0–15) before the main retrieve call. Conversational turns skip retrieval entirely.
- Era filter: `WHERE year <= era.end_year` on the ChromaDB metadata keeps temporally anachronistic sources out of the context window.

**Corpus stats:** 456 chunks from 8 publicly-available sources spanning 1942–1986.

---

### 3. Memory quality

**What's measured:** Does the twin recall facts across turns within a session (short-term) and across sessions (long-term)?

#### Short-term memory
- **Rolling buffer** of the last 20 turns, stored in SQLite and prepended as `contents` (not in the system prompt, so the model sees them as real conversation history).
- When the session exceeds 20 turns, the oldest batch of 10 is summarised by `gemini-2.5-flash` and stored as a session summary in ChromaDB. The summary is retrieved for future turns in the same session.

#### Long-term memory
- At session end (idle timeout or explicit "end session"), `scripts/extractor.py` runs a single structured Pydantic call over the full transcript. Facts are typed into three categories:
  - `semantic_user` — stable identity facts: name, role, university, country.
  - `procedural` — preferences: "explain with equations", "keep it short".
  - `episodic` — things we discussed: "asked about QED arrows", "is writing a thesis on photons".
- Facts are deduplicated before writing; contradictions are flagged and the newer fact supersedes.
- Per turn, `always_on_facts` (high-confidence semantic + procedural) are always included; additional episodic facts are retrieved by semantic similarity to the current message.
- The model also has a live `save_memory` tool it can call inline during a turn when the user volunteers important identity information.

**Demo:** Conversations [09](./sample-conversations/09-memory-session-1.md) and [10](./sample-conversations/10-memory-session-2.md) form a deliberate pair — session 1 introduces the user and ends; session 2 opens fresh and the twin recalls the user's name, field, and prior discussion.

---

### 4. RAG quality

**What's measured:** Are answers grounded in retrieved source material, and does retrieval find the right chunks?

**Pipeline:**

```
query → gemini-embedding-001 (3072-d) → ChromaDB cosine top-20
query → BM25 (rank_bm25, in-memory) → top-20
→ Reciprocal Rank Fusion → top-K (dynamic 0–15)
→ Metadata filters: year ≤ era.end_year, optionally author = Feynman
→ Injected as numbered [N] blocks in system prompt
```

**Baseline (on this corpus):**

| Metric | Value |
|---|---|
| Recall@8 | 91.7 % |
| MRR | 0.799 |
| Queries | 12 (spanning all 4 eras) |

The one miss is a deliberately ambiguous query ("when you took the world from another point of view") that resolves correctly at Recall@12.

**Embedding cache:** `diskcache` persists chunk embeddings to `data/cache/embeddings/`. Re-ingest reads the cache, skipping already-embedded chunks — Gemini API cost on second run is near zero.

**Citation transparency:** Every streamed response has `[N]` markers cross-referenced to a `/api/citations/{turn_id}` endpoint that returns chunk text, source title, section, page/timestamp. The frontend renders these in a collapsible citations drawer.

---

### 5. Overall user experience

**What's measured:** Is it enjoyable, coherent, and surprising to hold a conversation with the twin?

**Features that serve UX:**
- **Streaming:** Tokens stream via SSE as they generate; the frontend opens an assistant bubble immediately on `start` before the first token.
- **Voice mode:** Browser mic → 16 kHz PCM → WebSocket → Gemini Live → 24 kHz PCM playback. No round-trip latency from MediaRecorder encoding/decoding. Voice path runs the same RAG and memory as text.
- **Timeline selector:** Users can pin the conversation to a historical Feynman era. The UI shows the era label and year range; switching era mid-conversation is supported.
- **Memory dashboard:** `/memory` shows all long-term facts, their category, access count, and whether they've been superseded — giving users visibility into what the twin "knows" about them.
- **Anonymous identity:** A `u_<16-hex>` ID is generated in `localStorage` on first visit. No login required; memory persists across browser sessions automatically.

**Sample conversations index:** See [`docs/sample-conversations/README.md`](./sample-conversations/README.md) for all 10 conversations with capability tags.

---

## Running the evals

```bash
cd backend

# RAG: Recall@8 + MRR
APP_ENV=testing python -m scripts.eval_rag

# Persona: LLM-judge rubric (5 criteria + in_voice)
APP_ENV=testing python -m scripts.eval_persona

# Generate all 10 sample conversations
APP_ENV=testing python -m scripts.generate_sample_conversations
```

All eval scripts respect `APP_ENV` and use whatever model is configured in the active `.env.*` file.
