import argparse
import sys
from pathlib import Path

import psycopg
from dotenv import load_dotenv


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import db
from app.rag.worker import Worker


def main(argv=None, embed=None) -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    load_dotenv()

    parser = argparse.ArgumentParser(description="게시글 색인 작업을 처리합니다", exit_on_error=False)
    parser.add_argument("--db", default=db.default_database_url())
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--once", action="store_true")
    mode.add_argument("--drain", action="store_true")
    try:
        args = parser.parse_args(argv)
    except argparse.ArgumentError as error:
        parser.print_usage()
        print(error)
        return 2

    print(f"대상 DB: {db.mask_database_url(args.db)}")
    worker = Worker(args.db, embed=embed)
    try:
        if args.once:
            worker.run_once()
        elif args.drain:
            worker.drain()
        else:
            worker.run_forever()
    except psycopg.Error as error:
        message = str(error).partition("\n")[0]
        print(f"DB 오류: {message}")
        return 1
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
