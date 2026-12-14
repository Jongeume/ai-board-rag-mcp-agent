import json
import os
from pathlib import Path
from time import perf_counter

import pytest

from app.agent import graph
from app.mcp import registry
from scripts import agent_smoke

SECRET = "sk-test-secret"


@pytest.fixture(autouse=True)
def ignore_local_dotenv(monkeypatch):
    monkeypatch.setattr(agent_smoke, "load_dotenv", lambda: None)


def test_agent_smoke_writes_three_cases_without_exposing_key(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("GEMINI_API_KEY", SECRET)
    calls = []
    cases = ["check_draft", "rag_qa", "thread_summary"]

    def fake_run_request(request, draft, mode, post_id, ctx):
        assert Path(os.environ["AGENT_LOG_PATH"]) == tmp_path / "agent_runs.jsonl"
        assert Path(os.environ["TOOL_LOG_PATH"]) == Path(ctx.tool_log_path) == tmp_path / "tool_calls.jsonl"
        intent = cases[len(calls)]
        calls.append((request, draft, mode, post_id))
        run_id = f"run-{len(calls)}"
        failures = [f"Gemini 오류: {SECRET}", "관련 글: 확인하지 못함", "중간 오류: 확인하지 못함으로 표시"]
        graph._log({"run_id": run_id}, "compose", kind="final", failures=failures)
        registry._write_log(
            "search_posts", {"keyword": SECRET}, ctx, "agent", {"ok": True}, perf_counter()
        )
        return {
            "run_id": run_id,
            "intent": intent,
            "tools_used": ["search_posts"],
            "steps": [{"tool": "search_posts", "ok": False, "summary": SECRET, "args": {"keyword": SECRET}}],
            "failures": failures,
        }

    monkeypatch.setattr(agent_smoke, "run_request", fake_run_request)

    assert agent_smoke.main(["--out", str(tmp_path)]) == 0

    draft_body = (
        "프로세스와 스레드 차이를 공부했는데 문맥 교환 비용이 아직 헷갈립니다.\n"
        "이 질문을 게시판에 올려도 될까요?"
    )
    assert calls == [
        (draft_body, {"body": draft_body}, "check", None),
        ("프로세스와 스레드 차이를 설명한 글을 찾아줘", None, None, None),
        ("#1 글 댓글 흐름을 정리해줘", None, None, 1),
    ]
    lines = (tmp_path / "summary.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 3
    rows = [json.loads(line) for line in lines]
    assert [row["case"] for row in rows] == cases
    assert rows[0] == {
        "case": "check_draft",
        "run_id": "run-1",
        "intent": "check_draft",
        "tools_used": ["search_posts"],
        "steps": [{"tool": "search_posts", "ok": False, "summary": "[REDACTED]"}],
        "failures": ["Gemini 오류: [REDACTED]", "관련 글: 확인하지 못함", "중간 오류: 확인하지 못함으로 표시"],
        "empty_slots": ["관련 글"],
        "error": None,
    }
    stdout = capsys.readouterr().out
    assert SECRET not in stdout
    assert len(stdout.splitlines()) == 3
    assert {path.name for path in tmp_path.iterdir()} == {"summary.jsonl", "agent_runs.jsonl", "tool_calls.jsonl"}
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert SECRET not in path.read_text(encoding="utf-8")


def test_agent_smoke_records_error_and_continues(tmp_path, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", SECRET)

    def fake_run_request(request, draft, mode, post_id, ctx):
        if mode == "check":
            raise ValueError(f"Gemini 오류: {SECRET}")
        return {"run_id": "ok", "intent": "rag_qa", "tools_used": [], "steps": [], "failures": []}

    monkeypatch.setattr(agent_smoke, "run_request", fake_run_request)

    assert agent_smoke.main(["--out", str(tmp_path)]) == 1

    rows = [json.loads(line) for line in (tmp_path / "summary.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [row["case"] for row in rows] == ["check_draft", "rag_qa", "thread_summary"]
    assert rows[0]["error"] == {"type": "ValueError", "message": "Gemini 오류: [REDACTED]"}
    assert rows[1]["error"] is None
    assert rows[2]["error"] is None


def test_agent_smoke_without_key(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    def unexpected_request(*args, **kwargs):
        pytest.fail("키가 없으면 요청을 실행하면 안 됩니다")

    monkeypatch.setattr(agent_smoke, "run_request", unexpected_request)

    assert agent_smoke.main(["--out", str(tmp_path)]) == 2
    assert capsys.readouterr().out == "GEMINI_API_KEY 가 없습니다\n"
    assert list(tmp_path.iterdir()) == []
