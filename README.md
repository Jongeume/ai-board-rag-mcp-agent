# week16

크래프톤 정글 16주차 과제 저장소.

- 과제 요구사항 : (추가 예정)

## Day 1~2 게시판 실행

저장소 루트에서 Python 3.13 가상환경 `.venv`로 실행한다. AI 요약을 사용하려면 `.env.example`을 `.env`로 복사하고 `GEMINI_API_KEY`에 키를 넣는다.

```powershell
.venv/Scripts/python scripts/seed.py
.venv/Scripts/python run.py
```

[게시판 열기](http://127.0.0.1:5000). 데이터를 다시 넣을 때는 `scripts/seed.py --reset`을 실행한다. **직접 작성한 게시글과 댓글도 지워진다.**

다른 터미널에서 다음 명령으로 Gemini 응답을 확인하거나 RAG용 JSONL을 만든다.

```powershell
.venv/Scripts/python scripts/llm_smoke.py
.venv/Scripts/python scripts/build_docs.py
```

[Day 1~2 흐름 설명과 확인 기록](docs/flow/day1-2.md)
