from __future__ import annotations

from contextlib import closing
from datetime import date
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from app import db, repo, summary
from app.rag import jobs, store


if TYPE_CHECKING:
    from .registry import ToolContext


DRAFT_BODY_MAX_LENGTH = 5000
DRAFT_TITLE_MAX_LENGTH = 200
TAG_MAX_LENGTH = 50
# SQLite INTEGER 는 부호 있는 64비트다
MAX_POST_ID = 2**63 - 1


class SearchPostsInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    keyword: str | None = Field(default=None, max_length=100)
    tag: str | None = Field(default=None, max_length=TAG_MAX_LENGTH)
    since: str | None = None
    until: str | None = None
    limit: int = Field(default=10, ge=1, le=20)

    @field_validator("since", "until")
    @classmethod
    def check_date(cls, value: str | None) -> str | None:
        if value is None:
            return None
        try:
            if date.fromisoformat(value).isoformat() == value:
                return value
        except ValueError:
            pass
        raise PydanticCustomError("invalid_date", "YYYY-MM-DD 형식의 날짜여야 합니다")

    @model_validator(mode="after")
    def check_filter(self) -> SearchPostsInput:
        if not any((self.keyword, self.tag, self.since, self.until)):
            raise PydanticCustomError("missing_filter", "keyword, tag, since, until 중 하나 이상 필요합니다")
        return self


class GetPostInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    post_id: int = Field(ge=1, le=MAX_POST_ID)


class _DraftInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    title: str | None = Field(default=None, max_length=DRAFT_TITLE_MAX_LENGTH)
    body: str = Field(max_length=DRAFT_BODY_MAX_LENGTH)

    @property
    def text(self) -> str:
        return f"{self.title}\n\n{self.body}" if self.title else self.body


class SuggestTagsInput(_DraftInput):
    limit: int = Field(default=5, ge=1, le=10)


class DetectDuplicateInput(_DraftInput):
    k: int = Field(default=5, ge=1, le=10)


class PostNotFoundError(Exception):
    pass


def search_posts(inputs: SearchPostsInput, ctx: ToolContext) -> list[dict]:
    with closing(db.connect(ctx.database_url)) as conn:
        posts = repo.list_posts_full(conn)

    keyword = (inputs.keyword or "").casefold()
    matches = []
    for post in posts:
        created_date = post["created_at"][:10]
        if keyword and keyword not in post["title"].casefold() and keyword not in post["body"].casefold():
            continue
        if inputs.tag and inputs.tag not in post["tags"]:
            continue
        if inputs.since and created_date < inputs.since:
            continue
        if inputs.until and created_date > inputs.until:
            continue
        matches.append(post)

    matches.sort(key=lambda post: (post["created_at"], post["id"]), reverse=True)
    fields = ("id", "title", "author", "tags", "created_at")
    return [{field: post[field] for field in fields} for post in matches[:inputs.limit]]


def get_post(inputs: GetPostInput, ctx: ToolContext) -> dict:
    with closing(db.connect(ctx.database_url)) as conn:
        post = repo.get_post(conn, inputs.post_id)
    if post is None:
        raise PostNotFoundError("게시글을 찾을 수 없습니다")
    return post


def summarize_thread(inputs: GetPostInput, ctx: ToolContext) -> dict:
    post = get_post(inputs, ctx)
    prompt = summary.build_summary_prompt(post)
    return {"post_id": post["id"], "title": post["title"], "summary": ctx.generate(prompt)}


def _search_draft(text: str, ctx: ToolContext, k: int = 5) -> list[dict]:
    vector = ctx.embed([text], "query")[0]
    return store.search(ctx.database_url, vector, k=k)


def suggest_tags(inputs: SuggestTagsInput, ctx: ToolContext) -> dict:
    hits = _search_draft(inputs.text, ctx)
    with closing(db.connect(ctx.database_url)) as conn:
        posts = repo.list_posts(conn)

    draft = inputs.text.casefold()
    scores = {tag: float(tag.casefold() in draft) for post in posts for tag in post["tags"]}
    for hit in hits:
        for tag in hit["tags"]:
            if tag in scores:
                scores[tag] += max(0.0, hit["score"])

    ranked = sorted((tag for tag in scores if scores[tag] > 0), key=lambda tag: (-scores[tag], tag))
    return {"tags": ranked[:inputs.limit]}


def detect_duplicate(inputs: DetectDuplicateInput, ctx: ToolContext) -> dict:
    with closing(db.connect(ctx.database_url)) as conn:
        pending, failed = jobs.index_counts(conn)
    counts = {"pending_index_count": pending, "failed_index_count": failed}
    hits = _search_draft(inputs.text, ctx, k=inputs.k)
    if not hits:
        return {"level": "low", "top_score": 0.0, "candidates": [], **counts}

    top_score = hits[0]["score"]
    if top_score >= ctx.dup_high:
        level = "high"
    elif top_score >= ctx.dup_medium:
        level = "medium"
    else:
        level = "low"
    fields = ("post_id", "title", "score")
    candidates = [{field: hit[field] for field in fields} for hit in hits]
    return {"level": level, "top_score": top_score, "candidates": candidates, **counts}


TOOL_DEFINITIONS = (
    ("search_posts", "키워드, 태그, 기간으로 게시글을 검색합니다.", SearchPostsInput, search_posts),
    ("get_post", "게시글 ID로 본문과 댓글을 조회합니다.", GetPostInput, get_post),
    ("summarize_thread", "게시글 본문과 댓글을 요약합니다.", GetPostInput, summarize_thread),
    ("suggest_tags", "제목과 본문에 어울리는 기존 태그를 추천합니다.", SuggestTagsInput, suggest_tags),
    ("detect_duplicate", "초안과 유사한 게시글을 찾아 중복 가능성을 판단합니다.", DetectDuplicateInput, detect_duplicate),
)
