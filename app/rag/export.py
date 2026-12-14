import json
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile

from app.db import connect
from app.rag.documents import build_chunks
from app.repo import list_posts_full


def export_chunks(
    db_path: str, out_path: str, size: int = 500, overlap: int = 100
) -> tuple[int, int]:
    if not Path(db_path).exists():
        raise FileNotFoundError(f"DB 파일이 없습니다: {db_path}")

    with closing(connect(db_path)) as conn:
        posts = list_posts_full(conn)
    chunks = build_chunks(posts, size, overlap)

    output = Path(out_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    stream = NamedTemporaryFile(
        mode="w", encoding="utf-8", newline="\n", dir=output.parent, delete=False
    )
    temporary_path = Path(stream.name)
    try:
        with stream:
            for chunk in chunks:
                stream.write(json.dumps(chunk, ensure_ascii=False) + "\n")
        temporary_path.replace(output)
    finally:
        temporary_path.unlink(missing_ok=True)

    return len(posts), len(chunks)
