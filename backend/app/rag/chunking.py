"""Length-bounded chunker with structure hints.

Inputs are pre-segmented (sections / paragraphs). Output chunks target
500–800 tokens with ~80-token overlap, never breaking a sentence mid-word.

We use tiktoken's cl100k tokenizer as a portable proxy for token count;
exact Gemini tokenization is not exposed, but cl100k is close enough for
chunk-budgeting purposes.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import tiktoken

_ENC = tiktoken.get_encoding("cl100k_base")

TARGET_TOKENS = 700
MIN_TOKENS = 250
MAX_TOKENS = 900
OVERLAP_TOKENS = 80


@dataclass
class Segment:
    """A pre-chunked unit of source text (a section, paragraph, or transcript window)."""

    text: str
    section: str | None = None  # human-readable section name
    page: int | None = None
    timestamp_start: float | None = None
    timestamp_end: float | None = None
    meta: dict = field(default_factory=dict)


@dataclass
class Chunk:
    text: str
    section: str | None
    page: int | None
    timestamp_start: float | None
    timestamp_end: float | None
    seq: int
    token_count: int


def count_tokens(text: str) -> int:
    return len(_ENC.encode(text))


def _split_sentences(text: str) -> list[str]:
    # Pragmatic regex-based sentence split. Avoids dragging in NLTK.
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z(])", text.strip())
    return [p for p in parts if p]


def _pack_sentences(sentences: list[str]) -> list[tuple[str, int]]:
    """Pack sentences into windows close to TARGET_TOKENS with OVERLAP_TOKENS overlap."""
    windows: list[tuple[str, int]] = []
    buf: list[str] = []
    buf_tokens = 0

    def flush() -> None:
        nonlocal buf, buf_tokens
        if buf:
            text = " ".join(buf).strip()
            windows.append((text, buf_tokens))
            # carry overlap
            carry: list[str] = []
            carry_tokens = 0
            for s in reversed(buf):
                t = count_tokens(s)
                if carry_tokens + t > OVERLAP_TOKENS:
                    break
                carry.insert(0, s)
                carry_tokens += t
            buf = list(carry)
            buf_tokens = carry_tokens

    for s in sentences:
        t = count_tokens(s)
        if t > MAX_TOKENS:
            # very long sentence — flush buffer, emit it alone (truncated split by tokens)
            flush()
            ids = _ENC.encode(s)
            for i in range(0, len(ids), TARGET_TOKENS):
                piece_ids = ids[i : i + TARGET_TOKENS]
                windows.append((_ENC.decode(piece_ids), len(piece_ids)))
            continue
        if buf_tokens + t > TARGET_TOKENS and buf_tokens >= MIN_TOKENS:
            flush()
        buf.append(s)
        buf_tokens += t

    if buf and buf_tokens >= MIN_TOKENS:
        windows.append((" ".join(buf).strip(), buf_tokens))
    elif buf and windows:
        # tail too small — merge into last
        last_text, last_tokens = windows[-1]
        windows[-1] = (last_text + " " + " ".join(buf).strip(), last_tokens + buf_tokens)
    elif buf:
        windows.append((" ".join(buf).strip(), buf_tokens))

    return windows


def chunk_segments(segments: list[Segment]) -> list[Chunk]:
    """Convert a list of pre-segmented inputs into final Chunks."""
    out: list[Chunk] = []
    seq = 0
    for seg in segments:
        sentences = _split_sentences(seg.text)
        if not sentences:
            continue
        windows = _pack_sentences(sentences)
        for text, n_tok in windows:
            out.append(
                Chunk(
                    text=text,
                    section=seg.section,
                    page=seg.page,
                    timestamp_start=seg.timestamp_start,
                    timestamp_end=seg.timestamp_end,
                    seq=seq,
                    token_count=n_tok,
                )
            )
            seq += 1
    return out
