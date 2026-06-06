"""HTML parser. Optimized for the structured Caltech Feynman Lectures site,
but works generically for any prose HTML (Nobel Lecture, Cargo Cult, Rogers
Appendix F)."""

from __future__ import annotations

from bs4 import BeautifulSoup

from app.rag.chunking import Segment


def parse_html(html: str, source_title: str | None = None) -> list[Segment]:
    soup = BeautifulSoup(html, "lxml")

    # Strip noise
    for tag in soup(["script", "style", "nav", "footer", "header"]):
        tag.decompose()

    # Try to find a main content container
    main = soup.find("main") or soup.find("article") or soup.body or soup

    segments: list[Segment] = []
    current_section: str | None = source_title

    # Walk top-level block elements; group paragraphs under the most recent heading.
    paragraph_buf: list[str] = []

    def flush() -> None:
        nonlocal paragraph_buf
        if not paragraph_buf:
            return
        text = " ".join(p for p in paragraph_buf if p)
        text = " ".join(text.split())
        if len(text) >= 20:
            segments.append(Segment(text=text, section=current_section))
        paragraph_buf = []

    for el in main.descendants:
        if getattr(el, "name", None) is None:
            continue
        if el.name in ("h1", "h2", "h3", "h4"):
            flush()
            current_section = el.get_text(" ", strip=True) or current_section
        elif el.name in ("p", "li", "blockquote"):
            t = el.get_text(" ", strip=True)
            if t:
                paragraph_buf.append(t)
    flush()

    # Fallback: if the page had no structured paragraphs, take all text.
    if not segments:
        text = main.get_text(" ", strip=True)
        text = " ".join(text.split())
        if text:
            segments.append(Segment(text=text, section=source_title))

    return segments
