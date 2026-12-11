import argparse
import sqlite3
import sys
from datetime import date
from pathlib import Path

from dotenv import load_dotenv


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import REPO_ROOT, default_db_path, resolve_repo_path
from app.seed import SeedError, seed_database


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    load_dotenv()

    parser = argparse.ArgumentParser(description="게시판에 seed 데이터를 넣습니다", exit_on_error=False)
    parser.add_argument("--db", default=default_db_path())
    parser.add_argument("--today", type=date.fromisoformat, default=date.today(), metavar="YYYY-MM-DD")
    parser.add_argument("--reset", action="store_true")
    try:
        args = parser.parse_args()
    except argparse.ArgumentError as error:
        parser.print_usage()
        print(error)
        return 2

    db_path = resolve_repo_path(args.db)
    print(f"대상 DB: {db_path}")
    try:
        count = seed_database(db_path, str(REPO_ROOT / "seed" / "posts.json"), args.today, args.reset)
    except (SeedError, OSError, sqlite3.Error) as error:
        print(error)
        return 1

    print(f"게시글 {count}개를 넣었습니다")
    return 0


if __name__ == "__main__":
    sys.exit(main())
