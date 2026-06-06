"""Orchestrate ingestion: parse → chunk → embed → upsert (Chroma + SQLite)."""

from __future__ import annotations

import json
import logging
import time
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

import yaml
from sqlmodel import Session, select

from app.config import get_settings
from app.deps import get_collection, get_engine
from app.memory.models import Chunk as ChunkRow
from app.rag.chunking import Chunk, chunk_segments
from app.rag.embed import embed_texts
from app.rag.parsers.html import parse_html
from app.rag.parsers.pdf import parse_pdf
from app.rag.parsers.transcript import parse_transcript_dir
from app.rag.parsers.youtube import parse_youtube

log = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s — %(message)s")


@dataclass
class IngestStats:
    source_id: str
    chunk_count: int
    skipped_existing: int


def _load_manifest() -> dict:
    p = get_settings().resolve_path("../data/sources.manifest.yaml")
    with open(p) as f:
        return yaml.safe_load(f)


_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/17.0 Safari/605.1.15"
)


def _http_get(url: str) -> str:
    headers = {
        "User-Agent": _UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-US,en;q=0.9",
    }
    # Caltech (feynmanlectures.caltech.edu) requires a same-origin Referer.
    if "feynmanlectures.caltech.edu" in url:
        headers["Referer"] = "https://www.feynmanlectures.caltech.edu/"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=30) as r:
        return r.read().decode("utf-8", errors="replace")


_HTTP_SLEEP_SEC = 0.4
_HTTP_MAX_RETRIES = 3


def _download_to_raw(url: str, dest_name: str) -> Path:
    s = get_settings()
    raw_dir = s.resolve_path("../data/raw")
    raw_dir.mkdir(parents=True, exist_ok=True)
    dest = raw_dir / dest_name
    if dest.exists():
        return dest
    log.info("downloading %s → %s", url, dest)
    last_err: Exception | None = None
    for attempt in range(_HTTP_MAX_RETRIES):
        try:
            html = _http_get(url)
            dest.write_text(html, encoding="utf-8")
            time.sleep(_HTTP_SLEEP_SEC)
            return dest
        except urllib.error.HTTPError as e:
            last_err = e
            if e.code in (403, 429, 503) and attempt + 1 < _HTTP_MAX_RETRIES:
                backoff = 2.0 * (2 ** attempt)
                log.warning("http %d for %s; backing off %.1fs", e.code, url, backoff)
                time.sleep(backoff)
                continue
            raise
    if last_err:
        raise last_err
    return dest


def _chunk_id(source_id: str, seq: int) -> str:
    return f"{source_id}:c{seq:04d}"


def _existing_chunk_ids(source_id: str) -> set[str]:
    engine = get_engine()
    with Session(engine) as s:
        rows = s.exec(select(ChunkRow.chunk_id).where(ChunkRow.source_id == source_id)).all()
    return set(rows)


def _persist_chunks(
    source_id: str,
    chunks: list[Chunk],
    embeddings: list[list[float]],
    base_meta: dict,
) -> None:
    coll = get_collection("corpus")
    ids = [_chunk_id(source_id, c.seq) for c in chunks]
    documents = [c.text for c in chunks]
    metadatas: list[dict] = []
    for c in chunks:
        m = {**base_meta}
        if c.section:
            m["section"] = c.section
        if c.page is not None:
            m["page"] = c.page
        if c.timestamp_start is not None:
            m["timestamp_start"] = c.timestamp_start
            m["timestamp_end"] = c.timestamp_end or c.timestamp_start
        metadatas.append(m)

    # Chroma upsert
    coll.upsert(ids=ids, documents=documents, embeddings=embeddings, metadatas=metadatas)

    # SQLite mirror for BM25 + citation lookup
    engine = get_engine()
    with Session(engine) as s:
        for cid, c, m in zip(ids, chunks, metadatas, strict=False):
            existing = s.get(ChunkRow, cid)
            row = ChunkRow(
                chunk_id=cid,
                source_id=source_id,
                text=c.text,
                metadata_json=json.dumps(m),
            )
            if existing:
                existing.text = row.text
                existing.metadata_json = row.metadata_json
            else:
                s.add(row)
        s.commit()


def ingest_source(entry: dict, subset_filter: str | None = None) -> IngestStats:
    sid = entry["source_id"]
    if subset_filter and not sid.startswith(subset_filter):
        # subset filter is a prefix match against source_id
        log.info("skipping %s (not in subset %s)", sid, subset_filter)
        return IngestStats(sid, 0, 0)

    base_meta = {
        "source_id": sid,
        "title": entry["title"],
        "source_type": entry["source_type"],
        "year": entry["year"],
        "era": entry["era"],
        "author": entry.get("author", "Feynman"),
        "license": entry.get("license", "unknown"),
    }
    parser = entry["parser"]
    segments = []

    if parser == "html":
        if "url" in entry:
            base_meta["url"] = entry["url"]
            local = _download_to_raw(entry["url"], f"{sid}.html")
            html = local.read_text(encoding="utf-8")
            segments = parse_html(html, source_title=entry["title"])
        elif "chapter_pattern" in entry:
            base_meta["url"] = entry.get("url_base", "")
            for ch in range(1, entry["chapter_count"] + 1):
                url = entry["chapter_pattern"].format(ch=ch)
                try:
                    local = _download_to_raw(url, f"{sid}.ch{ch:02d}.html")
                    html = local.read_text(encoding="utf-8")
                except Exception as e:
                    log.warning("failed chapter %d of %s: %s", ch, sid, e)
                    continue
                ch_segments = parse_html(html, source_title=f"{entry['title']} — Ch. {ch}")
                for seg in ch_segments:
                    seg.meta["chapter"] = ch
                segments.extend(ch_segments)
    elif parser == "html_local":
        # Use files already present in data/raw/. Skip missing ones silently.
        base_meta["url"] = entry.get("url_base", "")
        s = get_settings()
        raw_dir = s.resolve_path("../data/raw")
        for ch in range(1, entry["chapter_count"] + 1):
            fname = entry["local_pattern"].format(ch=ch)
            path = raw_dir / fname
            if not path.exists():
                continue
            try:
                html = path.read_text(encoding="utf-8")
            except Exception as e:
                log.warning("read failed for %s: %s", path, e)
                continue
            base = entry.get("base_title", entry["title"])
            ch_segments = parse_html(html, source_title=f"{base} — Ch. {ch}")
            for seg in ch_segments:
                seg.meta["chapter"] = ch
            segments.extend(ch_segments)
    elif parser == "pdf":
        s = get_settings()
        path = s.resolve_path(f"../data/raw/{entry['path']}")
        if not path.exists():
            log.warning("skipping %s — PDF not found at %s", sid, path)
            return IngestStats(sid, 0, 0)
        base_meta["path"] = str(path)
        segments = parse_pdf(path)
    elif parser == "youtube":
        base_meta["url"] = f"https://www.youtube.com/watch?v={entry['video_ids'][0]}"
        for vid in entry.get("video_ids", []):
            try:
                vid_segments = parse_youtube(vid)
            except Exception as e:
                log.warning("youtube transcript fetch failed for %s: %s", vid, e)
                continue
            for seg in vid_segments:
                seg.meta["video_id"] = vid
            segments.extend(vid_segments)
    elif parser == "transcript_local":
        s = get_settings()
        transcript_dir = s.resolve_path(entry.get("directory", ""))
        pattern = entry.get("pattern", "*.txt")
        if not transcript_dir.is_dir():
            log.warning("skipping %s — transcript dir not found at %s", sid, transcript_dir)
            return IngestStats(sid, 0, 0)
        segments = parse_transcript_dir(
            transcript_dir, pattern=pattern, source_title=entry["title"]
        )
    else:
        log.warning("unknown parser %s for %s", parser, sid)
        return IngestStats(sid, 0, 0)

    if not segments:
        log.warning("no segments produced for %s", sid)
        return IngestStats(sid, 0, 0)

    chunks = chunk_segments(segments)
    if not chunks:
        return IngestStats(sid, 0, 0)

    log.info("ingest %s — %d segments → %d chunks", sid, len(segments), len(chunks))

    # Skip already-embedded chunks (by chunk_id) — embedding cache also handles re-embeds cheaply.
    existing = _existing_chunk_ids(sid)
    fresh_chunks = [c for c in chunks if _chunk_id(sid, c.seq) not in existing]
    if not fresh_chunks:
        log.info("ingest %s — all %d chunks already present", sid, len(chunks))
        return IngestStats(sid, 0, len(chunks))

    log.info("ingest %s — embedding %d new chunks", sid, len(fresh_chunks))
    embeddings = embed_texts((c.text for c in fresh_chunks), task_type="RETRIEVAL_DOCUMENT")
    _persist_chunks(sid, fresh_chunks, embeddings, base_meta)
    return IngestStats(sid, len(fresh_chunks), len(chunks) - len(fresh_chunks))


def run_ingest(subset: str | None = None) -> list[IngestStats]:
    manifest = _load_manifest()
    stats: list[IngestStats] = []
    s = get_settings()
    effective_subset = subset if subset is not None else (
        None if s.CORPUS_SUBSET == "full" else s.CORPUS_SUBSET
    )
    for entry in manifest.get("sources", []):
        try:
            st = ingest_source(entry, subset_filter=effective_subset)
        except Exception as e:
            log.exception("ingest failed for %s: %s", entry.get("source_id"), e)
            st = IngestStats(entry.get("source_id", "?"), 0, 0)
        stats.append(st)
        log.info("done: %s", asdict(st))
    return stats
