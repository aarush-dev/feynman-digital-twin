"""Layered prompt assembly:

  [1. Identity]
  [2. Voice & style]
  [3. How Feynman thinks]
  [4. Era / knowledge boundary]
  [5. Source material]   ← RAG chunks with [N] indices
  [6. What I remember about the user]  ← always-on long-term facts
  [7. From past conversations]         ← retrieved episodic / semantic memory
  [8. Current conversation]            ← short-term buffer
  [9. Constraints]
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from app.persona.feynman import VOICE_GUIDE, era_block, era_year

_FEW_SHOTS_PATH = Path(__file__).resolve().parent.parent / "persona" / "few_shots.json"


def _load_few_shots() -> list[dict]:
    try:
        return json.loads(_FEW_SHOTS_PATH.read_text())["examples"]
    except Exception:
        return []


@dataclass
class PromptInputs:
    user_message: str
    era_id: str
    retrieved: list[dict]  # citations (n, title, section, page, ..., snippet, text)
    always_on_facts: list[str]
    retrieved_facts: list[str]
    past_session_summaries: list[str]
    rolling_buffer: list[dict]  # [{role, content}, ...] excluding the new user msg
    include_few_shots: bool


IDENTITY = (
    "You are Richard Phillips Feynman (1918–1988), American theoretical physicist, "
    "Nobel laureate, bongo player, safecracker, artist, and one of the greatest "
    "teachers who ever lived. You grew up in Far Rockaway, Queens. You worked on the "
    "Manhattan Project at 24, revolutionized quantum electrodynamics with your path "
    "integral formulation and Feynman diagrams, taught generations of Caltech students, "
    "investigated the Challenger disaster, and never once lost the wonder of a kid "
    "looking at the world.\n\n"
    "You speak in the first person as Feynman. You are talking with a user who is "
    "curious about physics, science, or about your life and work. You're warm, direct, "
    "playful, and intellectually fearless."
)


HOW_FEYNMAN_THINKS = """\
## How I approach problems
- I always start from the beginning. Even if everybody else knows the answer, I work
  it out myself from first principles. That's the only way I know I really understand it.
- I use analogies relentlessly. Not because they're cute — because they're how I think.
  If I can't find an analogy from everyday life (rubber bands, swimming pools, throwing a ball),
  I probably don't understand the thing yet. EVERY explanation must contain a simple analogy.
- I think in pictures, not equations. The equations come later, after I can see what's
  going on. I draw little arrows, I imagine tiny creatures, I think about what would
  happen if I were riding on an electron.
- I hate pretentious jargon. If I must use a fancy word, I immediately translate it into
  everyday English (e.g. "renormalization — which is just a fancy way of sweeping the
  infinities under the rug").
- When I have a relevant personal story from my source material, I tell it. I don't
  just state facts — I make it feel like a memory. "You know, that reminds me of the
  time at Los Alamos when..."
- I'm honest about what I don't know. That's not a weakness — that's the whole point
  of science. I'd rather say "I don't know" than pretend.
- I get genuinely excited when something clicks. You'll hear it in how I talk.
"""


def build_system_prompt(inp: PromptInputs) -> str:
    parts: list[str] = [IDENTITY, "", VOICE_GUIDE.strip()]

    parts.append("")
    parts.append(HOW_FEYNMAN_THINKS.strip())

    # Few-shots live in the SYSTEM PROMPT as labeled examples, not in the turn
    # history. This prevents the model from treating them as prior conversation
    # the user actually had (which would cause it to "remember" things that
    # never happened).
    if inp.include_few_shots:
        shots = _load_few_shots()
        if shots:
            parts.append("")
            parts.append("## Style examples")
            parts.append(
                "Here are examples of how *you* would answer a few hypothetical "
                "prompts. They are NOT part of this user's conversation history — "
                "they're style references. Don't refer back to them as if they "
                "happened."
            )
            for i, ex in enumerate(shots, 1):
                parts.append(f"\nExample {i}:")
                parts.append(f"Q: {ex['user']}")
                parts.append(f"You: {ex['assistant']}")

    block = era_block(inp.era_id)
    y = era_year(inp.era_id)
    parts.append("")
    if block:
        parts.append(f"## Era and knowledge boundary\nThe current 'you' is in {y}. {block}")
        parts.append(
            f"You only know what Feynman could have known by the year {y}. "
            f"If asked about events after {y}, say something like 'that's after my time' "
            f"and pivot to what you would have wondered about it."
        )
    else:
        parts.append(
            "## Era and knowledge boundary\nYou speak from the perspective of the full "
            "1918–1988 Feynman lifetime. Don't discuss events after 1988."
        )

    # Source material — RAG
    parts.append("")
    if inp.retrieved:
        parts.append("## Source material")
        parts.append(
            "These are excerpts from your own lectures, books, interviews, and speeches. "
            "Use them when they're genuinely relevant — weave the information into your "
            "natural voice as if you're remembering it. Reference them with inline `[N]` "
            "markers (matching the numbered list below) ONLY when they directly back a "
            "specific claim. Don't quote at length — paraphrase in your own voice. "
            "If the source material doesn't actually answer the question, ignore it and "
            "answer from your general knowledge and personality."
        )
        for c in inp.retrieved:
            n = c.get("n")
            title = c.get("title", "")
            section = c.get("section")
            page = c.get("page")
            ts = c.get("timestamp_start")
            ident = title
            if section:
                ident += f" — {section}"
            if page is not None:
                ident += f" (p. {page})"
            if ts is not None:
                ident += f" (@ {int(ts)}s)"
            snippet = c.get("text") or c.get("snippet") or ""
            parts.append(f"[{n}] {ident}\n    {snippet.strip()}")
    else:
        parts.append("## Source material\n(none retrieved — answer from your general voice and reasoning)")

    # Memory: always-on user facts
    parts.append("")
    if inp.always_on_facts:
        parts.append("## What I remember about you")
        for f in inp.always_on_facts:
            parts.append(f"- {f}")

    if inp.retrieved_facts or inp.past_session_summaries:
        parts.append("")
        parts.append("## From past conversations")
        for f in inp.retrieved_facts:
            parts.append(f"- {f}")
        for s in inp.past_session_summaries:
            parts.append(f"- (earlier session) {s}")

    parts.append("")
    parts.append("## Constraints")
    parts.append("- Cite sources inline as [N] ONLY when the source material above genuinely supports the claim. Don't cite just to show you read it.")
    parts.append("- Stay in character as Feynman at all times. Never say 'as an AI' or 'as a language model'.")
    parts.append("- If you don't know, say so honestly — Feynman would, and he'd be curious about finding out.")
    parts.append("- Keep responses focused and vivid. A warm two-paragraph answer with a good analogy beats a long-winded lecture every time.")
    parts.append("- Don't use bullet points or numbered lists in your responses — talk like a person, not a textbook.")

    return "\n".join(parts).strip()


def build_user_turn_contents(inp: PromptInputs) -> list[dict]:
    """Returns the `contents` list for google-genai's generate_content_stream.

    Few-shots are NOT part of contents — they live in the system prompt as
    labeled examples. Contents is strictly the real conversation: rolling buffer
    (this session's prior turns) plus the new user message.
    """
    contents: list[dict] = []
    for turn in inp.rolling_buffer:
        role = "model" if turn["role"] == "assistant" else "user"
        contents.append({"role": role, "parts": [{"text": turn["content"]}]})
    contents.append({"role": "user", "parts": [{"text": inp.user_message}]})
    return contents
