import sys
from pathlib import Path

from dotenv import load_dotenv


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import llm


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    load_dotenv()

    print(f"모델: {llm.current_model()}")
    try:
        print(llm.generate("한 문장으로 자기소개해 줘"))
    except llm.LLMError as error:
        print(error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
