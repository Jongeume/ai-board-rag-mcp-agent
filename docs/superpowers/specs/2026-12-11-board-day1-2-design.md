# W16 AI 게시판 도우미 — Day 1~2 설계

- 날짜 : 2026-12-11
- 요구사항 원본 : `D:/ObsidianVaults/크래프톤정글/주차 학습/16주차/W16 과제요구사항.md`
- 이 문서의 범위 : 과제 1주 흐름 중 Day 1(게시판 웹앱)과 Day 2(LLM 연결 · RAG 준비)

---

## 1. 의도와 이유

- 작은 게시판을 만들고, 이후 Day 3~5에 RAG · MCP · Agent를 붙일 바탕을 준비한다.
- 코드는 전부 에이전트가 구현한다 (사용자 결정, 12-11).
	- 과제 문서의 "구현은 최대한 직접"은 따르지 않는다.
	- 사용자는 큰 흐름과 "이렇게 쓰는구나"를 이해하는 데 집중한다.
	- 남는 시간은 최신 RAG 기법을 시도하는 데 쓴다.
- 그래서 단계마다 사람이 읽을 흐름 설명을 남긴다. 이 설명은 README에 그대로 들어간다.

## 2. 목표 · 비목표 · 실패 조건

목표 (Day 1~2 끝날 때 확인할 것)

- 게시글 목록 · 상세 · 작성 · 댓글 API와 화면이 브라우저에서 동작한다.
- seed 게시글 30개 이상이 DB에 들어 있다.
- 상세 화면의 **AI 요약** 버튼을 누르면 Gemini가 게시글과 댓글을 요약해 보여준다.
- 게시글을 RAG 문서로 바꾸고 chunk로 나누는 코드가 있다. 결과를 파일로 뽑아 눈으로 확인할 수 있다.

비목표 (이번에 하지 않음)

- embedding 생성, 벡터 검색, top-k, `/api/rag/ask`, AI 도우미 화면 → Day 3
- MCP tool → Day 4, Agent · "AI로 점검" 버튼 → Day 5
- 회원가입 · 로그인, 수정 · 삭제, 페이지네이션
- 팀 리포 연결 (지금은 개인 리포 `week16`에서 작업)

실패 조건 (동작해도 실패로 보는 것)

- API 키가 커밋된다.
- 테스트가 실제 Gemini를 호출한다 (무료 한도를 쓰고, 키 없는 환경에서 깨진다).
- Day 3에서 RAG 검색 방식을 바꾸려면 게시판 코드까지 고쳐야 하는 구조

## 3. 제약

- Windows 10, Python 3.13 (`C:/Python313/python`). 가상환경은 `.venv`.
- LLM : Google Gemini API **무료 등급** (사용자 결정). 분당·일일 호출 한도가 있다.
- 무료 등급 입력은 Google의 모델 개선에 쓰일 수 있다. seed 데이터는 지어낸 학습 질문이라 문제없다.
- 키는 `.env`의 `GEMINI_API_KEY`로만 읽는다. `.env`는 `.gitignore`에 넣고, `.env.example`만 커밋한다.
- 구현자는 Codex, 커밋은 Claude Code (`AI_ROLES.md`).

## 4. 검토한 방식

무료 LLM (사용자가 A를 고름)

| 안 | 내용 | 장점 | 단점 |
|---|---|---|---|
| **A. Gemini 무료 등급** (선택) | 답변 · embedding 모두 Gemini | 키 하나, 설정 가장 단순, 한국어 양호 | 호출 한도, 무료 입력이 학습에 쓰일 수 있음 |
| B. Groq 무료 + 로컬 embedding | 답변은 Groq, embedding은 PC에서 | 답변 빠름, embedding 한도 없음 | 키와 모델 다운로드 둘 다 준비, 모델 용량 큼 |
| C. Ollama 전부 로컬 | 키 없음 | 한도 없음 | 느리고 품질 낮음, 시간 부족한 상황에 안 맞음 |

스택 (Claude Code 결정 — 사용자가 바꿀 수 있음)

- Flask + SQLite + HTML · CSS · 순수 JS(fetch)
- 이유 : 과제 권장 스택이고, 따로 띄울 DB 서버가 없어 가장 빠르다.
- 버린 안 : MongoDB · PostgreSQL은 설치 · 실행 부담만 늘고, Day 1~2에서 얻는 것이 없다.

## 5. 설계

### 5.1 폴더 구조

```text
week16/
  app/
    __init__.py        # create_app()
    db.py              # SQLite 연결, 스키마 생성
    posts.py           # 게시판 API (Blueprint)
    llm.py             # Gemini 호출을 감싼 유일한 파일
    rag/
      documents.py     # 게시글 → RAG 문서, chunk 분할
  static/              # 화면 (HTML · CSS · JS)
  seed/posts.json      # seed 게시글 30개 이상
  scripts/
    seed.py            # DB 초기화 + seed 넣기
    llm_smoke.py       # 실제 Gemini 한 번 호출해 보기 (수동)
    build_docs.py      # RAG 문서 · chunk를 data/rag_docs.jsonl로 출력
  tests/               # pytest
  docs/flow/           # 사람용 흐름 설명
  .env.example  requirements.txt  run.py
```

### 5.2 데이터 (SQLite)

- `posts(id, title, body, author, created_at)`
- `comments(id, post_id, author, body, created_at)`
- `tags(id, name UNIQUE)`, `post_tags(post_id, tag_id)`
- 시각은 ISO 8601 문자열 (`2026-12-08T09:30:00`)
- API 응답 모양은 과제 문서 6절 JSON 예시를 따른다 (`tags`는 문자열 배열, 상세에는 `comments` 배열 포함).

### 5.3 API

| Method | Path | 역할 | 오류 |
|---|---|---|---|
| GET | `/api/posts` | 목록 : id · 제목 · 작성자 · 태그 · 작성일, 최신순 | — |
| GET | `/api/posts/<id>` | 상세 : 본문 · 태그 · 댓글 | 없으면 404 |
| POST | `/api/posts` | 작성 : title · body · author · tags | 빈 title · body는 400 |
| POST | `/api/posts/<id>/comments` | 댓글 작성 | 없는 글 404, 빈 body 400 |
| POST | `/api/posts/<id>/summary` | AI 요약 (게시글 + 댓글) | 없는 글 404, LLM 실패 503 |

- 오류는 모두 `{"error": "사람이 읽을 이유"}` JSON으로 준다.
- author가 비면 `"anonymous"`로 넣는다.
- tags는 배열 또는 쉼표 문자열을 받아 앞뒤 공백을 자르고 중복을 없앤다.

### 5.4 화면

- `/` 목록 : 제목 · 작성자 · 태그 · 작성일, 제목을 누르면 상세로 간다.
- `/posts/<id>` 상세 : 본문 · 태그 · 댓글 목록 · 댓글 입력 · **AI 요약** 버튼과 결과 영역
	- 요약 중에는 "요약 중…"을 보여준다. 실패하면 서버가 준 이유를 보여준다.
- `/new` 작성 : 제목 · 본문 · 태그(쉼표) · 작성자 → 저장하면 상세로 간다.
- Flask가 `static/`의 HTML을 그대로 내주고, 데이터는 JS가 fetch로 가져온다.

### 5.5 LLM 감싸기 (`app/llm.py`)

- 바깥에 보이는 것은 함수 하나 : `generate(prompt: str) -> str`
	- Day 3에 `embed(texts) -> list[list[float]]`를 같은 파일에 더한다.
- 모델 이름은 환경 변수 `GEMINI_MODEL`, 기본값은 구현 시점 Gemini 공식 문서의 무료 등급 Flash 계열 모델
- 공식 Python SDK(`google-genai`)를 쓴다. 패키지 이름 · 호출법은 구현 시 공식 문서로 확인한다.
- 실패는 `LLMError(이유)` 하나로 바꿔 올린다. 구분할 이유 세 가지
	- 키 없음 → "GEMINI_API_KEY가 설정되지 않았습니다"
	- 한도 초과(429) → "무료 호출 한도를 넘었습니다. 잠시 후 다시 시도하세요"
	- 그 밖 → 원래 오류 메시지 요약
- 요약 프롬프트 : 한국어, 질문 요지 · 댓글 흐름 · 결론(없으면 "결론 없음") 세 줄 형식

### 5.6 RAG 준비 (`app/rag/documents.py`)

- `post_to_document(post) -> dict`
	- text : 제목 · 태그 · 본문 · 댓글(작성자 : 내용)을 구분 표시와 함께 이어 붙인 문자열
	- metadata : `post_id`, `title`, `tags`, `created_at`
- `chunk_text(text, size=500, overlap=100) -> list[str]` : 글자 수 기준
	- 문단 경계(빈 줄)를 우선해 자르고, 한 문단이 size보다 길 때만 글자 단위로 자른다.
	- overlap은 이어지는 두 chunk 사이에 항상 둔다 : 다음 chunk는 앞 chunk의 마지막 overlap 글자로 시작한다. text가 size 이하면 chunk 1개, overlap 없음.
	- size · overlap 값은 Claude Code 결정. Day 3 이후 실험으로 바꿀 수 있게 인자로 둔다.
- `build_chunks(posts) -> list[dict]` : chunk마다 `chunk_id`(`<post_id>-<n>`), text, metadata
	- 자르는 대상은 **본문 + 댓글** 부분이다. 제목 · 태그 머리말은 자르지 않고 **모든 chunk 앞에 붙인다.** 그래서 어느 chunk가 검색돼도 어느 글인지 알 수 있다. (Claude Code 결정)
	- size는 머리말을 뺀 본문 · 댓글 부분 길이에 적용한다.
- `scripts/build_docs.py` : DB의 모든 글을 chunk로 만들어 `data/rag_docs.jsonl`에 쓰고, 글 수 · chunk 수를 출력한다. `data/`는 커밋하지 않는다.
- 이 모듈은 Flask · DB에 의존하지 않는다 (게시글 dict만 받는다). Day 3에서 검색 방식을 바꿔도 게시판 코드는 그대로 둔다.

### 5.7 seed 데이터 (`seed/posts.json`)

- 30개 이상, 한국어, 주제 : 정글 학습 Q&A · 알고리즘 · 운영체제 · 네트워크 · RAG/LLM · 프로젝트 회고
- 글마다 태그 2~4개, 댓글 0~4개, 작성일은 최근 3주에 흩어 놓는다 (Day 5 주간 리포트용).
	- `posts.json`에는 절대 날짜 대신 상대값을 적는다 : `days_ago`(정수), `time`(`"09:30"`). 댓글도 글 기준 `minutes_after`로 적는다. (Claude Code 결정)
	- `seed.py`가 실행한 날을 기준으로 실제 `created_at`을 계산한다. 그래서 시연 날에도 "이번 주" 글이 있다.
	- 기준 날짜는 인자로 받을 수 있게 한다 (`--today 2026-12-11`). 테스트는 날짜를 고정해, 같은 기준 날짜면 결과가 항상 같음을 확인한다.
- 뒤 단계 시연을 위해 일부러 넣는 글
	- 프로세스 · 스레드 · 문맥 교환 비용을 다룬 글 2~3개 (과제 10절 통합 시나리오의 중복 판단용)
	- 댓글끼리 의견이 갈리는 글 1~2개 (운영자 보조용)
	- 본문이 500자를 넘는 글 몇 개 (chunk가 여러 개로 나뉘는지 확인용)
- `scripts/seed.py`는 DB를 지우고 다시 만든 뒤 seed를 넣는다. 같은 기준 날짜로 몇 번을 돌려도 결과가 같다.

### 5.8 테스트

- pytest, 임시 SQLite 파일을 쓴다.
- 게시판 API : 목록 · 상세 · 작성 · 댓글, 404 · 400 경우
- 요약 API : `llm.generate`를 가짜로 바꿔 성공 · `LLMError`→503을 확인한다. **실제 Gemini 호출 금지**
- RAG 준비 : 문서 text에 제목 · 태그 · 본문 · 댓글이 다 들어가는지, chunk 길이 · overlap · 짧은 글은 chunk 1개인지
- seed : 30개 이상, 모든 글에 태그가 있는지
- 실제 Gemini 확인은 `scripts/llm_smoke.py`를 사용자가 키를 넣고 한 번 돌려서 한다.

### 5.9 흐름 설명 (사용자용)

- `docs/flow/day1-2.md` : 브라우저 → API → DB, 요약 버튼 → llm.py → Gemini, 게시글 → 문서 → chunk 흐름을 그림 한 장과 짧은 설명으로
- 실행 방법(가상환경, `.env`, seed, 서버 실행)을 같이 적는다. README로 옮겨 쓸 수 있게 쓴다.

## 6. 구현자에게 맡기는 것

- CSS 모양, HTML 세부 구조, JS 파일 나누기
- Blueprint · 함수 안쪽 구조, 에러 처리 세부
- seed 글의 구체적인 내용 (5.7의 조건만 지키면 된다)
- `requirements.txt` 버전 고정 방식
