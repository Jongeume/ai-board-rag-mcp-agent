import argparse
import os
import sys
from contextlib import closing
from pathlib import Path

import psycopg
from chromadb.errors import ChromaError
from dotenv import load_dotenv


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import db, llm, repo
from app.rag import embeddings, store


def main(argv=None, embed=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    load_dotenv()

    parser = argparse.ArgumentParser(description="게시글의 검색 색인을 만듭니다", exit_on_error=False)
    parser.add_argument("--db", default=db.default_database_url())
    parser.add_argument("--out", default=os.environ.get("RAG_INDEX_PATH", "").strip() or "data/chroma")
    try:
        args = parser.parse_args(argv)
    except argparse.ArgumentError as error:
        parser.print_usage()
        print(error)
        return 2

    try:
        with closing(db.connect(args.db)) as conn:
            posts = repo.list_posts_full(conn)
        result = store.build_index(
            posts, embeddings.embed_texts if embed is None else embed, db.resolve_repo_path(args.out)
        )
    except psycopg.Error as error:
        print(str(error).partition("\n")[0])
        return 1
    except (ChromaError, llm.LLMError, OSError, ValueError) as error:
        print(error)
        return 1

    print(f"게시글 {result['posts']}개 → chunk {result['chunks']}개 (모델 {result['model']})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
