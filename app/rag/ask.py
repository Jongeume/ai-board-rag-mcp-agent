from pathlib import Path

from app.rag import store


MIN_SCORE = 0.55
INSUFFICIENT_PREFIX = "근거가 부족합니다"
INSUFFICIENT_ANSWER = f"{INSUFFICIENT_PREFIX}. 관련 게시글을 찾지 못했습니다."
MAX_CONTEXT_CHARS = 4000


def answer_question(
    question: str,
    index_path: str | Path,
    embed,
    generate,
    k: int = 5,
    min_score: float = MIN_SCORE,
) -> dict:
    vector, = embed([question], "query")
    hits = store.search(index_path, vector, k=k)
    context = []
    context_length = 0
    sources = []
    for hit in hits:
        score = hit["score"]
        if score < min_score:
            continue
        post_id, title = hit["post_id"], hit["title"]
        block = f"[글 #{post_id}] {title}\n{hit['text']}"
        block_length = len(block) + (2 if context else 0)
        if context_length + block_length > MAX_CONTEXT_CHARS:
            break
        context.append(block)
        context_length += block_length
        sources.append({"post_id": post_id, "title": title, "score": round(score, 3)})

    if not context:
        return {"answer": INSUFFICIENT_ANSWER, "sources": [], "insufficient": True}

    evidence = "\n\n".join(context)
    prompt = (
        "아래 근거에 나온 내용만 사용해 한국어로 답해 주세요.\n"
        "근거를 사용한 문장 끝에 (글 #ID)를 달아 주세요.\n"
        f"근거로 답할 수 없으면 정확히 '{INSUFFICIENT_PREFIX}'로 시작해 주세요.\n\n"
        f"근거:\n{evidence}\n\n"
        f"질문: {question}"
    )
    answer = generate(prompt)
    return {
        "answer": answer,
        "sources": sources,
        "insufficient": answer.startswith(INSUFFICIENT_PREFIX),
    }
