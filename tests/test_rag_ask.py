from pathlib import Path
from unittest.mock import Mock

import pytest

from app import create_app, db, llm
from app.rag import embeddings, store
from app.rag.ask import INSUFFICIENT_ANSWER, answer_question
from tests.fakes import SAMPLE_POSTS, fake_embed, make_index, seed_sample_posts


ASK_URL = "/api/rag/ask"
QUESTION = "문맥 교환 비용"
NO_EVIDENCE = "근거가 부족합니다. 관련 게시글을 찾지 못했습니다."


def test_answer_uses_search_hits_as_evidence(tmp_path, monkeypatch):
    hits = [
        {"post_id": 8, "title": "문맥 교환 원리", "score": 0.87654, "text": "주소 공간이 바뀝니다."},
        {"post_id": 2, "title": "비용 비교", "score": 0.67, "text": "스레드는 주소 공간을 공유합니다."},
        {"post_id": 3, "title": "다른 주제", "score": 0.66999, "text": "검색 점수가 낮은 글입니다."},
    ]
    search = Mock(return_value=hits)
    monkeypatch.setattr(store, "search", search)
    embed = Mock(return_value=[[1.0, 0.0]])
    generate = Mock(return_value="답변에 지어낸 출처가 있습니다. (글 #999)")
    path = tmp_path / "index"

    result = answer_question(QUESTION, path, embed, generate, k=3)

    embed.assert_called_once_with([QUESTION], "query")
    search.assert_called_once_with(path, [1.0, 0.0], k=3)
    assert generate.call_count == 1
    prompt = generate.call_args.args[0]
    for text in (
        QUESTION, "근거가 부족합니다", "(글 #ID)",
        "[글 #8] 문맥 교환 원리\n주소 공간이 바뀝니다.",
        "[글 #2] 비용 비교\n스레드는 주소 공간을 공유합니다.",
    ):
        assert text in prompt
    assert "[글 #3]" not in prompt
    assert result == {
        "answer": generate.return_value,
        "sources": [
            {"post_id": 8, "title": "문맥 교환 원리", "score": 0.877},
            {"post_id": 2, "title": "비용 비교", "score": 0.67},
        ],
        "insufficient": False,
    }


@pytest.mark.parametrize("score", [None, 0.65175, 0.66999])
def test_no_hit_at_threshold_skips_generation(tmp_path, monkeypatch, score):
    hits = [] if score is None else [
        {"post_id": 1, "title": "관련 없는 글", "score": score, "text": "본문"}
    ]
    monkeypatch.setattr(store, "search", Mock(return_value=hits))
    generate = Mock()

    result = answer_question(QUESTION, tmp_path / "index", fake_embed, generate)

    generate.assert_not_called()
    assert INSUFFICIENT_ANSWER == NO_EVIDENCE
    assert result == {"answer": NO_EVIDENCE, "sources": [], "insufficient": True}


def test_context_limit_preserves_ranked_prefix_and_sources(tmp_path, monkeypatch):
    hits = [
        {"post_id": 1, "title": "첫 글", "score": 0.9, "text": "가" * 1900},
        {"post_id": 2, "title": "둘째 글", "score": 0.8, "text": "나" * 1900},
        {"post_id": 3, "title": "넘치는 글", "score": 0.7, "text": "다" * 300},
        {"post_id": 4, "title": "짧은 글", "score": 0.6, "text": "라"},
    ]
    monkeypatch.setattr(store, "search", Mock(return_value=hits))
    generate = Mock(return_value="근거가 부족합니다. 글에 답이 없습니다.")

    result = answer_question(QUESTION, tmp_path / "index", fake_embed, generate)

    assert generate.call_count == 1
    prompt = generate.call_args.args[0]
    context = prompt[prompt.index("[글 #1]"):prompt.index("\n\n질문:")]
    assert len(context) <= 4000
    assert context == (
        f"[글 #1] 첫 글\n{hits[0]['text']}\n\n[글 #2] 둘째 글\n{hits[1]['text']}"
    )
    assert result == {
        "answer": generate.return_value,
        "sources": [
            {"post_id": 1, "title": "첫 글", "score": 0.9},
            {"post_id": 2, "title": "둘째 글", "score": 0.8},
        ],
        "insufficient": True,
    }


def test_single_hit_larger_than_context_skips_generation(tmp_path, monkeypatch):
    hit = {"post_id": 1, "title": "긴 글", "score": 0.9, "text": "가" * 4000}
    monkeypatch.setattr(store, "search", Mock(return_value=[hit]))
    generate = Mock()

    result = answer_question(QUESTION, tmp_path / "index", fake_embed, generate)

    generate.assert_not_called()
    assert result == {"answer": NO_EVIDENCE, "sources": [], "insufficient": True}


@pytest.fixture
def indexed_url(app):
    seed_sample_posts(app.config["DATABASE"])
    url = app.config["RAG_INDEX_PATH"]
    make_index(SAMPLE_POSTS, url)
    return url


@pytest.fixture
def generate_reply(monkeypatch):
    generate = Mock(return_value="스레드는 주소 공간을 공유합니다. (글 #999)")
    monkeypatch.setattr(embeddings, "embed_texts", fake_embed)
    monkeypatch.setattr(llm, "generate", generate)
    return generate


@pytest.mark.integration
def test_api_returns_answer_and_exact_sources(indexed_url, client, generate_reply):
    hit, = store.search(indexed_url, fake_embed([QUESTION], "query")[0], k=1)

    response = client.post(ASK_URL, json={"question": QUESTION, "k": 1})

    assert response.status_code == 200
    assert response.get_json() == {
        "answer": generate_reply.return_value,
        "sources": [
            {"post_id": SAMPLE_POSTS[0]["id"], "title": SAMPLE_POSTS[0]["title"], "score": round(hit["score"], 3)}
        ],
        "insufficient": False,
    }
    assert generate_reply.call_count == 1


@pytest.mark.integration
def test_api_unrelated_question_skips_generation(indexed_url, client, generate_reply):
    response = client.post(ASK_URL, json={"question": "오늘 점심 메뉴"})

    assert response.status_code == 200
    assert response.get_json() == {"answer": NO_EVIDENCE, "sources": [], "insufficient": True}
    generate_reply.assert_not_called()


@pytest.mark.integration
@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({}, "질문은 필수입니다"),
        ({"question": " \t\n"}, "질문은 필수입니다"),
        ({"question": 42}, "질문은 필수입니다"),
        ({"question": "가" * 501}, "질문은 500자 이하여야 합니다"),
        ({"question": QUESTION, "k": 0}, "k는 1부터 10까지의 정수여야 합니다"),
        ({"question": QUESTION, "k": 11}, "k는 1부터 10까지의 정수여야 합니다"),
        ({"question": QUESTION, "k": True}, "k는 1부터 10까지의 정수여야 합니다"),
        ({"question": QUESTION, "k": "1"}, "k는 1부터 10까지의 정수여야 합니다"),
        ([], "JSON 본문이 필요합니다"),
    ],
)
def test_api_rejects_invalid_json_values(client, monkeypatch, payload, message):
    embed = Mock()
    monkeypatch.setattr(embeddings, "embed_texts", embed)

    response = client.post(ASK_URL, json=payload)

    assert response.status_code == 400
    assert response.get_json() == {"error": message}
    embed.assert_not_called()


@pytest.mark.integration
@pytest.mark.parametrize("content_type", ["text/plain", "application/json"])
def test_api_rejects_non_json_body(client, content_type):
    response = client.post(ASK_URL, data="invalid JSON", content_type=content_type)

    assert response.status_code == 400
    assert response.get_json() == {"error": "JSON 본문이 필요합니다"}


@pytest.mark.integration
def test_api_missing_index(app, client, generate_reply, tmp_path, monkeypatch):
    monkeypatch.setitem(app.config, "RAG_INDEX_PATH", str(tmp_path / "missing"))
    response = client.post(ASK_URL, json={"question": QUESTION})

    assert response.status_code == 503
    assert response.get_json() == {"error": "검색 색인이 없습니다. scripts/build_index.py 를 먼저 실행하세요"}
    assert not Path(app.config["RAG_INDEX_PATH"]).exists()
    generate_reply.assert_not_called()


@pytest.mark.integration
def test_api_index_dimension_mismatch(indexed_url, client, monkeypatch, generate_reply):
    monkeypatch.setattr(embeddings, "embed_texts", Mock(return_value=[[1.0]]))

    response = client.post(ASK_URL, json={"question": QUESTION})

    assert response.status_code == 503
    assert response.get_json() == {
        "error": "검색 색인이 현재 임베딩 설정과 맞지 않습니다. scripts/build_index.py 로 다시 만드세요"
    }
    generate_reply.assert_not_called()


@pytest.mark.integration
@pytest.mark.parametrize(("module", "name"), [(embeddings, "embed_texts"), (llm, "generate")])
def test_api_llm_error(indexed_url, client, monkeypatch, generate_reply, module, name):
    message = "Gemini 응답이 30초 안에 오지 않았습니다"
    monkeypatch.setattr(module, name, Mock(side_effect=llm.LLMError(message)))

    response = client.post(ASK_URL, json={"question": QUESTION})

    assert response.status_code == 503
    assert response.get_json() == {"error": message}


@pytest.mark.integration
@pytest.mark.parametrize(
    ("min_score", "insufficient"), [("1", True), ("bad", False), ("nan", False)]
)
def test_api_applies_configured_threshold(pg_url, monkeypatch, generate_reply, min_score, insufficient):
    monkeypatch.setattr("app.load_dotenv", lambda: None)
    monkeypatch.setenv("RAG_MIN_SCORE", min_score)
    app = create_app({"DATABASE": pg_url, "TESTING": True})
    seed_sample_posts(pg_url)
    make_index(SAMPLE_POSTS, pg_url)

    response = app.test_client().post(ASK_URL, json={"question": QUESTION})

    assert response.status_code == 200
    assert response.get_json()["insufficient"] is insufficient
    if insufficient:
        assert response.get_json() == {"answer": NO_EVIDENCE, "sources": [], "insufficient": True}
        generate_reply.assert_not_called()
    else:
        generate_reply.assert_called_once()


@pytest.mark.integration
def test_app_settings_defaults_and_relative_paths(pg_url, tmp_path, monkeypatch):
    monkeypatch.setattr("app.load_dotenv", lambda: None)
    monkeypatch.setattr(db, "REPO_ROOT", tmp_path)
    monkeypatch.setenv("RAG_INDEX_PATH", "ignored/index")
    monkeypatch.setenv("AGENT_LOG_PATH", "custom/agent.jsonl")
    monkeypatch.setenv("GEMINI_EMBED_MODEL", " ")
    app = create_app({"DATABASE": pg_url, "TESTING": True})

    assert app.config["RAG_INDEX_PATH"] == app.config["DATABASE"] == pg_url
    assert app.config["TOOL_LOG_PATH"] == str(tmp_path / "data" / "logs" / "tool_calls.jsonl")
    assert app.config["AGENT_LOG_PATH"] == str(tmp_path / "custom" / "agent.jsonl")
    assert app.config["GEMINI_EMBED_MODEL"] == "gemini-embedding-001"
    assert app.config["RAG_MIN_SCORE"] == 0.67
    assert app.config["DUP_HIGH"] == 0.85
    assert app.config["DUP_MEDIUM"] == 0.70
    assert not (tmp_path / "data").exists()
