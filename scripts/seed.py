import argparse
import sys
from datetime import date
from pathlib import Path

import psycopg
from dotenv import load_dotenv


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.db import REPO_ROOT, default_database_url, mask_database_url
from app.seed import SeedError, seed_database


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    load_dotenv()

    parser = argparse.ArgumentParser(description="게시판에 seed 데이터를 넣습니다", exit_on_error=False)
    parser.add_argument("--db", default=default_database_url())
    parser.add_argument("--today", type=date.fromisoformat, default=date.today(), metavar="YYYY-MM-DD")
    parser.add_argument("--reset", action="store_true")
    try:
        args = parser.parse_args()
    except argparse.ArgumentError as error:
        parser.print_usage()
        print(error)
        return 2

    try:
        count = seed_database(args.db, str(REPO_ROOT / "seed" / "posts.json"), args.today, args.reset)
    except psycopg.Error as error:
        print(str(error).partition("\n")[0])
        return 1
    except (SeedError, OSError) as error:
        print(error)
        return 1

    print(f"대상 DB: {mask_database_url(args.db)}")
    print(f"게시글 {count}개를 넣었습니다")
    return 0


if __name__ == "__main__":
    sys.exit(main())
