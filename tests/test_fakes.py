import math

import pytest

from app import llm
from app.agent import chat_model
from app.rag import embeddings
from tests import fakes
from tests.fakes import FAKE_VOCAB, fake_embed, fake_generate_factory


def test_fake_embed_is_deterministic_and_normalized():
    texts = ["문맥 문맥 교환 질문", "오늘 점심 메뉴", ""]
    vectors = fake_embed(texts, "document")

    assert fake_embed(texts, "document") == vectors
    assert fake_embed(texts, "query") == vectors
    assert [math.hypot(*vector) for vector in vectors] == pytest.approx([1.0, 1.0, 1.0], abs=1e-6)
    norm = math.hypot(2, 1, 0.1)
    assert vectors[0][FAKE_VOCAB.index("문맥")] == pytest.approx(2 / norm)
    assert vectors[0][FAKE_VOCAB.index("교환")] == pytest.approx(1 / norm)
    assert vectors[0][len(FAKE_VOCAB)] == pytest.approx(0.1 / norm)
    padding = [0.0] * (768 - len(FAKE_VOCAB) - 1)
    assert vectors[0][len(FAKE_VOCAB) + 1:] == padding
    assert vectors[1] == vectors[2] == [0.0] * len(FAKE_VOCAB) + [1.0] + padding


def test_hash_embed_is_deterministic_and_normalized():
    texts = ["문맥 교환", "검색 청크", "가", ""]
    vectors = fakes.hash_embed(texts, "document")

    assert fakes.hash_embed(texts, "query") == vectors
    assert all(len(vector) == 768 for vector in vectors)
    assert len({tuple(vector) for vector in vectors}) == len(texts)
    assert [math.hypot(*vector) for vector in vectors] == pytest.approx([1.0] * len(texts))


def test_conftest_blocks_real_gemini_calls():
    with pytest.raises(pytest.fail.Exception) as error:
        llm._call_gemini("x", "k", "m")
    assert str(error.value) == "실제 Gemini 호출 금지"

    with pytest.raises(pytest.fail.Exception) as error:
        embeddings._call_embed(["텍스트"], "RETRIEVAL_DOCUMENT", "k", "model")
    assert str(error.value) == "실제 임베딩 호출 금지"

    with pytest.raises(pytest.fail.Exception) as error:
        chat_model.make_chat_model()
    assert str(error.value) == "실제 채팅 모델 생성 금지"


def test_fake_generate_returns_configured_reply():
    generate = fake_generate_factory("가짜 답변")

    assert generate("첫 질문") == generate("다른 질문") == "가짜 답변"
