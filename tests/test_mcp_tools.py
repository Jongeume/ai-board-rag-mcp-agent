import json
from contextlib import closing
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock

import pytest

from app import db, llm, repo, summary
from app.mcp import tools
from app.mcp.registry import call_tool, context_from_app, context_from_env, list_tools
from app.rag import embeddings, store
from app.rag.worker import Worker
from tests import fakes
from tests.fakes import SAMPLE_POSTS, fake_embed, make_index, seed_sample_posts


@pytest.fixture
def ctx(app):
    return context_from_app(app)


@pytest.fixture
def indexed_ctx(ctx):
    seed_sample_posts(ctx.db_path)
    make_index(SAMPLE_POSTS, ctx.index_path)
    return replace(ctx, embed=fake_embed, generate=Mock(side_effect=AssertionError("생성 호출 금지")))


@pytest.fixture
def posts(pg_url):
    records = [
        ("Next day", "RAG", ["AI"], "2026-12-13T00:00:00"),
        ("Rag notes", "제목에만 키워드", ["AI"], "2026-12-12T09:30:00"),
        ("검색 노트", "About RAG search", ["검색"], "2026-12-10T00:00:00"),
        ("Old notes", "RAG", ["AI"], "2026-12-09T23:59:59"),
        ("중간 날짜", "다른 주제", ["AI"], "2026-12-11T18:00:00"),
    ]
    with closing(db.connect(pg_url)) as conn:
        results = []
        for title, body, tags, created_at in records:
            post_id = repo.create_post(conn, title, body, "작성자", tags, created_at)
            results.append({
                "id": post_id, "title": title, "author": "작성자", "tags": tags,
                "created_at": created_at,
            })
        comment_date = "2026-12-12T10:00:00"
        comment_id = repo.add_comment(conn, results[1]["id"], "독자", "댓글 본문", comment_date)
    detail = dict(results[1], body=records[1][1], comments=[
        {"id": comment_id, "author": "독자", "body": "댓글 본문", "created_at": comment_date},
    ])
    return results, detail


def read_log(ctx):
    return [json.loads(line) for line in Path(ctx.tool_log_path).read_text(encoding="utf-8").splitlines()]


def test_unknown_tool(ctx):
    assert call_tool("missing", {}, ctx) == {
        "ok": False, "error": {"code": "unknown_tool", "message": "알 수 없는 도구입니다: missing"},
    }


@pytest.mark.parametrize(
    ("name", "args", "message"),
    [
        ("get_post", {}, "post_id: Field required"),
        ("get_post", {"post_id": "1"}, "post_id: Input should be a valid integer"),
        ("get_post", {"post_id": True}, "post_id: Input should be a valid integer"),
        ("get_post", {"post_id": 0}, "post_id: Input should be greater than or equal to 1"),
        ("get_post", {"post_id": 1, "extra": 2}, "extra: Extra inputs are not permitted"),
        ("get_post", {"post_id": "1", "extra": 2},
         "post_id: Input should be a valid integer; extra: Extra inputs are not permitted"),
        ("get_post", ["post_id", 1], "args: 객체여야 합니다"),
        ("search_posts", {}, "args: keyword, tag, since, until 중 하나 이상 필요합니다"),
        ("search_posts", {"limit": 1}, "args: keyword, tag, since, until 중 하나 이상 필요합니다"),
        ("search_posts", {"keyword": "RAG", "limit": 0}, "limit: Input should be greater than or equal to 1"),
        ("search_posts", {"keyword": "RAG", "limit": 21}, "limit: Input should be less than or equal to 20"),
        ("search_posts", {"keyword": "가" * 101}, "keyword: String should have at most 100 characters"),
        ("search_posts", {"since": "20261210"}, "since: YYYY-MM-DD 형식의 날짜여야 합니다"),
        ("search_posts", {"until": "2026-12-12T09:30:00"}, "until: YYYY-MM-DD 형식의 날짜여야 합니다"),
        ("search_posts", {"until": "2026-02-30"}, "until: YYYY-MM-DD 형식의 날짜여야 합니다"),
        ("get_post", {"post_id": 2**63}, "post_id: Input should be less than or equal to 9223372036854775807"),
        ("search_posts", {"tag": "가" * 51}, "tag: String should have at most 50 characters"),
        ("detect_duplicate", {"title": "가" * 201, "body": "초안"}, "title: String should have at most 200 characters"),
        ("suggest_tags", {}, "body: Field required"),
        ("suggest_tags", {"body": "가" * 5001}, "body: String should have at most 5000 characters"),
        ("suggest_tags", {"body": "초안", "limit": 11}, "limit: Input should be less than or equal to 10"),
        ("detect_duplicate", {"body": "초안", "k": 0}, "k: Input should be greater than or equal to 1"),
    ],
)
def test_invalid_args_are_reported_and_logged(ctx, name, args, message):
    assert call_tool(name, args, ctx) == {
        "ok": False, "error": {"code": "invalid_input", "message": message},
    }
    entry, = read_log(ctx)
    assert (entry["caller"], entry["tool"], entry["ok"], entry["error_code"]) == (
        "test", name, False, "invalid_input",
    )


@pytest.mark.parametrize(
    ("args", "expected_indices"),
    [
        ({"keyword": "rAg"}, [0, 1, 2, 3]),
        ({"tag": "AI"}, [0, 1, 4, 3]),
        ({"since": "2026-12-10", "until": "2026-12-12"}, [1, 4, 2]),
        ({"until": "2026-12-12"}, [1, 4, 2, 3]),
        ({"since": "2026-12-12"}, [0, 1]),
        ({"keyword": "rag", "tag": "AI", "since": "2026-12-10", "limit": 1}, [0]),
        ({"tag": "a"}, []),
    ],
)
def test_search_filters_and_returns_latest_summaries(ctx, posts, args, expected_indices):
    summaries, _ = posts
    assert call_tool("search_posts", args, ctx) == {
        "ok": True, "result": [summaries[index] for index in expected_indices],
    }


def test_get_post_returns_body_and_comments_or_not_found(ctx, posts):
    _, detail = posts
    assert call_tool("get_post", {"post_id": detail["id"]}, ctx) == {"ok": True, "result": detail}
    assert call_tool("get_post", {"post_id": 999}, ctx) == {
        "ok": False, "error": {"code": "not_found", "message": "게시글을 찾을 수 없습니다"},
    }


def test_summarize_thread_uses_summary_prompt_and_context_generate(ctx, posts, monkeypatch):
    _, post = posts
    generate = Mock(return_value="가짜 요약")
    direct_generate = Mock(side_effect=AssertionError("직접 생성 호출 금지"))
    monkeypatch.setattr(llm, "generate", direct_generate)
    assert call_tool("summarize_thread", {"post_id": post["id"]}, replace(ctx, generate=generate)) == {
        "ok": True, "result": {"post_id": post["id"], "title": post["title"], "summary": "가짜 요약"},
    }
    generate.assert_called_once_with(summary.build_summary_prompt(post))
    direct_generate.assert_not_called()


def test_summarize_thread_missing_post_skips_generation(ctx):
    generate = Mock()
    assert call_tool("summarize_thread", {"post_id": 999}, replace(ctx, generate=generate)) == {
        "ok": False, "error": {"code": "not_found", "message": "게시글을 찾을 수 없습니다"},
    }
    generate.assert_not_called()


def test_summarize_thread_preserves_generation_error(ctx, posts):
    _, post = posts
    generate = Mock(side_effect=llm.LLMError("요약 서비스 오류"))
    assert call_tool("summarize_thread", {"post_id": post["id"]}, replace(ctx, generate=generate)) == {
        "ok": False, "error": {"code": "upstream_error", "message": "요약 서비스 오류"},
    }


@pytest.mark.integration
@pytest.mark.parametrize("title_args", [{}, {"title": ""}])
def test_suggest_tags_ranks_similar_posts_with_optional_title(indexed_ctx, title_args):
    args = {"body": SAMPLE_POSTS[1]["body"], "limit": 2, **title_args}
    response = call_tool("suggest_tags", args, indexed_ctx)
    assert response["ok"] is True
    tags = response["result"]["tags"]
    assert len(tags) <= args["limit"]
    assert set(tags) == {"RAG", "청크"}
    indexed_ctx.generate.assert_not_called()


@pytest.mark.integration
@pytest.mark.parametrize("args", [
    {"title": "RAG 학습 노트", "body": "새로운 주제 소개"},
    {"body": "운영체제 학습 노트"},
])
def test_suggest_tags_boosts_existing_names_in_draft(indexed_ctx, args):
    expected = "RAG" if "title" in args else "운영체제"
    assert call_tool("suggest_tags", dict(args, limit=1), indexed_ctx) == {
        "ok": True, "result": {"tags": [expected]},
    }


def test_suggest_tags_sums_scores_and_filters_tags_missing_from_db(ctx, monkeypatch):
    seed_sample_posts(ctx.db_path)
    hits = [
        {"score": 0.8, "tags": ["TCP", "삭제된 태그"]},
        {"score": 0.6, "tags": ["청크"]},
        {"score": 0.4, "tags": ["청크"]},
    ]
    query = [1.0]
    embed = Mock(return_value=[query])
    search = Mock(return_value=hits)
    monkeypatch.setattr(store, "search", search)
    args = {"body": "새로운 주제 소개", "limit": 3}
    assert call_tool("suggest_tags", args, replace(ctx, embed=embed)) == {
        "ok": True, "result": {"tags": ["청크", "TCP"]},
    }
    embed.assert_called_once_with([args["body"]], "query")
    assert search.call_args.args[0] == ctx.index_path


@pytest.mark.parametrize("name", ["suggest_tags", "detect_duplicate"])
def test_draft_tools_report_missing_index(ctx, name):
    seed_sample_posts(ctx.db_path)
    assert call_tool(name, {"body": "초안"}, replace(ctx, embed=fake_embed)) == {
        "ok": False,
        "error": {
            "code": "upstream_error",
            "message": "검색 색인이 없습니다. scripts/build_index.py 를 먼저 실행하세요",
        },
    }
    assert not Path(ctx.index_path).exists()


@pytest.mark.integration
def test_detect_duplicate_ranks_identical_body_first(indexed_ctx):
    post = SAMPLE_POSTS[0]
    response = call_tool("detect_duplicate", {"body": post["body"], "k": 1}, indexed_ctx)
    assert response["ok"] is True
    result = response["result"]
    assert result["level"] == "high"
    assert 0.85 <= result["top_score"] <= 1.000001
    assert result["candidates"] == [
        {"post_id": post["id"], "title": post["title"], "score": result["top_score"]},
    ]


@pytest.mark.integration
def test_detect_duplicate_rates_unrelated_body_low(indexed_ctx):
    response = call_tool("detect_duplicate", {"body": "오늘 점심은 김밥."}, indexed_ctx)
    assert response["ok"] is True
    assert response["result"]["level"] == "low"
    assert response["result"]["top_score"] < indexed_ctx.dup_medium


@pytest.mark.integration
@pytest.mark.parametrize("posts", [SAMPLE_POSTS, []], ids=["with-candidates", "empty-index"])
def test_detect_duplicate_reports_pending_index_count(ctx, posts):
    if posts:
        seed_sample_posts(ctx.db_path)
    make_index(posts, ctx.index_path)
    response = call_tool(
        "detect_duplicate", {"body": SAMPLE_POSTS[0]["body"]}, replace(ctx, embed=fake_embed),
    )
    assert response["ok"] is True
    assert bool(response["result"]["candidates"]) == bool(posts)
    assert response["result"]["pending_index_count"] == 0


@pytest.mark.integration
def test_detect_duplicate_reports_real_pending_count(indexed_ctx):
    with closing(db.connect(indexed_ctx.db_path)) as conn:
        repo.create_post(conn, "색인 전 글 하나", "본문", "작성자", [])
        repo.create_post(conn, "색인 전 글 둘", "본문", "작성자", [])

    response = call_tool("detect_duplicate", {"body": SAMPLE_POSTS[0]["body"]}, indexed_ctx)
    assert response["ok"] is True
    assert response["result"]["pending_index_count"] == 2


@pytest.mark.integration
def test_detect_duplicate_reports_failed_index_count(ctx):
    seed_sample_posts(ctx.db_path)
    fakes.drain(ctx.db_path)
    with closing(db.connect(ctx.db_path)) as conn:
        repo.create_post(conn, "색인에 실패할 글", "본문", "작성자", [])
    assert Worker(ctx.db_path, embed=embeddings.embed_texts).run_once() == "failed"

    response = call_tool(
        "detect_duplicate", {"body": SAMPLE_POSTS[0]["body"]}, replace(ctx, embed=fake_embed),
    )
    assert response["ok"] is True
    assert response["result"]["pending_index_count"] == 0
    assert response["result"]["failed_index_count"] == 1


@pytest.mark.parametrize(("dup_high", "dup_medium", "level"), [
    (0.8, 0.6, "high"),
    (0.80001, 0.8, "medium"),
    (0.9, 0.80001, "low"),
])
def test_detect_duplicate_uses_context_thresholds_and_searches_full_draft(
    ctx, monkeypatch, dup_high, dup_medium, level,
):
    candidate = {"post_id": 1, "title": "기존 글", "score": 0.8}
    search = Mock(return_value=[dict(candidate, tags=[], text="본문", chunk_id="1-0")])
    monkeypatch.setattr(store, "search", search)
    embed = Mock(return_value=[[1.0]])
    ctx = replace(ctx, embed=embed, dup_high=dup_high, dup_medium=dup_medium)
    assert call_tool("detect_duplicate", {"title": "초안 제목", "body": "초안 본문"}, ctx) == {
        "ok": True,
        "result": {
            "level": level, "top_score": 0.8, "candidates": [candidate],
            "pending_index_count": 0, "failed_index_count": 0,
        },
    }
    embed.assert_called_once_with(["초안 제목\n\n초안 본문"], "query")
    search.assert_called_once_with(ctx.index_path, [1.0], k=5)


@pytest.mark.integration
def test_detect_duplicate_rates_empty_index_low(ctx):
    make_index([], ctx.index_path)
    assert call_tool("detect_duplicate", {"body": "초안"}, replace(ctx, embed=fake_embed)) == {
        "ok": True,
        "result": {
            "level": "low", "top_score": 0.0, "candidates": [],
            "pending_index_count": 0, "failed_index_count": 0,
        },
    }


def test_unexpected_handler_error_is_generic(ctx, monkeypatch):
    monkeypatch.setattr(repo, "get_post", Mock(side_effect=RuntimeError("DB 내부 정보")))
    assert call_tool("get_post", {"post_id": 1}, ctx) == {
        "ok": False, "error": {"code": "internal_error", "message": "서버 오류가 발생했습니다"},
    }
    entry, = read_log(ctx)
    assert entry["error_code"] == "internal_error"


@pytest.mark.parametrize("error", [llm.LLMError, store.IndexMissingError, store.IndexMismatchError])
def test_upstream_error_preserves_message(ctx, monkeypatch, error):
    monkeypatch.setattr(tools.repo, "get_post", Mock(side_effect=error("외부 서비스 오류")))
    assert call_tool("get_post", {"post_id": 1}, ctx) == {
        "ok": False, "error": {"code": "upstream_error", "message": "외부 서비스 오류"},
    }


def test_log_lines_have_metadata_and_truncated_args(ctx):
    call_tool("search_posts", {"tag": "AI"}, ctx, caller="mcp")
    call_tool("missing", {}, ctx, caller="mcp")
    long_args = {"keyword": "한" * 300}
    call_tool("search_posts", long_args, ctx, caller="agent")

    entries = read_log(ctx)
    assert len(entries) == 3
    expected = [
        ("mcp", "search_posts", True, None),
        ("mcp", "missing", False, "unknown_tool"),
        ("agent", "search_posts", False, "invalid_input"),
    ]
    for entry, values in zip(entries, expected, strict=True):
        assert set(entry) == {"ts", "caller", "tool", "args", "ok", "error_code", "duration_ms"}
        assert datetime.fromisoformat(entry["ts"]).isoformat(timespec="seconds") == entry["ts"]
        assert (entry["caller"], entry["tool"], entry["ok"], entry["error_code"]) == values
        assert isinstance(entry["duration_ms"], (int, float)) and entry["duration_ms"] >= 0
        assert isinstance(entry["args"], str)
        assert len(entry["args"]) <= 200
    assert json.loads(entries[0]["args"]) == {"tag": "AI"}
    assert entries[2]["args"] == json.dumps(long_args, ensure_ascii=False)[:200]


def test_unwritable_log_does_not_raise(ctx, tmp_path):
    call_context = replace(ctx, tool_log_path=str(tmp_path))
    assert call_tool("search_posts", {"tag": "AI"}, call_context) == {"ok": True, "result": []}


def test_list_tools_exposes_model_schemas():
    specs = list_tools()
    assert {spec["name"] for spec in specs} == {
        "get_post", "search_posts", "summarize_thread", "suggest_tags", "detect_duplicate",
    }
    schemas = {
        "get_post": (tools.GetPostInput, {"post_id"}, ["post_id"]),
        "search_posts": (tools.SearchPostsInput, {"keyword", "tag", "since", "until", "limit"}, []),
        "summarize_thread": (tools.GetPostInput, {"post_id"}, ["post_id"]),
        "suggest_tags": (tools.SuggestTagsInput, {"title", "body", "limit"}, ["body"]),
        "detect_duplicate": (tools.DetectDuplicateInput, {"title", "body", "k"}, ["body"]),
    }
    for spec in specs:
        assert spec["description"]
        schema = spec["input_schema"]
        model, properties, required = schemas[spec["name"]]
        assert schema == model.model_json_schema()
        assert schema["type"] == "object"
        assert schema["additionalProperties"] is False
        assert set(schema["properties"]) == properties
        assert schema.get("required", []) == required
    assert tools.SearchPostsInput.model_json_schema()["properties"]["limit"]["default"] == 10
    assert tools.SuggestTagsInput.model_json_schema()["properties"]["limit"]["default"] == 5
    assert tools.DetectDuplicateInput.model_json_schema()["properties"]["k"]["default"] == 5


@pytest.mark.parametrize("empty", ["", " \t"])
def test_context_helpers_agree_on_defaults(app, tmp_path, monkeypatch, empty):
    monkeypatch.setattr(db, "REPO_ROOT", tmp_path)
    settings = {
        "DATABASE_URL": empty, "RAG_INDEX_PATH": empty, "TOOL_LOG_PATH": empty,
        "RAG_MIN_SCORE": empty, "DUP_HIGH": empty, "DUP_MEDIUM": empty,
    }
    for key, value in settings.items():
        monkeypatch.setenv(key, value)
    app.config.update(settings, DATABASE=empty)

    for ctx in (context_from_app(app), context_from_env()):
        assert ctx.db_path == db.DEFAULT_DATABASE_URL
        assert ctx.index_path == ctx.db_path
        assert Path(ctx.tool_log_path) == tmp_path / "data" / "logs" / "tool_calls.jsonl"
        assert (ctx.min_score, ctx.dup_high, ctx.dup_medium) == (0.67, 0.85, 0.70)
    assert not (tmp_path / "data").exists()


def test_context_helpers_resolve_overrides_and_use_late_ai_bindings(app, tmp_path, monkeypatch):
    monkeypatch.setattr(db, "REPO_ROOT", tmp_path)
    index_url = "postgresql://board:board@localhost/index"
    settings = {
        "RAG_INDEX_PATH": index_url, "TOOL_LOG_PATH": "custom/logs/calls.jsonl",
        "RAG_MIN_SCORE": "0.6", "DUP_HIGH": "0.9", "DUP_MEDIUM": "0.8",
    }
    for key, value in settings.items():
        monkeypatch.setenv(key, value)
    url = "postgresql://board:board@localhost/custom"
    monkeypatch.setenv("DATABASE_URL", url)
    app.config.update(settings, DATABASE=url)
    contexts = (context_from_app(app), context_from_env())
    assert contexts[0].index_path == index_url
    assert contexts[1].index_path == url

    fake_embed = Mock(return_value=[[1.0]])
    fake_generate = Mock(return_value="가짜 답변")
    monkeypatch.setattr(embeddings, "embed_texts", fake_embed)
    monkeypatch.setattr(llm, "generate", fake_generate)
    for ctx in contexts:
        assert ctx.db_path == url
        assert Path(ctx.tool_log_path) == tmp_path / "custom" / "logs" / "calls.jsonl"
        assert (ctx.min_score, ctx.dup_high, ctx.dup_medium) == (0.6, 0.9, 0.8)
        assert ctx.embed(["질문"], "query") == [[1.0]]
        assert ctx.generate("질문") == "가짜 답변"
    assert fake_embed.call_count == fake_generate.call_count == 2
    fake_embed.assert_called_with(["질문"], "query")
    fake_generate.assert_called_with("질문")
