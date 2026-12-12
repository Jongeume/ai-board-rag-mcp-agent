import json
from contextlib import closing
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from unittest.mock import Mock

import pytest

from app import db, llm, repo
from app.mcp import tools
from app.mcp.registry import call_tool, context_from_app, context_from_env, list_tools
from app.rag import embeddings, store


@pytest.fixture
def ctx(app):
    return context_from_app(app)


@pytest.fixture
def posts(db_path):
    records = [
        ("Next day", "RAG", ["AI"], "2026-12-13T00:00:00"),
        ("Rag notes", "제목에만 키워드", ["AI"], "2026-12-12T09:30:00"),
        ("검색 노트", "About RAG search", ["검색"], "2026-12-10T00:00:00"),
        ("Old notes", "RAG", ["AI"], "2026-12-09T23:59:59"),
        ("중간 날짜", "다른 주제", ["AI"], "2026-12-11T18:00:00"),
    ]
    with closing(db.connect(str(db_path))) as conn:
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
    assert {spec["name"] for spec in specs} == {"get_post", "search_posts"}
    schemas = {
        "get_post": (tools.GetPostInput, {"post_id"}, ["post_id"]),
        "search_posts": (tools.SearchPostsInput, {"keyword", "tag", "since", "until", "limit"}, []),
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


@pytest.mark.parametrize("empty", ["", " \t"])
def test_context_helpers_agree_on_defaults(app, tmp_path, monkeypatch, empty):
    monkeypatch.setattr(db, "REPO_ROOT", tmp_path)
    settings = {
        "DATABASE_PATH": empty, "RAG_INDEX_PATH": empty, "TOOL_LOG_PATH": empty,
        "RAG_MIN_SCORE": empty, "DUP_HIGH": empty, "DUP_MEDIUM": empty,
    }
    for key, value in settings.items():
        monkeypatch.setenv(key, value)
    app.config.update(settings, DATABASE=empty)

    for ctx in (context_from_app(app), context_from_env()):
        assert Path(ctx.db_path) == tmp_path / "instance" / "board.db"
        assert Path(ctx.index_path) == tmp_path / "data" / "chroma"
        assert Path(ctx.tool_log_path) == tmp_path / "data" / "logs" / "tool_calls.jsonl"
        assert (ctx.min_score, ctx.dup_high, ctx.dup_medium) == (0.55, 0.85, 0.70)
    assert not (tmp_path / "instance").exists()
    assert not (tmp_path / "data").exists()


def test_context_helpers_resolve_overrides_and_use_late_ai_bindings(app, tmp_path, monkeypatch):
    monkeypatch.setattr(db, "REPO_ROOT", tmp_path)
    settings = {
        "RAG_INDEX_PATH": "custom/chroma", "TOOL_LOG_PATH": "custom/logs/calls.jsonl",
        "RAG_MIN_SCORE": "0.6", "DUP_HIGH": "0.9", "DUP_MEDIUM": "0.8",
    }
    for key, value in settings.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("DATABASE_PATH", "custom/board.db")
    app.config.update(settings, DATABASE="custom/board.db")
    contexts = (context_from_app(app), context_from_env())

    fake_embed = Mock(return_value=[[1.0]])
    fake_generate = Mock(return_value="가짜 답변")
    monkeypatch.setattr(embeddings, "embed_texts", fake_embed)
    monkeypatch.setattr(llm, "generate", fake_generate)
    for ctx in contexts:
        assert Path(ctx.db_path) == tmp_path / "custom" / "board.db"
        assert Path(ctx.index_path) == tmp_path / "custom" / "chroma"
        assert Path(ctx.tool_log_path) == tmp_path / "custom" / "logs" / "calls.jsonl"
        assert (ctx.min_score, ctx.dup_high, ctx.dup_medium) == (0.6, 0.9, 0.8)
        assert ctx.embed(["질문"], "query") == [[1.0]]
        assert ctx.generate("질문") == "가짜 답변"
    assert fake_embed.call_count == fake_generate.call_count == 2
    fake_embed.assert_called_with(["질문"], "query")
    fake_generate.assert_called_with("질문")
