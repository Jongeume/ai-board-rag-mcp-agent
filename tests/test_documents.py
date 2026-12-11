import pytest

from app.rag.documents import build_chunks, chunk_text, post_to_document


POST = {"id": 7, "title": "T", "body": "B", "tags": ["os", "rag"], "created_at": "2026-12-01T09:00:00",
        "comments": [{"author": "s2", "body": "C"}]}

def test_document_has_all_parts():
    d = post_to_document(POST)
    assert d["header"] == "제목: T\n태그: os, rag"
    assert "본문:\nB" in d["content"] and "- s2: C" in d["content"]
    assert d["metadata"] == {"post_id": 7, "title": "T", "tags": ["os", "rag"], "created_at": "2026-12-01T09:00:00"}

def test_short_text_is_one_chunk():
    assert chunk_text("짧은 글", 500, 100) == ["짧은 글"]

def test_boundary_lengths():
    assert chunk_text("가" * 500, 500, 100) == ["가" * 500]
    assert len(chunk_text("가" * 501, 500, 100)) == 2
    assert chunk_text("", 500, 100) == [] and chunk_text("  \n\n ", 500, 100) == []

def test_450_char_paragraphs_still_respect_limit():
    text = "가" * 450 + "\n\n" + "나" * 450
    chunks = chunk_text(text, 500, 100)
    assert all(len(c) <= 500 for c in chunks)
    for a, b in zip(chunks, chunks[1:]):
        assert b.startswith(a[-100:])
    assert sum(c.count("가") for c in chunks) >= 450 and sum(c.count("나") for c in chunks) >= 450
    assert [len(c) for c in chunks] == [450, 500, 152]

def test_no_blank_line_inside_a_paragraph():
    text = "가" * 450 + "\n\n" + "나" * 450
    for c in chunk_text(text, 500, 100) + chunk_text("다" * 1300, 500, 100):
        for ch in "가나다":
            assert f"{ch}\n\n{ch}" not in c, c

def test_long_text_chunks_respect_size_and_overlap():
    text = "\n\n".join(f"문단{i} " + "가" * 180 for i in range(8))
    chunks = chunk_text(text, 500, 100)
    assert len(chunks) > 1 and all(len(c) <= 500 for c in chunks)
    for a, b in zip(chunks, chunks[1:]):
        assert b.startswith(a[-100:])
    paragraphs = text.split("\n\n")
    for p in paragraphs:
        assert any(p[:20] in c for c in chunks)

def test_single_huge_paragraph_is_split():
    chunks = chunk_text("가" * 1300, 500, 100)
    assert len(chunks) >= 3 and all(len(c) <= 500 for c in chunks)

@pytest.mark.parametrize("overlap", [-1, 498, 500])
def test_bad_overlap_raises(overlap):
    with pytest.raises(ValueError):
        chunk_text("x" * 600, 500, overlap)

def test_build_chunks_prefixes_header_and_ids():
    long_post = dict(POST, body="가" * 1300)
    chunks = build_chunks([long_post])
    assert [c["chunk_id"] for c in chunks][:2] == ["7-0", "7-1"]
    assert all(c["text"].startswith("제목: T\n태그: os, rag\n\n") for c in chunks)
    assert all(c["metadata"]["post_id"] == 7 for c in chunks)
