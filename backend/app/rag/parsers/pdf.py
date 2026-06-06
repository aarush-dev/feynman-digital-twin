"""PDF parser using PyMuPDF. Emits one Segment per page with section hints from
the document's TOC when available."""

from __future__ import annotations

from pathlib import Path

import pymupdf

from app.rag.chunking import Segment


def parse_pdf(path: Path) -> list[Segment]:
    doc = pymupdf.open(path)
    try:
        toc = doc.get_toc(simple=True)  # [[level, title, page1based], ...]
    except Exception:
        toc = []

    def section_at(page1: int) -> str | None:
        sec: str | None = None
        for level, title, p in toc:
            if p <= page1:
                sec = title
            else:
                break
        return sec

    segments: list[Segment] = []
    for i, page in enumerate(doc):
        text = page.get_text("text") or ""
        text = " ".join(text.split())  # normalize whitespace
        if not text.strip():
            continue
        segments.append(
            Segment(
                text=text,
                section=section_at(i + 1),
                page=i + 1,
            )
        )
    doc.close()
    return segments
