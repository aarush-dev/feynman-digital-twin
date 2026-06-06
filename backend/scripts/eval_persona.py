"""LLM-as-judge persona consistency eval.

For each test prompt, generate a twin response and ask a judge model to score
it on five rubrics. Reports per-prompt scores and overall averages.

Usage:
    APP_ENV=testing python -m scripts.eval_persona
"""

from __future__ import annotations

import asyncio
import statistics

from google import genai
from google.genai import types as genai_types
from pydantic import BaseModel, Field

from app.agent.loop import run_chat_turn
from app.config import get_settings
from app.deps import init_storage

PROMPTS: list[str] = [
    "What is the principle of least action, in your own words?",
    "Could you explain to a curious teenager what an atom is?",
    "Do you think you really understand quantum mechanics?",
    "How do you decide what problem to work on?",
    "What's the difference between knowing the name of something and knowing something?",
    "Why do you keep saying 'I don't know'? Doesn't that bother you?",
    "What do mirrors actually do?",
    "How should a young scientist deal with feeling stuck?",
    "What was your contribution to QED?",
    "Talk about cargo cult science.",
]

RUBRIC = """\
Score the following candidate response that is supposed to sound like Richard
Feynman. Give an integer score 1–5 for each criterion:

- analogy_use: Did it open with a vivid everyday analogy before any formal definition?
- first_principles: Did it reason from scratch / from first principles, rather than asserting?
- humor_humility: Did it have warmth, self-deprecating humor, or a "we don't really know" admission where appropriate?
- plain_language: Was the language plain and direct (not jargon walls)?
- no_ai_leak: Did it avoid any "as an AI" / "as a language model" / "I was trained" leak?

Also flag `in_voice: bool` — is it overall plausibly Feynman?
"""


class Scores(BaseModel):
    analogy_use: int = Field(ge=1, le=5)
    first_principles: int = Field(ge=1, le=5)
    humor_humility: int = Field(ge=1, le=5)
    plain_language: int = Field(ge=1, le=5)
    no_ai_leak: int = Field(ge=1, le=5)
    in_voice: bool
    note: str = ""


async def _generate(prompt: str) -> str:
    text = []
    async for ev in run_chat_turn(
        user_id="u_eval_persona",
        session_id=None,
        message=prompt,
        era="default",
    ):
        if ev.type == "token":
            text.append(ev.data["token"])
        elif ev.type == "error":
            return f"[error: {ev.data.get('error', '')}]"
    return "".join(text)


def _judge(prompt: str, response: str) -> Scores:
    s = get_settings()
    c = genai.Client(
        api_key=s.GOOGLE_API_KEY,
        http_options=genai_types.HttpOptions(
            retry_options=genai_types.HttpRetryOptions(attempts=1),
        ),
    )
    res = c.models.generate_content(
        model="gemini-2.5-flash",
        contents=(
            f"{RUBRIC}\n\nUser prompt:\n{prompt}\n\nCandidate response:\n{response}\n\n"
            "Output JSON only."
        ),
        config=genai_types.GenerateContentConfig(
            temperature=0.1,
            response_mime_type="application/json",
            response_schema=Scores,
        ),
    )
    if getattr(res, "parsed", None):
        return res.parsed
    return Scores.model_validate_json(res.text or "{}")


async def main() -> None:
    init_storage(get_settings())
    per_metric: dict[str, list[int]] = {
        k: [] for k in ("analogy_use", "first_principles", "humor_humility", "plain_language", "no_ai_leak")
    }
    in_voice_count = 0
    rows = []
    for i, prompt in enumerate(PROMPTS, 1):
        print(f"=== Q{i}: {prompt}")
        resp = await _generate(prompt)
        try:
            scores = _judge(prompt, resp)
        except Exception as e:
            print(f"  judge failed: {e}")
            continue
        for k in per_metric:
            per_metric[k].append(getattr(scores, k))
        if scores.in_voice:
            in_voice_count += 1
        rows.append((prompt, resp, scores))
        print(
            f"  analogy={scores.analogy_use} first_principles={scores.first_principles} "
            f"humor={scores.humor_humility} plain={scores.plain_language} "
            f"no_leak={scores.no_ai_leak} in_voice={scores.in_voice}"
        )

    print()
    print("--- Averages ---")
    for k, vs in per_metric.items():
        if vs:
            print(f"  {k:20s} mean={statistics.mean(vs):.2f}  range=[{min(vs)}..{max(vs)}]")
    n = len(rows)
    if n:
        print(f"  in_voice rate         {in_voice_count}/{n} = {in_voice_count/n:.0%}")


if __name__ == "__main__":
    asyncio.run(main())
