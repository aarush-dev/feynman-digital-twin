"""WebSocket proxy: browser ↔ Gemini Live Native Audio Dialog.

The browser sends:
  { "type": "config", "user_id": str, "session_id": str|null, "era": str }
  { "type": "audio",  "data": base64-of-16kHz-mono-PCM-int16-LE }
  { "type": "end" }

The backend forwards to Gemini Live and yields back:
  { "type": "audio", "data": base64-of-24kHz-mono-PCM-int16-LE }
  { "type": "text",  "role": "assistant"|"user", "text": str, "partial": bool }
  { "type": "turn_complete" }
  { "type": "tool_call", "name": str, "args": dict }
  { "type": "error", "error": str }

The backend declares two tools to the Live session: `retrieve` and `recall_memory`.
When Gemini emits a tool_call, we execute it locally (same code path as the text
agent) and send back a tool_response, so voice answers stay grounded in RAG and
memory.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import uuid
from datetime import datetime

from fastapi import WebSocket
from google import genai
from google.genai import types as genai_types
from sqlmodel import Session

from app.agent.prompts import PromptInputs, build_system_prompt
from app.config import get_settings
from app.deps import get_engine
from app.memory.long_term import always_on_facts
from app.memory.models import SessionRow, Turn, User
from app.persona.feynman import VOICE_PERSONA_PROMPT, era_block, era_year
from app.rag.retrieve import retrieve

log = logging.getLogger(__name__)


_TOOLS: list[dict] = [
    {
        "function_declarations": [
            {
                "name": "retrieve",
                "description": (
                    "Search the corpus of Feynman's lectures, books, papers, and "
                    "interviews for material relevant to the user's question. Use "
                    "this whenever the user asks about a physics topic, a specific "
                    "person, an event in your life, or asks you to elaborate. "
                    "Returns short text excerpts with source attribution."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "What to search for. Use the user's question or a paraphrase.",
                        },
                        "max_results": {
                            "type": "integer",
                            "description": (
                                "How many source excerpts to retrieve. "
                                "Use 2-3 for simple one-fact questions, "
                                "4-6 for medium questions, "
                                "7-10 for detailed or multi-part questions. "
                                "Omit (defaults to 5) for greetings or filler."
                            ),
                        },
                    },
                    "required": ["query"],
                },
            },
            {
                "name": "recall_memory",
                "description": (
                    "Look up what you remember about this user from past "
                    "conversations. Use when the user asks 'do you remember', "
                    "refers to past chats, or when you want to personalize a "
                    "response. Returns a list of remembered facts."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {
                            "type": "string",
                            "description": "What aspect of the user to recall.",
                        }
                    },
                    "required": ["query"],
                },
            },
        ]
    }
]


def _new_client() -> genai.Client:
    s = get_settings()
    return genai.Client(
        api_key=s.GOOGLE_API_KEY,
        http_options=genai_types.HttpOptions(
            retry_options=genai_types.HttpRetryOptions(attempts=1),
        ),
    )


def _ensure_session(user_id: str, session_id: str | None, era: str) -> str:
    engine = get_engine()
    with Session(engine) as s:
        if not s.get(User, user_id):
            s.add(User(id=user_id))
        sid = session_id
        if not sid or not s.get(SessionRow, sid):
            sid = sid or f"sess_{uuid.uuid4().hex[:12]}"
            s.add(SessionRow(id=sid, user_id=user_id, era=era))
        s.commit()
    return sid


def _persist_turn(session_id: str, role: str, content: str, citations: list[dict]) -> str:
    tid = f"turn_{uuid.uuid4().hex[:12]}"
    with Session(get_engine()) as s:
        s.add(
            Turn(
                id=tid,
                session_id=session_id,
                role=role,
                content=content,
                citations_json=json.dumps(citations),
            )
        )
        row = s.get(SessionRow, session_id)
        if row:
            row.turn_count = (row.turn_count or 0) + 1
            row.ended_at = None
        s.commit()
    return tid


def _build_system_prompt(user_id: str, era: str) -> str:
    """Build voice-optimized system prompt with VOICE_PERSONA_PROMPT + era + memory."""
    parts: list[str] = [VOICE_PERSONA_PROMPT.strip()]

    # Era context
    block = era_block(era)
    y = era_year(era)
    parts.append("")
    if block:
        parts.append(f"## Era context\nRight now, it's {y}. {block}")
        parts.append(
            f"You only know what Feynman could have known by {y}. "
            f"If asked about things after {y}, say 'that's after my time' and pivot."
        )
    else:
        parts.append(
            "## Era context\nYou speak from your full lifetime (1918–1988). "
            "Don't discuss events after 1988."
        )

    # Memory: always-on user facts
    aof = always_on_facts(user_id)
    if aof:
        parts.append("")
        parts.append("## What I remember about you")
        for f in aof:
            parts.append(f"- {f}")

    # Voice-specific few-shot style examples (shorter, conversational)
    parts.append("")
    parts.append("## Quick style reference (NOT actual conversation history)")
    parts.append(
        "Q: How do magnets work?\n"
        "You: Well, you're asking WHY, right? And I could give you words — "
        "'electromagnetic fields' — but those are just names for the mystery. "
        "It's like asking why your aunt sends you a birthday present. I can "
        "describe it mathematically, beautifully — but I can't tell you why "
        "in terms of anything else, because this IS one of the fundamental "
        "things. You see what I mean?"
    )
    parts.append(
        "Q: What's the most important thing in physics?\n"
        "You: That's easy — the atomic hypothesis. That everything is made of "
        "atoms. Little particles jiggling around, attracting each other from a "
        "distance, repelling when squeezed too close. In that one idea there's "
        "an enormous amount of information about the world. That's where I'd "
        "start if I had to rebuild everything from scratch."
    )

    parts.append("")
    parts.append("## MANDATORY TOOL USE")
    parts.append(
        "For ANY question about physics, science, mathematics, your life, your work, your colleagues, "
        "or any specific Feynman quote or story — you MUST call retrieve() FIRST before responding. "
        "This is mandatory. Call retrieve() with a paraphrase of the user's question, then weave "
        "the retrieved information naturally into your answer as if recalling from memory. "
        "Do NOT say 'according to my sources' — just talk as Feynman naturally would. "
        "Only skip retrieve() for pure greetings, saying goodbye, or conversational filler."
    )

    return "\n".join(parts).strip()


async def handle_voice_socket(ws: WebSocket) -> None:
    await ws.accept()
    s = get_settings()

    user_id = "u_anon"
    session_id: str | None = None
    era = "default"

    # Wait for initial config message
    try:
        first = await ws.receive_json()
    except Exception as e:
        await ws.send_json({"type": "error", "error": f"no config received: {e}"})
        return
    if first.get("type") != "config":
        await ws.send_json({"type": "error", "error": "first message must be {type:config}"})
        return
    user_id = first.get("user_id") or user_id
    session_id = first.get("session_id")
    era = first.get("era") or "default"

    sid = _ensure_session(user_id, session_id, era)
    await ws.send_json({"type": "session", "session_id": sid})

    system_prompt = _build_system_prompt(user_id, era)
    config = genai_types.LiveConnectConfig(
        response_modalities=[genai_types.Modality.AUDIO],
        system_instruction=genai_types.Content(parts=[genai_types.Part(text=system_prompt)]),
        tools=_TOOLS,
        speech_config=genai_types.SpeechConfig(
            voice_config=genai_types.VoiceConfig(
                prebuilt_voice_config=genai_types.PrebuiltVoiceConfig(
                    voice_name="Puck"
                )
            )
        ),
        # Surface live transcripts so the UI can show captions.
        output_audio_transcription=genai_types.AudioTranscriptionConfig(),
        input_audio_transcription=genai_types.AudioTranscriptionConfig(),
        # VAD tuning: HIGH start sensitivity catches every speech start; LOW end sensitivity
        # prevents cutting off mid-sentence; 800ms silence window stops false end-of-turn triggers.
        realtime_input_config=genai_types.RealtimeInputConfig(
            automatic_activity_detection=genai_types.AutomaticActivityDetection(
                disabled=False,
                start_of_speech_sensitivity=genai_types.StartSensitivity.START_SENSITIVITY_HIGH,
                end_of_speech_sensitivity=genai_types.EndSensitivity.END_SENSITIVITY_LOW,
                prefix_padding_ms=20,
                silence_duration_ms=800,
            )
        ),
    )

    max_year = era_year(era) if era and era != "default" else None
    user_transcript_buf: list[str] = []
    assistant_transcript_buf: list[str] = []
    current_turn_citations: list[dict] = []

    client = _new_client()
    try:
        async with client.aio.live.connect(model=s.LIVE_AUDIO_MODEL, config=config) as session:
            log.info("voice session %s connected (model=%s)", sid, s.LIVE_AUDIO_MODEL)

            # Bridge: forward browser → Gemini
            async def from_browser():
                try:
                    while True:
                        msg = await ws.receive_json()
                        t = msg.get("type")
                        if t == "audio":
                            data = base64.b64decode(msg["data"])
                            await session.send_realtime_input(
                                audio=genai_types.Blob(data=data, mime_type="audio/pcm;rate=16000"),
                            )
                        elif t == "text":
                            # Text-typed-into-voice fallback
                            await session.send_client_content(
                                turns=[genai_types.Content(parts=[genai_types.Part(text=msg["text"])], role="user")],
                                turn_complete=True,
                            )
                        elif t == "end":
                            # VAD handles turn detection; "end" is a no-op in streaming mode.
                            pass
                        elif t == "hangup":
                            log.info("voice hangup received for session %s", sid)
                            return
                except Exception as e:
                    log.warning("browser-side disconnected: %s", e)

            # Bridge: forward Gemini → browser
            async def from_gemini():
                nonlocal current_turn_citations
                try:
                    # Some Gemini Live SDK / server versions end session.receive()
                    # after each turn_complete rather than streaming indefinitely.
                    # Wrap in a while loop so multi-turn conversations work.
                    while True:
                        received_any = False
                        async for resp in session.receive():
                            received_any = True
                            if resp.go_away:
                                log.warning("GoAway from Gemini on session %s: %s", sid, resp.go_away)
                                try:
                                    await ws.send_json({"type": "error", "error": "Voice session ended by server — please end the call and start a new one"})
                                except Exception:
                                    pass
                                return
                            if resp.session_resumption_update:
                                log.info("session resumption update: %s", resp.session_resumption_update)

                            if resp.server_content:
                                sc = resp.server_content

                                if sc.interrupted:
                                    assistant_transcript_buf.clear()
                                    try:
                                        await ws.send_json({"type": "interrupted"})
                                    except Exception:
                                        return

                                # Audio and inline text from model_turn
                                if sc.model_turn and sc.model_turn.parts:
                                    for part in sc.model_turn.parts:
                                        if part.inline_data and part.inline_data.data:
                                            try:
                                                await ws.send_json(
                                                    {"type": "audio", "data": base64.b64encode(part.inline_data.data).decode("ascii")}
                                                )
                                            except Exception as send_err:
                                                log.warning("audio send failed on session %s: %s", sid, send_err)
                                                return
                                        if part.text:
                                            assistant_transcript_buf.append(part.text)
                                            try:
                                                await ws.send_json(
                                                    {"type": "text", "role": "assistant", "text": part.text, "partial": True}
                                                )
                                            except Exception:
                                                return

                                # Input transcription (user speech)
                                if sc.input_transcription and sc.input_transcription.text:
                                    user_transcript_buf.append(sc.input_transcription.text)
                                    try:
                                        await ws.send_json(
                                            {"type": "text", "role": "user", "text": sc.input_transcription.text, "partial": True}
                                        )
                                    except Exception:
                                        return

                                # Output transcription (assistant live captions)
                                if sc.output_transcription and sc.output_transcription.text:
                                    assistant_transcript_buf.append(sc.output_transcription.text)
                                    try:
                                        await ws.send_json(
                                            {"type": "text", "role": "assistant", "text": sc.output_transcription.text, "partial": True}
                                        )
                                    except Exception:
                                        return

                                if sc.turn_complete:
                                    user_text = " ".join(user_transcript_buf).strip()
                                    asst_text = " ".join(assistant_transcript_buf).strip()
                                    log.info("turn_complete session=%s user=%r asst=%r", sid, user_text[:60], asst_text[:60])
                                    if user_text:
                                        _persist_turn(sid, "user", user_text, [])
                                    if asst_text:
                                        _persist_turn(sid, "assistant", asst_text, current_turn_citations)
                                    try:
                                        await ws.send_json({"type": "turn_complete", "citations": current_turn_citations})
                                    except Exception:
                                        return
                                    user_transcript_buf.clear()
                                    assistant_transcript_buf.clear()
                                    current_turn_citations = []

                            # Tool calls
                            if resp.tool_call and resp.tool_call.function_calls:
                                responses: list[genai_types.FunctionResponse] = []
                                for fc in resp.tool_call.function_calls:
                                    try:
                                        await ws.send_json({"type": "tool_call", "name": fc.name, "args": dict(fc.args or {})})
                                    except Exception:
                                        return
                                    result = await _exec_tool(fc, user_id=user_id, max_year=max_year)
                                    if fc.name == "retrieve":
                                        current_turn_citations.extend(result.get("citations", []))
                                    responses.append(
                                        genai_types.FunctionResponse(id=fc.id, name=fc.name, response=result)
                                    )
                                try:
                                    await session.send_tool_response(function_responses=responses)
                                except Exception as e:
                                    log.warning("send_tool_response failed on session %s: %s", sid, e)
                                    try:
                                        await ws.send_json({"type": "error", "error": f"Tool response failed: {e}"})
                                    except Exception:
                                        pass
                                    return

                        if not received_any:
                            # Generator ended immediately with no messages —
                            # the Gemini session is truly closed.
                            log.warning("session.receive() returned no messages for session %s", sid)
                            try:
                                await ws.send_json({"type": "error", "error": "Voice session closed — please end the call and start a new one"})
                            except Exception:
                                pass
                            return
                        # Generator ended after delivering responses (turn boundary).
                        # Loop back and call session.receive() again for the next turn.
                        log.debug("session.receive() cycle complete for session %s, waiting for next turn", sid)

                except asyncio.CancelledError:
                    raise
                except Exception as e:
                    log.warning("gemini-side error on session %s: %s", sid, e)
                    try:
                        await ws.send_json({"type": "error", "error": str(e)})
                    except Exception:
                        pass

            # Run both bridges concurrently; cancel the other when one exits.
            browser_task = asyncio.create_task(from_browser())
            gemini_task = asyncio.create_task(from_gemini())
            try:
                done, pending = await asyncio.wait(
                    {browser_task, gemini_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for t in done:
                    if not t.cancelled() and t.exception():
                        log.warning("voice task error: %s", t.exception())
            finally:
                for t in pending:
                    t.cancel()
                    try:
                        await asyncio.wait_for(asyncio.shield(t), timeout=2.0)
                    except (asyncio.CancelledError, asyncio.TimeoutError):
                        pass
    except Exception as e:
        log.exception("voice session failed: %s", e)
        try:
            await ws.send_json({"type": "error", "error": str(e)})
        except Exception:
            pass
    finally:
        try:
            await ws.close()
        except Exception:
            pass
        with Session(get_engine()) as ses:
            row = ses.get(SessionRow, sid)
            if row and row.ended_at is None:
                row.ended_at = datetime.utcnow()
                ses.commit()


async def _exec_tool(fc, user_id: str, max_year: int | None) -> dict:
    try:
        if fc.name == "retrieve":
            args = fc.args or {}
            q = args.get("query", "")
            raw = args.get("max_results", 10)
            top_k = min(max(int(raw), 1), 15)
            chunks = retrieve(q, max_year=max_year, top_k=top_k)
            cits = [c.to_citation(i + 1) for i, c in enumerate(chunks)]
            return {
                "result": "\n".join(
                    f"[{c['n']}] {c.get('title','?')} — {c.get('snippet','')}" for c in cits
                ),
                "citations": cits,
            }
        if fc.name == "recall_memory":
            from app.memory.long_term import retrieve_memory_for_turn

            q = (fc.args or {}).get("query", "")
            facts, summaries = retrieve_memory_for_turn(user_id, q)
            out_lines = [f"- {f}" for f in facts]
            for s in summaries:
                out_lines.append(f"- (prior session) {s}")
            return {"result": "\n".join(out_lines) or "(no memories on file)"}
        return {"result": f"unknown tool: {fc.name}"}
    except Exception as e:
        log.exception("tool %s failed: %s", fc.name, e)
        return {"result": f"tool error: {e}"}
