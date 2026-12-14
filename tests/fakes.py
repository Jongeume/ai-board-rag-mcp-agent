import hashlib
import math
from contextlib import closing
from datetime import datetime, timedelta, timezone
from typing import Iterator

from langchain_core.language_models.fake_chat_models import GenericFakeChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.runnables import RunnableLambda
from pydantic import BaseModel, Field

from app import db, repo
from app.rag import store


class FakeToolModel(GenericFakeChatModel):
    messages: Iterator[AIMessage | str | dict | BaseModel | Exception]
    calls: list[dict] = Field(default_factory=list)

    def _next_response(self):
        response = next(self.messages, AIMessage(content="끝"))
        if isinstance(response, Exception):
            raise response
        return response

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        self.calls.append({"input": messages})
        response = self._next_response()
        if isinstance(response, str):
            response = AIMessage(content=response)
        return ChatResult(generations=[ChatGeneration(message=response)])

    def bind_tools(self, tools, **kwargs):
        return self

    def with_structured_output(self, schema, **kwargs):
        def invoke(value):
            self.calls.append({"input": value, "schema": schema})
            return self._next_response()

        return RunnableLambda(invoke)


FAKE_VOCAB = (
    "프로세스", "스레드", "문맥", "교환", "비용",
    "RAG", "청크", "임베딩", "벡터", "검색",
    "TCP", "DNS", "패킷", "재전송",
    "BFS", "DFS", "그래프", "큐",
    "회고", "협업",
)

SAMPLE_POSTS = [
    {
        "id": 1,
        "title": "프로세스와 스레드 문맥 교환 비용",
        "body": "프로세스 간 문맥 교환에서는 주소 공간이 바뀐다. 스레드 간 문맥 교환 비용과 비교했다.",
        "author": "학생1",
        "created_at": "2026-12-12T09:00:00",
        "tags": ["운영체제"],
        "comments": [
            {
                "id": 1,
                "author": "학생2",
                "body": "같은 프로세스의 스레드는 주소 공간을 공유합니다.",
                "created_at": "2026-12-12T09:10:00",
            },
        ],
    },
    {
        "id": 2,
        "title": "RAG 문서 청크 나누기",
        "body": "문단별 청크를 만든 뒤 임베딩 벡터를 저장하고 검색한다.",
        "author": "학생2",
        "created_at": "2026-12-12T10:00:00",
        "tags": ["RAG", "청크"],
        "comments": [],
    },
    {
        "id": 3,
        "title": "TCP 패킷 재전송",
        "body": "TCP에서 패킷이 손실되면 재전송하는 흐름을 정리했다.",
        "author": "학생3",
        "created_at": "2026-12-12T11:00:00",
        "tags": ["TCP"],
        "comments": [],
    },
    {
        "id": 4,
        "title": "BFS로 그래프 순회하기",
        "body": "BFS는 방문하지 않은 이웃을 큐에 넣어 가까운 정점부터 방문한다.",
        "author": "학생4",
        "created_at": "2026-12-12T12:00:00",
        "tags": ["BFS", "그래프"],
        "comments": [],
    },
    {
        "id": 5,
        "title": "팀 프로젝트 협업 회고",
        "body": "회고에서 이번 주 협업 방식과 다음에 바꿀 점을 이야기했다.",
        "author": "학생5",
        "created_at": "2026-12-12T13:00:00",
        "tags": ["회고"],
        "comments": [],
    },
]


def fake_embed(texts: list[str], task: str) -> list[list[float]]:
    vectors = []
    for text in texts:
        folded = text.casefold()
        remainder = folded
        vector = []
        for keyword in FAKE_VOCAB:
            keyword = keyword.casefold()
            vector.append(folded.count(keyword))
            remainder = remainder.replace(keyword, "")
        vector.append(0.1 if remainder.strip() else 0.0)
        if not any(vector):
            vector[-1] = 1.0
        norm = math.hypot(*vector)
        padding = [0.0] * (store.EMBED_DIM - len(vector))
        vectors.append([value / norm for value in vector] + padding)
    return vectors


def hash_embed(texts: list[str], task: str) -> list[list[float]]:
    vectors = []
    for text in texts:
        vector = [0.0] * store.EMBED_DIM
        for start in range(max(1, len(text) - 1)):
            bigram = text[start:start + 2].encode("utf-8")
            digest = hashlib.blake2b(bigram, digest_size=8).digest()
            bucket = int.from_bytes(digest, "big") % store.EMBED_DIM
            vector[bucket] += 1.0
        norm = math.hypot(*vector)
        vectors.append([value / norm for value in vector])
    return vectors


def fake_generate_factory(reply: str):
    def generate(prompt: str) -> str:
        return reply

    return generate


def make_index(posts, database_url: str) -> dict:
    return store.build_index(posts, fake_embed, database_url)


def drop_index(database_url: str) -> None:
    with closing(db.connect(database_url)) as conn, conn.transaction():
        conn.execute("DELETE FROM chunks")
        conn.execute("UPDATE posts SET indexed_at = NULL")


def seed_sample_posts(url: str) -> None:
    with closing(db.connect(url)) as conn, conn.transaction():
        db.ensure_schema(conn)
        for post in SAMPLE_POSTS:
            post_id = repo.create_post(
                conn, post["title"], post["body"], post["author"], post["tags"], post["created_at"], commit=False
            )
            for comment in post["comments"]:
                repo.add_comment(conn, post_id, comment["author"], comment["body"], comment["created_at"], commit=False)


class FakeClock:
    def __init__(self, start: datetime | None = None):
        self.now = datetime.now(timezone.utc) if start is None else start

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += timedelta(seconds=seconds)


def drain(url, embed=fake_embed, clock=None) -> int:
    from app.rag.worker import Worker

    return Worker(url, embed=embed, clock=clock, rand=lambda: 0.0, log=lambda *_: None).drain()
