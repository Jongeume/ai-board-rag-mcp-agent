import json
from collections.abc import Collection

from langchain_core.messages import ToolMessage
from pydantic import BaseModel, ConfigDict

from app import llm
from app.agent.state import NO_CHAT_MODEL


class ComposeOut(BaseModel):
    model_config = ConfigDict(strict=True)

    improved_title: str
    message: str


def _tool_results(messages):
    """ToolMessage 들에서 성공한 tool 의 최신 결과와, 조회한 글(id 별)을 모은다."""
    results, posts = {}, {}
    for message in messages:
        if not isinstance(message, ToolMessage):
            continue
        response = json.loads(message.content)
        if not response["ok"]:
            continue
        results[message.name] = response["result"]
        if message.name == "get_post":
            posts[response["result"]["id"]] = response["result"]
    return results, posts


def fallback_title(draft, request) -> str:
    """초안 제목, 없으면 본문(본문도 없으면 요청) 첫 줄 40자."""
    draft = draft or {}
    if (draft.get("title") or "").strip():
        return draft["title"]
    text = draft.get("body") or ""
    text = text if text.strip() else request
    lines = text.strip().splitlines()
    return (lines[0] if lines else "")[:40]


def _duplicate_parts(results, posts, min_score):
    found = results.get("detect_duplicate")
    if found is None:
        return None, [], None, None, None, None
    related = [
        {
            "post_id": hit["post_id"], "title": hit["title"], "score": hit["score"],
            "comment_count": len(posts[hit["post_id"]]["comments"]) if hit["post_id"] in posts else None,
        }
        for hit in found["candidates"] if hit["score"] >= min_score
    ]
    duplicate = {"level": found["level"], "top_score": found["top_score"]}
    pending = found.get("pending_index_count")
    failed = found.get("failed_index_count")
    if found["level"] == "high" and found["candidates"]:
        return duplicate, related, "comment", found["candidates"][0]["post_id"], pending, failed
    return duplicate, related, "new_post", None, pending, failed


def _duplicate_sentence(duplicate, target):
    if duplicate is None:
        return "중복 점검을 하지 못했습니다. 새 글로 올려도 되는지 직접 확인해 주세요."
    if target is not None:
        return f"기존 글 #{target} 과 매우 비슷합니다. 새 글보다 그 글에 댓글을 남기는 것을 권합니다."
    return "비슷한 글이 없거나 충분히 다릅니다. 새 글로 올려도 됩니다."


def _candidate_lines(candidates):
    return "\n".join(f"- #{post['id']} {post['title']}" for post in candidates)


def _footer(tools_used, failures, fallback_tools):
    names = (f"{name}(fallback)" if name in fallback_tools else name for name in tools_used)
    lines = ["사용한 tool: " + (", ".join(names) or "없음")]
    if failures:
        lines.append("실패한 단계: " + "; ".join(" ".join(failure.split()) for failure in failures))
    return "\n".join(lines)


def append_footer(
    answer: str, tools_used: list[str], failures: list[str], fallback_tools: Collection[str] = (),
) -> str:
    """모든 answer 끝에 사용한 tool 줄과 (있으면) 실패한 단계 줄을 붙인다."""
    return f"{answer}\n\n{_footer(tools_used, failures, fallback_tools)}"


def _write_with_llm(state, model, facts, fallback_message, new_failures):
    """ComposeOut 구조화 출력을 1번 부르고, 실패하면 대체 제목 · 규칙 문장을 쓴다."""
    try:
        if model is None:
            raise llm.LLMError(state.get("model_error", NO_CHAT_MODEL))
        prompt = (
            "게시판 도우미의 점검 결과를 보고 개선된 글 제목(improved_title)과 "
            "사용자에게 보여줄 짧은 안내문(message)을 한국어로 쓰세요.\n"
            f"요청: {state['request'][:200]}\n초안: {json.dumps(state.get('draft'), ensure_ascii=False)[:1000]}\n"
            f"점검 결과: {json.dumps(facts, ensure_ascii=False)}"
        )
        out = ComposeOut.model_validate(model.with_structured_output(ComposeOut).invoke(prompt))
        if not out.improved_title.strip() or not out.message.strip():
            raise ValueError("제목 또는 안내문이 비어 있습니다")
        return out.improved_title, out.message
    except Exception as exc:
        reason = " ".join(str(exc).split()) or type(exc).__name__
        new_failures.append(f"답변 작성 LLM 실패: {reason}")
        return fallback_title(state.get("draft"), state["request"]), fallback_message


def compose_answer(state, model, min_score) -> dict:
    """tool 결과에서 유형별 result 를 코드로 만들고 answer 를 쓴다. {result, answer, failures(새로 생긴 것)}."""
    results, posts = _tool_results(state["messages"])
    intent = state["intent"]
    new_failures = []
    tags = results.get("suggest_tags", {}).get("tags", [])

    if intent == "rag_qa":
        asked = results.get("rag_ask")
        if asked is not None:
            result = {key: asked.get(key) for key in ("answer", "sources", "insufficient")}
            body = result["answer"]
        else:
            result = {"candidates": results.get("search_posts", [])}
            body = "근거 기반 답변을 만들지 못했습니다."
            if result["candidates"]:
                body += "\n관련 후보 글:\n" + _candidate_lines(result["candidates"])
    elif intent == "thread_summary":
        if state.get("post_id") is None:
            new_failures.append("게시글 번호가 필요합니다")
            result = {"candidates": results.get("search_posts", [])}
            body = "게시글 번호가 필요합니다. 번호를 알려 주세요."
            if result["candidates"]:
                body += "\n후보 글:\n" + _candidate_lines(result["candidates"])
        else:
            summary = results.get("summarize_thread")
            result = {"post": posts.get(state["post_id"]), "summary": summary["summary"] if summary else None}
            body = result["summary"] or "요약을 만들지 못했습니다."
    else:
        duplicate, related, recommendation, target, pending, failed = _duplicate_parts(results, posts, min_score)
        duplicate_result = {
            "duplicate": duplicate, "related_posts": related,
            "recommendation": recommendation, "target_post_id": target,
            "pending_index_count": pending,
            "failed_index_count": failed,
        }
        sentence = _duplicate_sentence(duplicate, target)
        if intent == "duplicate_check":
            result = duplicate_result
            _, message = _write_with_llm(state, model, result, sentence, new_failures)
        else:
            facts = {**duplicate_result, "suggested_tags": tags} if intent == "check_draft" else {"suggested_tags": tags}
            rule_message = sentence if intent == "check_draft" else ""
            fallback = fallback_title(state.get("draft"), state["request"])
            rule_message = f"{rule_message} 제목 제안: {fallback}. 추천 태그: {', '.join(tags) or '없음'}.".strip()
            title, message = _write_with_llm(state, model, facts, rule_message, new_failures)
            result = {"improved_title": title, "suggested_tags": tags}
            if intent == "check_draft":
                result = {**duplicate_result, **result}
        body = message

    failures = [*state["failures"], *new_failures]
    fallback_tools = {step["tool"] for step in state["steps"] if step["ok"] and step["source"] == "fallback"}
    return {
        "result": result, "answer": append_footer(body, state["tools_used"], failures, fallback_tools),
        "failures": new_failures,
    }
