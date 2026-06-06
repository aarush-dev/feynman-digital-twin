from app.rag.chunking import (
    MAX_TOKENS,
    MIN_TOKENS,
    TARGET_TOKENS,
    Segment,
    chunk_segments,
    count_tokens,
)


def test_short_segment_passes_through_as_one_chunk():
    seg = Segment(text="This is a short paragraph. It has two sentences.", section="intro")
    out = chunk_segments([seg])
    # too small to form a full chunk, but should still emit at least one
    assert len(out) >= 1
    assert "short paragraph" in out[0].text


def test_long_segment_splits_into_multiple_chunks_with_overlap():
    sent = "Suppose you have a particle that goes from point A to point B. "
    big_text = sent * 200  # ~ thousands of tokens
    seg = Segment(text=big_text, section="path-integrals", page=42)
    chunks = chunk_segments([seg])
    assert len(chunks) >= 2
    for c in chunks:
        # respect rough token budget
        assert c.token_count <= MAX_TOKENS + 5
        assert c.section == "path-integrals"
        assert c.page == 42
    # overlap: consecutive chunks should share at least one sentence (substring)
    overlap_found = any(
        chunks[i].text.split(".")[-2:][0].strip() in chunks[i + 1].text
        for i in range(len(chunks) - 1)
    )
    assert overlap_found, "expected sentence-level overlap between consecutive chunks"


def test_timestamp_metadata_preserved():
    seg = Segment(
        text="One. Two. Three. " * 50,
        section=None,
        timestamp_start=12.5,
        timestamp_end=87.0,
    )
    chunks = chunk_segments([seg])
    assert all(c.timestamp_start == 12.5 for c in chunks)
    assert all(c.timestamp_end == 87.0 for c in chunks)


def test_target_min_max_invariants():
    # sanity bounds
    assert MIN_TOKENS < TARGET_TOKENS < MAX_TOKENS
    assert count_tokens("hello world") >= 1
