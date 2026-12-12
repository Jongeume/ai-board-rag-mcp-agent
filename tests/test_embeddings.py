import math
from types import SimpleNamespace

import pytest

from app import llm
from app.rag import embeddings


_sdk_call = embeddings._call_embed


def test_missing_key_raises_without_network(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    with pytest.raises(llm.LLMError) as error:
        embeddings.embed_texts(["질문"], "query")

    assert str(error.value) == "GEMINI_API_KEY가 설정되지 않았습니다"


@pytest.mark.parametrize(
    ("task", "task_type", "model_env", "model"),
    [
        ("document", "RETRIEVAL_DOCUMENT", "", "gemini-embedding-001"),
        ("query", "RETRIEVAL_QUERY", " custom-embedding ", "custom-embedding"),
    ],
)
def test_passes_task_type_key_and_model(monkeypatch, task, task_type, model_env, model):
    monkeypatch.setenv("GEMINI_API_KEY", " k ")
    monkeypatch.setenv("GEMINI_EMBED_MODEL", model_env)

    def fake_call(texts, actual_task_type, api_key, actual_model):
        assert (texts, actual_task_type, api_key, actual_model) == (["텍스트"], task_type, "k", model)
        return [[3.0, 4.0]]

    monkeypatch.setattr(embeddings, "_call_embed", fake_call)
    vector, = embeddings.embed_texts(["텍스트"], task)

    assert vector == pytest.approx([0.6, 0.8])
    assert math.hypot(*vector) == pytest.approx(1.0, abs=1e-6)


def test_batches_250_inputs_and_preserves_order(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    texts = [str(i) for i in range(250)]
    batches = []

    def fake_call(batch, task_type, api_key, model):
        batches.append(batch)
        return [[1.0, float(text)] for text in batch]

    monkeypatch.setattr(embeddings, "_call_embed", fake_call)
    result = embeddings.embed_texts(texts, "document")

    assert batches == [texts[:100], texts[100:200], texts[200:]]
    assert len(result) == 250
    assert [second / first for first, second in result] == pytest.approx(range(250))


def test_response_count_must_match_input(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setattr(embeddings, "_call_embed", lambda *args: [[1.0]])

    with pytest.raises(llm.LLMError) as error:
        embeddings.embed_texts(["첫 글", "둘째 글"], "document")

    assert str(error.value) == "Gemini 임베딩 결과 개수가 입력과 다릅니다"


def test_zero_vector_raises_llm_error(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setattr(embeddings, "_call_embed", lambda *args: [[0.0, 0.0]])

    with pytest.raises(llm.LLMError) as error:
        embeddings.embed_texts(["텍스트"], "document")

    assert str(error.value) == "Gemini가 정규화할 수 없는 임베딩을 돌려주었습니다"


class RateLimitError(Exception):
    code = 429


@pytest.mark.parametrize(
    ("exception", "message"),
    [
        (RateLimitError, "무료 호출 한도를 넘었습니다. 분당 한도면 잠시 후, 일일 한도면 내일 다시 시도하세요"),
        (TimeoutError, "Gemini 응답이 30초 안에 오지 않았습니다"),
    ],
)
def test_sdk_errors_use_llm_messages(monkeypatch, exception, message):
    monkeypatch.setenv("GEMINI_API_KEY", "k")

    def fake_call(*args):
        raise exception()

    monkeypatch.setattr(embeddings, "_call_embed", fake_call)
    with pytest.raises(llm.LLMError) as error:
        embeddings.embed_texts(["텍스트"], "query")

    assert str(error.value) == message


def test_empty_input_skips_key_check_and_call(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    assert embeddings.embed_texts([], "document") == []


def test_text_is_truncated_to_first_2000_characters(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "k")
    prefix = "가" * 2000

    def fake_call(texts, task_type, api_key, model):
        assert texts == [prefix, "짧은 글"]
        return [[1.0], [1.0]]

    monkeypatch.setattr(embeddings, "_call_embed", fake_call)
    assert embeddings.embed_texts([prefix + "나", "짧은 글"], "document") == [[1.0], [1.0]]


def test_sdk_call_passes_embedding_config_without_network(monkeypatch):
    class FakeModels:
        def embed_content(self, *, model, contents, config):
            assert model == "embedding-model"
            assert contents == ["텍스트"]
            assert config.task_type == "RETRIEVAL_QUERY"
            assert config.output_dimensionality == 768
            return SimpleNamespace(embeddings=[SimpleNamespace(values=[3.0, 4.0])])

    def fake_client(*, api_key, http_options):
        assert api_key == "k"
        assert http_options.timeout == llm._http_options().timeout
        return SimpleNamespace(models=FakeModels())

    monkeypatch.setattr(embeddings.genai, "Client", fake_client)
    assert _sdk_call(["텍스트"], "RETRIEVAL_QUERY", "k", "embedding-model") == [[3.0, 4.0]]


def test_conftest_blocks_real_embed_call():
    with pytest.raises(pytest.fail.Exception) as error:
        embeddings._call_embed(["텍스트"], "RETRIEVAL_DOCUMENT", "k", "model")

    assert str(error.value) == "실제 임베딩 호출 금지"
