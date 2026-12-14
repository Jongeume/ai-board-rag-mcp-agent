import argparse
import sqlite3
import sys
from pathlib import Path

from dotenv import load_dotenv


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import default_db_path, resolve_repo_path
from app.rag.export import export_chunks


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    load_dotenv()

    parser = argparse.ArgumentParser(description="게시글을 RAG 문서로 내보냅니다", exit_on_error=False)
    parser.add_argument("--db", default=default_db_path())
    parser.add_argument("--out", default="data/rag_docs.jsonl")
    parser.add_argument("--size", type=int, default=500)
    parser.add_argument("--overlap", type=int, default=100)
    try:
        args = parser.parse_args()
    except argparse.ArgumentError as error:
        parser.print_usage()
        print(error)
        return 2

    try:
        n_posts, n_chunks = export_chunks(
            resolve_repo_path(args.db), resolve_repo_path(args.out), args.size, args.overlap
        )
    except (OSError, sqlite3.Error, ValueError) as error:
        print(error)
        return 1

    print(f"게시글 {n_posts}개 → chunk {n_chunks}개")
    return 0


if __name__ == "__main__":
    sys.exit(main())
