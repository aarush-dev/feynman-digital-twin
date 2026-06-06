"""Transcript parser for Groq-transcribed audio clips.

Reads short .txt files (one per ~10-second audio clip), sorts them by clip
number, and groups consecutive clips into coherent passages of ~500-800 tokens.
"""

from __future__ import annotations

import glob
import logging
import re
from pathlib import Path

from app.rag.chunking import Segment, count_tokens

log = logging.getLogger(__name__)

# Target token window per grouped passage.
_PASSAGE_MIN_TOKENS = 400
_PASSAGE_TARGET_TOKENS = 650
_PASSAGE_MAX_TOKENS = 900

# Regex to extract the clip number from filenames like
# "audio__fun-to-imagine...clip123.wav.txt"
_CLIP_NUM_RE = re.compile(r"clip(\d+)")


def _extract_clip_number(path: Path) -> int:
    """Return the integer clip index from a transcript filename."""
    m = _CLIP_NUM_RE.search(path.stem)
    if m:
        return int(m.group(1))
    # Fallback: try to find any trailing number in the stem.
    nums = re.findall(r"(\d+)", path.stem)
    return int(nums[-1]) if nums else 0


def parse_transcript_dir(
    directory: str | Path,
    pattern: str = "*.txt",
    source_title: str = "",
) -> list[Segment]:
    """Parse a directory of short transcript clips into coherent Segments.

    Each .txt file is expected to contain a short transcript snippet (1-3
    sentences from a ~10-second audio clip).  Files are sorted by clip number,
    then concatenated into passages of ~500-800 tokens so the downstream
    chunker receives reasonably-sized units.
    """
    directory = Path(directory)
    if not directory.is_dir():
        log.warning("transcript directory does not exist: %s", directory)
        return []

    # Collect and sort files by clip number.
    matched = sorted(directory.glob(pattern), key=_extract_clip_number)
    if not matched:
        log.warning("no files matched pattern %r in %s", pattern, directory)
        return []

    log.info(
        "parse_transcript_dir: %d files in %s (pattern=%s)",
        len(matched),
        directory,
        pattern,
    )

    segments: list[Segment] = []
    buf_texts: list[str] = []
    buf_tokens = 0
    buf_start_clip: int | None = None

    def _flush() -> None:
        nonlocal buf_texts, buf_tokens, buf_start_clip
        if not buf_texts:
            return
        text = " ".join(buf_texts)
        text = " ".join(text.split())  # normalize whitespace
        if len(text) >= 20:
            segments.append(
                Segment(
                    text=text,
                    section=source_title or None,
                )
            )
        buf_texts = []
        buf_tokens = 0
        buf_start_clip = None

    for path in matched:
        try:
            clip_text = path.read_text(encoding="utf-8").strip()
        except Exception as e:
            log.warning("failed to read %s: %s", path, e)
            continue
        if not clip_text:
            continue

        clip_num = _extract_clip_number(path)
        tok_count = count_tokens(clip_text)

        if buf_start_clip is None:
            buf_start_clip = clip_num

        buf_texts.append(clip_text)
        buf_tokens += tok_count

        if buf_tokens >= _PASSAGE_TARGET_TOKENS:
            _flush()

    _flush()

    log.info(
        "parse_transcript_dir: produced %d segments from %d files",
        len(segments),
        len(matched),
    )
    return segments
