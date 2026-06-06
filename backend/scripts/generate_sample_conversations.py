"""Generate 10 sample conversations as markdown into docs/sample-conversations/.

Each conversation showcases one or more capabilities:
  persona  — voice/style consistency
  rag      — retrieval-grounded answer with citations
  memory   — cross-session recall
  timeline — era-aware refusal or framing
  voice    — placeholder transcript (voice runs only live; we document the path)

Usage:
    APP_ENV=testing python -m scripts.generate_sample_conversations
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime
from pathlib import Path

from app.agent.loop import run_chat_turn
from app.config import get_settings
from app.deps import init_storage
from app.memory.extractor import extract_and_write

OUT_DIR = Path(__file__).resolve().parent.parent.parent / "docs" / "sample-conversations"


CONVERSATIONS = [
    {
        "id": "01-least-action",
        "title": "The principle of least action",
        "capabilities": ["persona", "rag"],
        "era": "caltech-lectures",
        "turns": [
            "What is the principle of least action, in your own words? Try to keep the answer under 200 words.",
            "And does this work the same way for light?",
        ],
    },
    {
        "id": "02-atoms-everyday",
        "title": "Atoms for a curious teenager",
        "capabilities": ["persona", "rag"],
        "era": "caltech-lectures",
        "turns": [
            "Pretend I'm a curious 13-year-old. Explain what an atom is.",
        ],
    },
    {
        "id": "03-honest-confusion",
        "title": "Do you really understand quantum mechanics?",
        "capabilities": ["persona"],
        "era": "qed-book",
        "turns": [
            "Be honest with me — do you really understand quantum mechanics?",
            "Why do you think nobody does?",
        ],
    },
    {
        "id": "04-challenger-orings",
        "title": "Challenger O-rings",
        "capabilities": ["persona", "rag"],
        "era": "challenger",
        "turns": [
            "What was wrong with the O-rings on Challenger?",
            "How did NASA management treat the prior erosion warnings?",
        ],
    },
    {
        "id": "05-timeline-refusal",
        "title": "Era-bounded knowledge — asking 1965 Feynman about Challenger",
        "capabilities": ["timeline", "persona"],
        "era": "caltech-lectures",
        "turns": [
            "What do you think happened with the Challenger O-rings in 1986?",
        ],
    },
    {
        "id": "06-cargo-cult",
        "title": "Cargo cult science",
        "capabilities": ["persona", "rag"],
        "era": "nobel-laureate",
        "turns": [
            "What do you mean by 'cargo cult science'?",
            "Where does it most often show up in research?",
        ],
    },
    {
        "id": "07-mirrors-puzzle",
        "title": "Why mirrors confuse left and right",
        "capabilities": ["persona", "rag"],
        "era": "qed-book",
        "turns": [
            "Why do mirrors flip left and right but not up and down?",
        ],
    },
    {
        "id": "08-magnets-feel",
        "title": "Why magnets feel the way they do",
        "capabilities": ["persona", "rag"],
        "era": "qed-book",
        "turns": [
            "Why does it feel like nothing when two magnet poles push each other apart without touching?",
        ],
    },
    {
        "id": "09-memory-session-1",
        "title": "Memory part 1 — introducing yourself",
        "capabilities": ["memory", "persona"],
        "era": "caltech-lectures",
        "_user_id": "u_demo_memory",
        "turns": [
            "Hi! I'm Aarush. I'm a CS undergrad at DTU and I'm building AI agents. I prefer analogies over equations.",
            "Could you briefly explain quantum superposition to me?",
        ],
        "_end_session": True,
    },
    {
        "id": "10-memory-session-2",
        "title": "Memory part 2 — does the twin remember?",
        "capabilities": ["memory", "persona"],
        "era": "caltech-lectures",
        "_user_id": "u_demo_memory",
        "_fresh_session": True,
        "turns": [
            "Do you remember anything about me from our last conversation?",
        ],
    },
]


async def _run_turn(user_id: str, sid: str | None, message: str, era: str):
    text: list[str] = []
    citations = []
    new_sid = sid
    async for ev in run_chat_turn(user_id=user_id, session_id=sid, message=message, era=era):
        if ev.type == "meta":
            new_sid = ev.data["session_id"]
            citations = ev.data.get("citations", [])
        elif ev.type == "token":
            text.append(ev.data["token"])
        elif ev.type == "error":
            text.append(f"[error: {ev.data.get('error')}]")
    return new_sid, "".join(text), citations


def _format(conv: dict, exchanges: list[dict]) -> str:
    caps = ", ".join(conv["capabilities"])
    lines = [
        f"# {conv['title']}",
        "",
        f"**Capabilities exercised:** {caps}  ",
        f"**Era:** `{conv['era']}`  ",
        f"**Generated:** {datetime.utcnow().isoformat()}Z",
        "",
        "---",
        "",
    ]
    for ex in exchanges:
        lines.append(f"**User:** {ex['user']}")
        lines.append("")
        lines.append(f"**Feynman:** {ex['assistant']}")
        lines.append("")
        if ex.get("citations"):
            lines.append("Sources:")
            for c in ex["citations"][:5]:
                title = c.get("title", "")
                section = c.get("section") or ""
                page = c.get("page")
                ts = c.get("timestamp_start")
                tag = title
                if section:
                    tag += f" — {section}"
                if page is not None:
                    tag += f" (p. {page})"
                elif ts is not None:
                    tag += f" (@ {int(ts)}s)"
                lines.append(f"- [{c['n']}] {tag}")
            lines.append("")
        lines.append("---")
        lines.append("")
    return "\n".join(lines)


async def main() -> None:
    init_storage(get_settings())
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    session_state: dict[str, str | None] = {}

    for conv in CONVERSATIONS:
        cid = conv["id"]
        user_id = conv.get("_user_id") or f"u_sample_{cid}"
        era = conv["era"]
        sid: str | None = session_state.get(user_id)
        if conv.get("_fresh_session"):
            sid = None
        exchanges = []
        for turn in conv["turns"]:
            new_sid, response, citations = await _run_turn(user_id, sid, turn, era)
            sid = new_sid
            exchanges.append({"user": turn, "assistant": response, "citations": citations})
            session_state[user_id] = sid
        if conv.get("_end_session") and sid:
            print(f"[{cid}] ending session and extracting memory…")
            await extract_and_write(sid)
            session_state[user_id] = None
        out = _format(conv, exchanges)
        path = OUT_DIR / f"{cid}.md"
        path.write_text(out)
        print(f"[{cid}] wrote {path}")

    # Also write a voice-mode placeholder explaining the path (voice can't be
    # auto-captured here since it requires a live audio session).
    voice_doc = (
        "# Voice mode — manual sample\n\n"
        "**Capabilities exercised:** voice, persona, rag, memory  \n"
        "**Era:** `caltech-lectures`\n\n"
        "---\n\n"
        "Voice mode connects the browser microphone via an `AudioWorkletNode` to a backend WebSocket\n"
        "(`/api/voice/ws`), which proxies to Gemini 2.5 Flash Native Audio Dialog. Function-calling for\n"
        "`retrieve` and `recall_memory` is declared to the Live session so spoken answers stay grounded.\n\n"
        "To capture a real voice transcript:\n\n"
        "1. Start backend + frontend (see README).\n"
        "2. Open <http://localhost:3000>, click the mic icon.\n"
        "3. Speak a question (e.g. 'What is the principle of least action?').\n"
        "4. The UI streams Feynman's spoken reply, with live captions and a citation drawer.\n"
        "5. Click the mic again to end. Memory is extracted at session end.\n"
    )
    (OUT_DIR / "11-voice-mode.md").write_text(voice_doc)
    print(f"wrote {OUT_DIR}/11-voice-mode.md")


if __name__ == "__main__":
    asyncio.run(main())
