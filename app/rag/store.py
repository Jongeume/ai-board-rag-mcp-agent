import os
from datetime import datetime
from pathlib import Path
from threading import Lock

import chromadb
from chromadb.config import Settings
from chromadb.errors import InvalidArgumentError, NotFoundError

from app.db import resolve_repo_path
from app.rag import embeddings
from app.rag.documents import build_chunks


_COLLECTION = "posts"
_MISSING = "검색 색인이 없습니다. scripts/build_index.py 를 먼저 실행하세요"
_MISMATCH = "검색 색인이 현재 임베딩 설정과 맞지 않습니다. scripts/build_index.py 로 다시 만드세요"
_clients = {}
_client_lock = Lock()


class IndexMissingError(Exception):
    pass


class IndexMismatchError(Exception):
    pass


def _client(path: str | Path):
    absolute_path = str(Path(resolve_repo_path(str(path))).resolve())
    with _client_lock:
        if absolute_path not in _clients:
            _clients[absolute_path] = chromadb.PersistentClient(
                path=absolute_path, settings=Settings(anonymized_telemetry=False)
            )
        return _clients[absolute_path]


def build_index(posts: list[dict], embed, path: str | Path) -> dict:
    chunks = build_chunks(posts)
    texts = [chunk["text"] for chunk in chunks]
    model = os.environ.get("GEMINI_EMBED_MODEL", "").strip() or embeddings.DEFAULT_EMBED_MODEL
    vectors = embed(texts, "document") if texts else []
    dim = len(vectors[0]) if vectors else 768
    if len(vectors) != len(chunks) or any(not vector or len(vector) != dim for vector in vectors):
        raise ValueError("색인에 사용할 임베딩 개수 또는 차원이 올바르지 않습니다")

    ids = []
    metadatas = []
    for chunk in chunks:
        chunk_id = chunk["chunk_id"]
        ids.append(chunk_id)
        source = chunk["metadata"]
        metadata = {
            "post_id": source["post_id"],
            "title": source["title"],
            "chunk_index": int(chunk_id.rsplit("-", 1)[1]),
        }
        # Chroma only accepts non-empty lists in metadata.
        if source["tags"]:
            metadata["tags"] = source["tags"]
        metadatas.append(metadata)

    client = _client(path)
    try:
        client.delete_collection(_COLLECTION)
    except NotFoundError:
        pass
    collection = client.create_collection(
        _COLLECTION,
        embedding_function=None,
        metadata={
            "hnsw:space": "cosine",
            "embed_model": model,
            "dim": dim,
            "built_at": datetime.now().isoformat(timespec="seconds"),
        },
    )
    batch_size = client.get_max_batch_size()
    try:
        for start in range(0, len(chunks), batch_size):
            batch = slice(start, start + batch_size)
            collection.add(
                ids=ids[batch], embeddings=vectors[batch], documents=texts[batch], metadatas=metadatas[batch]
            )
    except Exception:
        client.delete_collection(_COLLECTION)
        raise

    return {"posts": len(posts), "chunks": len(chunks), "model": model, "dim": dim}


def search(path: str | Path, query_vector: list[float], k: int = 5) -> list[dict]:
    folder = Path(resolve_repo_path(str(path)))
    if not folder.is_dir():
        raise IndexMissingError(_MISSING)

    try:
        collection = _client(folder).get_collection(_COLLECTION, embedding_function=None)
        count = collection.count()
        if count == 0 or k <= 0:
            return []
        if len(query_vector) != (collection.metadata or {}).get("dim"):
            raise IndexMismatchError(_MISMATCH)
        result = collection.query(
            query_embeddings=[query_vector],
            n_results=min(k * 4, count),
            include=["documents", "metadatas", "distances"],
        )
    except NotFoundError as error:
        raise IndexMissingError(_MISSING) from error
    except InvalidArgumentError as error:
        raise IndexMismatchError(_MISMATCH) from error

    neighbors = zip(
        result["distances"][0], result["ids"][0], result["documents"][0], result["metadatas"][0], strict=True
    )
    hits = []
    seen = set()
    for distance, chunk_id, document, metadata in sorted(neighbors, key=lambda row: row[0]):
        post_id = metadata["post_id"]
        if post_id in seen:
            continue
        seen.add(post_id)
        hits.append({
            "post_id": post_id,
            "title": metadata["title"],
            "tags": metadata.get("tags", []),
            "score": 1 - distance,
            "chunk_id": chunk_id,
            "text": document,
        })
        if len(hits) == k:
            break
    return hits
