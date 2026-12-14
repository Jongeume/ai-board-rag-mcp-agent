import argparse
import sys
from pathlib import Path

import psycopg
from dotenv import load_dotenv


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import db
from app.rag import jobs, store


def main(argv=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    load_dotenv()

    parser = argparse.ArgumentParser(description="게시글의 검색 색인 작업을 등록합니다", exit_on_error=False)
    parser.add_argument("--db", default=db.default_database_url())
    try:
        args = parser.parse_args(argv)
    except argparse.ArgumentError as error:
        parser.print_usage()
        print(error)
        return 2

    try:
        models = store.indexed_models(args.db)
        model = store.current_embed_model()
        if models and models != [model]:
            print(f"임베딩 모델이 바뀌었습니다 ({', '.join(models)} → {model}). 전체 재색인합니다")
        with db.connect(args.db) as conn:
            failed = jobs.failed_index_count(conn)
            count = jobs.enqueue_all(conn)
            total = conn.execute("SELECT count(*) AS count FROM posts").fetchone()["count"]
            pending = jobs.pending_index_count(conn)
    except psycopg.Error as error:
        print(str(error).partition("\n")[0])
        return 1

    print(
        f"색인 작업 {count}개 등록 (게시글 {total}개, 색인 대기 {pending}개, 다시 등록한 색인 실패 {failed}개). "
        "scripts/worker.py 로 처리하세요"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
