import argparse
import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from dotenv import load_dotenv

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agent import graph
from app.agent.run import run_request
from app.mcp import registry
from app.mcp.registry import context_from_env

DRAFT_BODY = (
    "프로세스와 스레드 차이를 공부했는데 문맥 교환 비용이 아직 헷갈립니다.\n"
    "이 질문을 게시판에 올려도 될까요?"
)
CASES = (
    ("check_draft", DRAFT_BODY, {"body": DRAFT_BODY}, "check", None),
    ("rag_qa", "프로세스와 스레드 차이를 설명한 글을 찾아줘", None, None, None),
    ("thread_summary", "#1 글 댓글 흐름을 정리해줘", None, None, 1),
)
EMPTY_SLOT_SUFFIX = ": 확인하지 못함"


def _redact(value, api_key):
    if isinstance(value, str):
        return value.replace(api_key, "[REDACTED]")
    if isinstance(value, dict):
        return {_redact(key, api_key): _redact(item, api_key) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_redact(item, api_key) for item in value]
    return value


@contextmanager
def _smoke_logs(out, api_key):
    agent_log = graph._log
    tool_log = registry._write_log

    def write_agent_log(state, node, kind="node", **fields):
        agent_log(state, node, kind, **_redact(fields, api_key))

    def write_tool_log(name, args, ctx, caller, response, start):
        tool_log(
            _redact(name, api_key), _redact(args, api_key), ctx, caller, _redact(response, api_key), start
        )

    # Mask values before the existing log writers serialize them.
    with (
        patch.dict(os.environ, {
            "AGENT_LOG_PATH": str(out / "agent_runs.jsonl"),
            "TOOL_LOG_PATH": str(out / "tool_calls.jsonl"),
        }),
        patch.object(graph, "_log", write_agent_log),
        patch.object(registry, "_write_log", write_tool_log),
    ):
        yield


def _final_iterations(path: Path, run_id: str | None) -> int | None:
    if run_id is None:
        return None

    iterations = None
    try:
        with path.open(encoding="utf-8") as log:
            for line in log:
                entry = json.loads(line)
                if entry.get("kind") == "final" and entry.get("run_id") == run_id:
                    iterations = entry.get("iterations")
    except FileNotFoundError:
        pass
    return iterations


def _run_case(case, request, draft, mode, post_id, ctx):
    error = None
    try:
        result = run_request(request, draft, mode, post_id, ctx)
    except Exception as exc:  # noqa: BLE001 - report per-case errors and continue the smoke run.
        result = {}
        error = {"type": type(exc).__name__, "message": str(exc)}

    failures = result.get("failures", [])
    return {
        "case": case,
        "run_id": result.get("run_id"),
        "intent": result.get("intent"),
        "tools_used": result.get("tools_used", []),
        "steps": [
            {field: step[field] for field in ("tool", "ok", "summary", "source")}
            for step in result.get("steps", [])
        ],
        "failures": failures,
        "empty_slots": [
            failure.removesuffix(EMPTY_SLOT_SUFFIX)
            for failure in failures
            if failure.endswith(EMPTY_SLOT_SUFFIX)
        ],
        "error": error,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run three Gemini Agent smoke cases.")
    parser.add_argument("--out", type=Path, required=True)
    out = parser.parse_args(argv).out.resolve()

    load_dotenv()
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        print("GEMINI_API_KEY 가 없습니다")
        return 2

    out.mkdir(parents=True, exist_ok=True)
    exit_code = 0
    with _smoke_logs(out, api_key), (out / "summary.jsonl").open("w", encoding="utf-8") as summary:
        ctx = context_from_env()
        for case in CASES:
            row = _run_case(*case, ctx)
            row["iterations"] = _final_iterations(out / "agent_runs.jsonl", row["run_id"])
            row = _redact(row, api_key)
            summary.write(json.dumps(row, ensure_ascii=False) + "\n")
            print(
                f"{row['case']} intent={row['intent']} "
                f"tools_used={row['tools_used']} empty_slots={len(row['empty_slots'])} "
                f"iterations={row['iterations']}"
            )
            if row["error"] is not None:
                exit_code = 1
    return exit_code


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
