"""YouTube transcript parser. Groups raw caption segments into 60–90 second
windows so chunks are coherent and citations have useful timestamps."""

from __future__ import annotations

from youtube_transcript_api import YouTubeTranscriptApi

from app.rag.chunking import Segment

WINDOW_SECONDS = 75.0


def parse_youtube(video_id: str) -> list[Segment]:
    api = YouTubeTranscriptApi()
    try:
        transcript = api.fetch(video_id)
    except Exception as e:
        raise RuntimeError(f"failed to fetch transcript for {video_id}: {e}") from e

    items = list(transcript)  # iterable of FetchedTranscriptSnippet
    segments: list[Segment] = []
    buf_text: list[str] = []
    buf_start: float | None = None
    buf_end: float = 0.0

    def flush() -> None:
        nonlocal buf_text, buf_start, buf_end
        if buf_text and buf_start is not None:
            text = " ".join(buf_text).replace("\n", " ").strip()
            text = " ".join(text.split())
            if text:
                segments.append(
                    Segment(
                        text=text,
                        timestamp_start=buf_start,
                        timestamp_end=buf_end,
                        section=None,
                    )
                )
        buf_text = []
        buf_start = None

    for item in items:
        start = float(getattr(item, "start", 0.0))
        duration = float(getattr(item, "duration", 0.0))
        text = (getattr(item, "text", "") or "").strip()
        if not text:
            continue
        # Drop pure meta cues from auto-captions: [Music], [Applause], [Laughter].
        clean = text
        if clean.startswith("[") and clean.endswith("]"):
            continue
        # also strip bracketed inline cues
        import re as _re
        clean = _re.sub(r"\[[^\]]*\]", "", clean).strip()
        if not clean:
            continue
        if buf_start is None:
            buf_start = start
        buf_end = start + duration
        buf_text.append(clean)
        if buf_end - buf_start >= WINDOW_SECONDS:
            flush()

    flush()
    return segments
