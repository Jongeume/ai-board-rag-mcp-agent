import math

import pytest

from app.rag.documents import build_chunks
from tests.fakes import FAKE_VOCAB, SAMPLE_POSTS, fake_embed, fake_generate_factory


def test_fake_embed_is_deterministic_and_normalized():
    texts = ["문맥 문맥 교환 질문", "오늘 점심 메뉴", ""]
    vectors = fake_embed(texts, "document")

    assert fake_embed(texts, "document") == vectors
    assert fake_embed(texts, "query") == vectors
    assert [math.hypot(*vector) for vector in vectors] == pytest.approx([1.0, 1.0, 1.0], abs=1e-6)
    norm = math.hypot(2, 1, 0.1)
    assert vectors[0][FAKE_VOCAB.index("문맥")] == pytest.approx(2 / norm)
    assert vectors[0][FAKE_VOCAB.index("교환")] == pytest.approx(1 / norm)
    assert vectors[0][-1] == pytest.approx(0.1 / norm)
    assert vectors[1] == vectors[2] == [0.0] * len(FAKE_VOCAB) + [1.0]


def test_sample_post_ranking_and_unrelated_query_scores():
    chunks = build_chunks(SAMPLE_POSTS)
    documents = fake_embed([chunk["text"] for chunk in chunks], "document")
    question, unrelated = fake_embed(["문맥 교환 비용", "오늘 점심 메뉴"], "query")
    scores = sorted(
        (
            (math.fsum(a * b for a, b in zip(question, vector, strict=True)), chunk["metadata"]["post_id"])
            for chunk, vector in zip(chunks, documents, strict=True)
        ),
        reverse=True,
    )

    assert scores[0][1] == 1
    assert scores[0][0] - scores[1][0] >= 0.2
    assert max(math.fsum(a * b for a, b in zip(unrelated, vector, strict=True)) for vector in documents) < 0.3


def test_fake_generate_returns_configured_reply():
    generate = fake_generate_factory("가짜 답변")

    assert generate("첫 질문") == generate("다른 질문") == "가짜 답변"
