from app import llm


def build_summary_prompt(post: dict) -> str:
    tags = ", ".join(post["tags"])
    comments = "\n".join(
        f"{comment['author']} : {comment['body']}" for comment in post["comments"]
    )
    return (
        "아래 게시글과 댓글을 한국어로 요약해 주세요.\n"
        "다음 형식의 세 줄로만 답해 주세요.\n"
        "질문 요지: 글에서 묻는 내용\n"
        "댓글 흐름: 댓글에서 오간 의견 (댓글이 없으면 댓글 없음)\n"
        "결론: 글과 댓글에서 나온 결론 (없으면 결론 없음)\n\n"
        f"제목: {post['title']}\n"
        f"태그: {tags or '태그 없음'}\n"
        f"본문:\n{post['body']}\n"
        f"댓글:\n{comments or '댓글 없음'}"
    )


def summarize_post(post: dict) -> str:
    return llm.generate(build_summary_prompt(post))
