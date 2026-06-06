# Design decisions

This is a working log of the non-obvious choices we made and why.

## 1. Two profiles via pydantic-settings

`APP_ENV=testing` or `APP_ENV=production` selects which env file
(`backend/.env.testing` or `backend/.env.production`) is loaded. Profiles differ in
more than just the model name — testing also enables an LLM replay cache, a small
corpus subset, and verbose tracing.

## 2. Model IDs — confirmed against `models.list()` (June 2026)

A live `client.models.list()` call against the user's API key confirmed:

- **Text testing**: `gemma-4-31b-it` ✓ (also `gemma-4-26b-a4b-it` available)
- **Text production**: `gemini-2.5-flash` ✓
- **Live audio (both)**: `gemini-2.5-flash-native-audio-latest` ✓ (also dated
  variants `…preview-09-2025` and `…preview-12-2025`)
- **Embeddings**: `gemini-embedding-001` ✓ (newer `gemini-embedding-2` and
  `…2-preview` available — we stay on `001` for stability)

I initially expressed doubt about `gemma-4-31b` (my training cutoff is Jan 2026
and it wasn't listed then) — the user was right; it shipped. The correct
canonical ID requires the `-it` suffix (`gemma-4-31b-it`). `TEXT_MODEL_FALLBACK`
is kept at `gemma-3-27b-it` in case the agent loop hits a NOT_FOUND for any
reason.

## 3. ChromaDB over Qdrant/Pinecone

A persistent file-backed vector store keeps the project reproducible — clone, run
`make ingest`, and the same DB appears on disk. No daemon to run. Acceptable
because the corpus is small (~5–20k chunks).

## 4. SQLite + SQLModel over Postgres

One file in `data/sqlite/twin.db`, no infra to provision. Sessions, turns, and
long-term facts all live here. Idempotent re-ingest is easier with file-level
ownership.

## 5. `google-genai` SDK directly, no LangGraph

This is a single agent with two tools (`retrieve`, `recall_memory`). A graph
framework adds indirection without buying anything. Streaming, function-calling,
and the Live API are all first-class in `google-genai`.

## 6. Memory extraction at session end, not per-turn

Per-turn extraction is noisy and triples the LLM cost. End-of-session extraction
(via idle timeout *or* explicit "end session" button) lets us run a single
structured Pydantic call on the whole transcript, deduplicate facts before
writing, and detect contradictions cleanly.

## 7. Year tagging at the source level

Each entry in `sources.manifest.yaml` declares a `year`. Per-chunk inheritance is
an acceptable approximation — books and lecture series have one canonical
publication date. Letters use the per-document date.

## 8. AudioWorklet, not MediaRecorder

`MediaRecorder` emits compressed containers (webm/ogg). Gemini Live's input
contract is **16 kHz mono linear PCM**, output is **24 kHz PCM**. We use
`AudioContext({sampleRate: 16000}) + AudioWorkletNode` for both capture and
playback. This is by far the most common gotcha in Gemini Live integrations.

## 9. Server-side UMAP for the memory dashboard

`umap-learn` is a heavy dependency. We precompute the 2D projection in Python
when `GET /api/memory/{user_id}` is called, cache it, and ship only `{id, x, y,
category}` to the browser. No browser-side UMAP.

## 10. Magic UI installed component-by-component

Magic UI is a copy-into-your-code library (shadcn-style), not an npm package.
We add components to `components/magicui/` via `npx shadcn add <component>` as
needed in Phase 8 polish.

## 11. Voice path must still do RAG and memory

Function-calling (`retrieve`, `recall_memory`) is declared to the Gemini Live
session so voice answers remain grounded. A voice path with no RAG would defeat
the assignment.

## 12. Anonymous user identity

A random `u_<16-hex>` ID is generated in localStorage on first visit. No auth in
v1. Memory is keyed on this ID, so wiping localStorage gives the twin a fresh
relationship.

## 13. genai SDK quirk: bind Client to a local before calling

The google-genai SDK's `SyncHttpxClient` defines `__del__` to call `close()` on
its underlying httpx Client. That means `_client().models.generate_content(...)`
is dangerous: if the temporary `Client` is GC'd between the attribute chain and
the actual request, the httpx pool is closed and the request raises "Cannot
send a request, as the client has been closed."

We bind every client to a local variable for the duration of the request
(see `app/memory/extractor.py:_call_sync`, `app/rag/embed.py:_embed_one`,
`app/memory/short_term.py:maybe_summarize_old_turns`). We also disable the
SDK's internal retries (`HttpRetryOptions(attempts=1)`) and do our own retries
with a fresh client per attempt, because the SDK's sync/async retry path can
mix httpx and aiohttp state and leave the client in the same closed state.

## 14. Corpus composition (as ingested)

| Source | Era | Chunks |
|---|---|---|
| Feynman Lectures, Vol I (HTML — 17 chapters that beat Cloudflare) | caltech-lectures | 291 |
| Messenger Lectures at Cornell (YouTube transcripts, 7 lectures) | caltech-lectures | 87 |
| Nobel Lecture (Caltech Archive HTML) | nobel-laureate | 23 |
| Cargo Cult Science (Caltech Archive HTML) | nobel-laureate | 7 |
| "Take the World From Another Point of View" (Yorkshire TV 1972) | nobel-laureate | 9 |
| Fun to Imagine (BBC 1983, YouTube transcripts) | qed-book | 23 |
| Auckland QED Lectures (1979, partial — some had no transcripts) | qed-book | 5 |
| Rogers Commission Appendix F | challenger | 11 |

Total: **456 chunks across 8 sources spanning 4 eras**. Caltech blocked further
HTML fetches via Cloudflare; the 17 Vol I chapters that survived earlier are
kept under `data/raw/` and re-parsed locally on subsequent ingest runs.

## 15. Eval baselines (on this corpus)

- `scripts/eval_rag.py`: **Recall@8 = 91.7%, MRR = 0.799** on 12 held-out
  queries spanning all four eras. The one miss is a deliberately ambiguous
  query ("when you took the world from another point of view"). Retrieval is
  model-independent (just embeddings + BM25), so this number holds regardless
  of which generation model is active.
- `scripts/eval_persona.py`: LLM-judge rubric (5 criteria, 1–5 scale + in_voice
  boolean) over 10 prompts. Re-run with `APP_ENV=testing` to get the current
  numbers.

## 16. Sample conversations regenerated with the fallback model

The 10 sample conversations in `docs/sample-conversations/` were generated on
2026-06-02 with `TEXT_MODEL=gemini-flash-lite-latest`, not the configured
testing default of `gemma-4-31b-it`. Reason: during that window the Gemma model
was returning sustained 503 UNAVAILABLE errors that broke through our retry
budget. The fallback model preserves the persona prompt + RAG + memory paths
verbatim; the only difference is the generator. To regenerate with Gemma:

```bash
APP_ENV=testing python -m scripts.generate_sample_conversations
```

(no env override) when the Gemma model is healthy.

## 17. Voice mode: Gemini-side verified, full roundtrip awaits a browser

The backend WS proxy (`app/live/gemini_live.py`), the AudioWorklets
(`frontend/public/audio-{capture,playback}-worklet.js`), the WS client hook
(`frontend/components/voice/usePCMStream.ts`), and the function-call routing for
`retrieve` / `recall_memory` are all written and typecheck cleanly.

A minimal Gemini Live smoke test was run against
`gemini-2.5-flash-native-audio-latest`: the SDK negotiated the WS, accepted a
text turn, returned audio frames, and emitted a clean `turn_complete`. So the
*Gemini side* of the path is confirmed working with our API key.

What remains for end-to-end validation is the **browser → backend → Gemini**
roundtrip with real PCM frames — this needs a live browser session and a mic.
The first run should validate: (a) the WS negotiates from the browser, (b)
audio frames roundtrip at 16 kHz capture / 24 kHz playback, (c) tool calls
fire and return grounded answers, (d) memory persists at session end.

Frontend pages were also smoke-tested in `npm run dev` mode — `/`, `/memory`,
`/timeline` all return HTTP 200 with no dev-log errors.
