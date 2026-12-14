# Day 1~2 게시판 흐름

```mermaid
flowchart LR
    subgraph board["게시판"]
        browser["브라우저"] --> api["게시판 API"]
        api --> repo["repo.py"]
        repo --> db["SQLite"]
    end
    subgraph summary["AI 요약"]
        button["AI 요약 버튼"] --> endpoint["POST /api/posts/&lt;id&gt;/summary"]
        endpoint --> prompt["summary.py"]
        prompt --> llm["llm.py"]
        llm --> gemini["Gemini"]
    end
    subgraph rag["RAG 준비"]
        post["게시글"] --> document["post_to_document"]
        document --> chunk["chunk_text"]
        chunk --> jsonl["rag_docs.jsonl"]
    end
```

1. 브라우저가 게시판 API를 호출하면 `repo.py`가 SQLite에서 글과 댓글을 읽거나 저장한다. 화면은 API가 돌려준 JSON을 표시한다.
2. AI 요약 버튼을 누르면 요약 API가 글과 댓글을 가져온다. `summary.py`가 프롬프트를 만들고 `llm.py`가 Gemini에 보내면 화면에 요약 결과가 표시된다.
3. `build_docs.py`는 SQLite의 모든 글을 문서로 바꾼다. 본문과 댓글을 기본 500자 이하로 나누고, 이어지는 chunk의 앞에는 이전 chunk의 마지막 100자를 넣는다. 같은 문단의 조각은 빈 줄 없이 잇는다. 각 chunk 앞에 제목과 태그를 붙이고 `data/rag_docs.jsonl`에 한 줄씩 쓴다.

## 실행 방법

저장소 루트에서 Python 3.13 가상환경 `.venv`를 사용한다. `.env.example`을 `.env`로 복사하고 Gemini를 확인할 때 `GEMINI_API_KEY`에 발급받은 키를 넣는다. B6은 키가 비어 있는 상태에서 확인하고, B7과 G1은 키를 넣은 뒤 확인한다.

처음에는 seed 데이터를 넣고 서버를 실행한다.

```powershell
.venv/Scripts/python scripts/seed.py
.venv/Scripts/python run.py
```

[브라우저에서 게시판을 연다](http://127.0.0.1:5000). seed 데이터를 다시 넣으려면 서버를 종료하고 아래 명령을 실행한 뒤 다시 시작한다. **초기화하면 직접 작성한 게시글과 댓글도 지워진다.**

```powershell
.venv/Scripts/python scripts/seed.py --reset
```

다른 터미널에서 Gemini 연결을 확인하고 RAG용 JSONL을 내보낼 수 있다. `build_docs.py`는 읽은 글 수와 내보낸 chunk 수를 출력한다.

```powershell
.venv/Scripts/python scripts/llm_smoke.py
.venv/Scripts/python scripts/build_docs.py
```

## 확인 기록

B7과 G1의 결과에는 모델 이름과 확인 결과를 한 줄로 적는다. API 키는 기록하지 않는다.

| # | 할 일 | 통과 기준 | 날짜 | 결과 |
|---|---|---|---|---|
| B1 | 목록 열기 | 30개 이상, 줄마다 제목 · 작성자 · 태그 · 작성일 | | |
| B2 | 제목 클릭 / `/posts/99999` 열기 | 본문 · 태그 · 댓글이 보임 / “게시글을 찾을 수 없습니다” | | |
| B3 | `/new`에서 태그 `RAG, chunk`로 저장 / 제목 비우고 저장 | 새 글 상세로 이동, 목록 맨 위에 보임 / 오류 문구가 뜨고 저장 안 됨 | | |
| B4 | 댓글 등록 후 새로고침 / 빈 댓글 | 바로 보이고 새로고침 뒤에도 남음 / 오류 문구 | | |
| B5 | 제목이 `<script>alert(1)</script>`인 글 작성 | 알림창 없이 글자 그대로 보임 | | |
| B6 | `.env`에 키 없이 서버 실행 → AI 요약 | “요약 중…” 다음에 “GEMINI_API_KEY가 설정되지 않았습니다”, 버튼 다시 눌림 | | |
| B7 | 키를 넣고 재시작 → 댓글 있는 seed 글에서 AI 요약 | `질문 요지:` · `댓글 흐름:` · `결론:` 세 줄 | | |
| G1 | `.venv/Scripts/python scripts/llm_smoke.py` 실행 | 종료 코드 0, 모델 이름과 비어 있지 않은 한국어 답이 출력됨 | | |
