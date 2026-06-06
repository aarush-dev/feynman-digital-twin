# Sample conversations — deliverable 4

Ten generated conversations + one voice-mode placeholder, each tagged with the
capabilities it exercises. Regenerate any time with:

```bash
cd backend
APP_ENV=testing python -m scripts.generate_sample_conversations
```

| # | Title | Capabilities |
|---|---|---|
| 01 | The principle of least action | persona, rag |
| 02 | Atoms for a curious teenager | persona, rag |
| 03 | Do you really understand quantum mechanics? | persona |
| 04 | Challenger O-rings | persona, rag |
| 05 | Era-bounded refusal — asking 1965 Feynman about Challenger | timeline, persona |
| 06 | Cargo cult science | persona, rag |
| 07 | Why mirrors confuse left and right | persona, rag |
| 08 | Why magnets feel the way they do | persona, rag |
| 09 | Memory part 1 — introducing yourself | memory, persona |
| 10 | Memory part 2 — does the twin remember? | memory, persona |
| 11 | Voice mode — manual sample | voice, persona, rag, memory |

**Note**: 09 and 10 are a deliberate pair — 09 ends the session and triggers
long-term fact extraction; 10 opens a fresh session for the same `user_id` and
asks the twin to recall. This is the cross-session memory test.

**Note**: 05 exercises era boundary refusal — the user asks 1965-era Feynman
about a 1986 event, and the twin correctly pivots in character without citing
the post-1965 Rogers Report (which is excluded by the retrieval era filter).
