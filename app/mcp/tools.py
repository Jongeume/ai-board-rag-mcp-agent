from __future__ import annotations

from contextlib import closing
from datetime import date
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic_core import PydanticCustomError

from app import db, repo


if TYPE_CHECKING:
    from .registry import ToolContext


class SearchPostsInput(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    keyword: str | None = Field(default=None, max_length=100)
    tag: str | None = None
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

    post_id: int = Field(ge=1)


class PostNotFoundError(Exception):
    pass


def search_posts(inputs: SearchPostsInput, ctx: ToolContext) -> list[dict]:
    with closing(db.connect(ctx.db_path)) as conn:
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
    with closing(db.connect(ctx.db_path)) as conn:
        post = repo.get_post(conn, inputs.post_id)
    if post is None:
        raise PostNotFoundError("게시글을 찾을 수 없습니다")
    return post


TOOL_DEFINITIONS = (
    ("search_posts", "키워드, 태그, 기간으로 게시글을 검색합니다.", SearchPostsInput, search_posts),
    ("get_post", "게시글 ID로 본문과 댓글을 조회합니다.", GetPostInput, get_post),
)
