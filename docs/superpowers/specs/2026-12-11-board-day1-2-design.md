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

- 오류는 모두 `{"error": "사람이 읽을 이유"}` JSON으로 준다. `/api/` 아래의 없는 경로 · 숫자가 아닌 id도 404 JSON이다.
- author가 비거나 null이면 `"anonymous"`로 넣는다.
- tags는 배열 또는 쉼표 문자열을 받아 앞뒤 공백을 자르고, 빈 값을 버리고, 중복을 없앤다.
- 성공 응답
	- 글 작성 : 201, 상세 조회와 같은 모양
	- 댓글 작성 : 201, `{"id","author","body","created_at"}`
	- 요약 : 200, `{"summary": "..."}`
- 잘못된 입력 (모두 400, 저장하지 않음)
	- 본문이 JSON 객체가 아님 (깨진 JSON · 배열 · 숫자) → "JSON 본문이 필요합니다"
	- title · body가 없거나, 문자열이 아니거나(null · 숫자), 공백뿐 → "제목과 본문은 필수입니다"
	- 댓글 body가 위와 같은 경우 (없거나, 문자열이 아니거나, 공백뿐) → "댓글 내용은 필수입니다"
	- tags가 배열 · 문자열 · null이 아니거나, 배열 안에 문자열이 아닌 값 → "태그는 문자열이어야 합니다"
	- author가 문자열도 null도 아님 (글 · 댓글) → "작성자는 문자열이어야 합니다"
- `/api/` 아래에서 예상 못 한 오류 → 500 `{"error": "서버 오류가 발생했습니다"}` (HTML 오류 페이지를 내지 않는다)

### 5.4 화면

- `/` 목록 : 제목 · 작성자 · 태그 · 작성일, 제목을 누르면 상세로 간다.
- `/posts/<id>` 상세 : 본문 · 태그 · 댓글 목록 · 댓글 입력 · **AI 요약** 버튼과 결과 영역
	- 요약 중에는 "요약 중…"을 보여준다. 실패하면 서버가 준 이유를 보여준다.
- `/new` 작성 : 제목 · 본문 · 태그(쉼표) · 작성자 → 저장하면 상세로 간다.
- 빈 상태 : 목록이 비면 "아직 게시글이 없습니다", 댓글이 없으면 "댓글이 없습니다"
- 저장 실패 (글 · 댓글) : 서버가 준 오류 문구를 폼 아래에 보여주고, 입력한 내용은 지우지 않는다.
- 사용자 데이터는 글자로만 넣는다 (HTML로 해석하지 않는다).
- Flask가 `static/`의 HTML을 그대로 내주고, 데이터는 JS가 fetch로 가져온다.

### 5.5 LLM 감싸기 (`app/llm.py`)

- 바깥에 보이는 것은 함수 하나 : `generate(prompt: str) -> str`
	- Day 3에 `embed(texts) -> list[list[float]]`를 같은 파일에 더한다.
- 모델 이름은 환경 변수 `GEMINI_MODEL`, 기본값은 구현 시점 Gemini 공식 문서의 무료 등급 Flash 계열 모델
- 환경 변수 규칙 (`GEMINI_MODEL` · `DATABASE_PATH` 공통) : 없거나 빈 값(공백뿐 포함)이면 기본값을 쓴다. `.env.example`을 복사해 빈 칸을 남겨도 동작해야 한다. (12-11 사용자 승인)
- 시간 초과 판정 : SDK(google-genai 3.9.0)는 HTTP 라이브러리로 `httpx2`를 쓰고, 그 시간 초과 예외 `httpx2.TimeoutException`은 표준 `TimeoutError`의 하위 클래스가 아니다. 두 가지 모두 시간 초과로 본다. (12-11 Task 0에서 확인)
- 공식 Python SDK(`google-genai`)를 쓴다. 패키지 이름 · 호출법은 구현 시 공식 문서로 확인한다.
- 실패는 `LLMError(이유)` 하나로 바꿔 올린다. 구분할 이유
	- 키 없음 → "GEMINI_API_KEY가 설정되지 않았습니다" (네트워크 호출 없음)
	- 한도 초과(429) → "무료 호출 한도를 넘었습니다. 분당 한도면 잠시 후, 일일 한도면 내일 다시 시도하세요"
	- 시간 초과(30초) → "Gemini 응답이 30초 안에 오지 않았습니다" (SDK의 시간 상한 설정법은 구현 시 공식 문서로 확인)
	- 결과가 없거나 공백뿐 (안전 필터로 막힌 응답 포함) → "Gemini가 빈 응답을 돌려주었습니다"
	- 그 밖 → "Gemini 호출 실패: " + 원래 오류 메시지, 200자 이내
- 요약 프롬프트 : 한국어, 질문 요지 · 댓글 흐름 · 결론(없으면 "결론 없음") 세 줄 형식. 댓글이 없는 글도 같은 형식이다.
- `scripts/llm_smoke.py` : 사용한 모델 이름과 Gemini 답을 출력한다. `LLMError`면 문구를 출력하고 종료 코드 1.

### 5.6 RAG 준비 (`app/rag/documents.py`)

- `post_to_document(post) -> dict`
	- text : 제목 · 태그 · 본문 · 댓글(작성자 : 내용)을 구분 표시와 함께 이어 붙인 문자열
	- metadata : `post_id`, `title`, `tags`, `created_at`
- `chunk_text(text, size=500, overlap=100) -> list[str]` : 글자 수 기준
	- 규칙 우선순위 (12-11 사용자 승인)
		1. 모든 chunk는 size 글자 이하다.
		2. 매 chunk에 새 글자가 1자 이상 들어가, 반드시 끝난다.
		3. 이어지는 chunk는 앞 chunk의 마지막 overlap 글자로 시작한다.
		4. 1~3을 지키는 범위에서 문단(빈 줄) 경계에서 자른다.
	- 인자 : `overlap < 0` 이거나 `overlap + 2 >= size` 이면 `ValueError`
	- 빈 문자열이나 공백뿐이면 `[]`. size 이하이면 `[text]` (overlap 없음)
	- `(size − overlap − 2)` 자를 넘는 문단은 그 길이씩 글자 단위 조각으로 나눈다. 기본값이면 398자다. 같은 문단 조각은 다시 빈 줄 없이 이어 붙이므로, 450자 문단이 chunk 하나에 그대로 들어갈 수도 있다. chunk 경계는 상한을 지키려고 문단 한가운데에 올 수 있다 (문단 보존보다 상한이 먼저).
	- 보장 : 원문의 모든 글자가 어느 chunk에든 들어간다.
	- 잇는 방식 : 서로 다른 문단 사이에만 빈 줄 `"\n\n"`을 넣는다. 한 문단에서 잘린 조각끼리, 그리고 앞 chunk에서 가져온 overlap 뒤에 같은 문단의 조각이 이어질 때는 아무것도 넣지 않고 바로 잇는다. 그래서 문단 안에 없던 빈 줄이 생기지 않는다. (12-11 opus-critic 리뷰 반영, 사용자 승인)
	- 보장하지 않음 : 문단 사이 빈 줄 개수까지 똑같이 되살리지는 않는다. 빈 문단과 공백뿐인 문단은 버린다.
	- size · overlap 값은 Claude Code 결정. Day 3 이후 실험으로 바꿀 수 있게 인자로 둔다.
- `build_chunks(posts) -> list[dict]` : chunk마다 `chunk_id`(`<post_id>-<n>`), text, metadata
	- 자르는 대상은 **본문 + 댓글** 부분이다. 제목 · 태그 머리말은 자르지 않고 **모든 chunk 앞에 붙인다.** 그래서 어느 chunk가 검색돼도 어느 글인지 알 수 있다. (Claude Code 결정)
	- size는 머리말을 뺀 본문 · 댓글 부분 길이에 적용한다.
- `scripts/build_docs.py` : DB의 모든 글을 chunk로 만들어 `data/rag_docs.jsonl`에 쓰고, 글 수 · chunk 수를 출력한다. `data/`는 커밋하지 않는다.
	- 핵심은 `export_chunks(db_path, out_path, size, overlap) -> tuple[int, int]` (글 수, chunk 수) 함수로 두어 테스트에서 부를 수 있게 한다.
- 이 모듈은 Flask 앱 · DB를 부르지 않고 게시글 dict만 받는다 (`app` 패키지 아래라 import 시 Flask가 함께 로드되는 것은 허용). Day 3에서 검색 방식을 바꿔도 게시판 코드는 그대로 둔다.

### 5.7 seed 데이터 (`seed/posts.json`)

- 30개 이상, 한국어, 주제 : 정글 학습 Q&A · 알고리즘 · 운영체제 · 네트워크 · RAG/LLM · 프로젝트 회고
- 글마다 태그 2~4개, 댓글 0~4개, 작성일은 최근 3주에 흩어 놓는다 (Day 5 주간 리포트용).
	- `posts.json`에는 절대 날짜 대신 상대값을 적는다 : `days_ago`(정수), `time`(`"09:30"`). 댓글도 글 기준 `minutes_after`로 적는다. (Claude Code 결정)
	- `seed.py`가 실행한 날을 기준으로 실제 `created_at`을 계산한다. 그래서 시연 날에도 "이번 주" 글이 있다.
	- 오늘 날짜 글은 두지 않는다 (`days_ago` 1~20). 모든 글 · 댓글 시각은 기준 날짜 0시보다 앞선다. 그래서 시연 중 새로 쓴 글이 항상 목록 맨 위에 온다. 최근 7일 글은 1~6일 전 글로 5개 이상 둔다. (12-11 사용자 승인)
	- 새 글 · 댓글의 시각(`now_iso`)은 서버 PC의 로컬 시각, 초 단위다. seed 기준 날짜도 로컬 날짜다.
	- 기준 날짜는 인자로 받을 수 있게 한다 (`--today 2026-12-11`). 테스트는 날짜를 고정해, 같은 기준 날짜면 결과가 항상 같음을 확인한다.
- 뒤 단계 시연을 위해 일부러 넣는 글
	- 프로세스 · 스레드 · 문맥 교환 비용을 다룬 글 2~3개 (과제 10절 통합 시나리오의 중복 판단용)
	- 댓글끼리 의견이 갈리는 글 1~2개 (운영자 보조용)
	- 본문이 500자를 넘는 글 몇 개 (chunk가 여러 개로 나뉘는지 확인용)
- `scripts/seed.py`는 DB를 지우고 다시 만든 뒤 seed를 넣는다. 같은 기준 날짜로 몇 번을 돌려도 결과가 같다.
	- 대상 DB : `--db`, 기본은 앱과 같은 DB (`.env`의 `DATABASE_PATH`, 없거나 비면 저장소 루트 기준 `instance/board.db`. 상대 경로는 실행 위치가 아니라 저장소 루트 기준으로 푼다). 기본 경로는 한 곳에서 정해 앱 · seed · export가 같이 쓴다. 실행할 때 대상 경로를 출력한다.
	- DB 파일의 상위 폴더가 없으면 만든다 (앱 · seed · export 모두).
	- 대상 DB에 글이 이미 있으면 `--reset` 없이는 아무것도 바꾸지 않고 종료 코드 1로 끝난다. (12-11 사용자 승인)
	- `posts.json`을 먼저 읽고 검사한 뒤 DB를 건드린다.
	- 테이블 재생성과 seed 적재를 한 트랜잭션으로 묶는다. 중간에 실패하면 되돌려 이전 DB가 그대로 남는다.

### 5.8 테스트

- pytest, 임시 SQLite 파일을 쓴다.
- 게시판 API : 목록 · 상세 · 작성 · 댓글, 404 · 400 경우
- 요약 API : `llm.generate`를 가짜로 바꿔 성공 · `LLMError`→503을 확인한다. **실제 Gemini 호출 금지**
- 요약 실패 문구 : 키 없음 · 429 · 시간 초과 · 빈 응답 · 그 밖. 댓글 없는 글의 요약 프롬프트
- 게시판 API 잘못된 입력 : 5.3의 400 경우 전부, 저장되지 않았는지까지
- RAG 준비 : 문서 text에 제목 · 태그 · 본문 · 댓글이 다 들어가는지, 그리고 chunk 경계
	- 450자 문단 2개 → 모든 chunk 500자 이하, 100자 겹침 유지
	- 500자 → 1개, 501자 → 2개, `""` → `[]`
	- `overlap=-1`, `overlap=498` → `ValueError`
	- 모든 문단의 앞 20자가 어떤 chunk에든 있다
- seed : 30개 이상, 모든 글에 태그, 글이 있는 DB에 `--reset` 없이 실행하면 변화 없음, 깨진 seed 파일이면 이전 데이터 유지
- seed → JSONL 통합 : 임시 DB에 고정 날짜로 seed → `export_chunks` → JSONL을 줄마다 읽어
	- DB 글 수 30개 이상, 내보낸 `post_id` 묶음 = DB 글 id 묶음, `chunk_id` 중복 없음
	- 500자를 넘는 글 3개 이상이 chunk 2개 이상
	- 댓글 내용 하나가 어떤 chunk에 있다
	- 모든 줄의 metadata에 `post_id` · `title`이 있다 (원본 7절 "참고 게시글 ID와 제목 표시"의 바탕)

### 5.8.1 화면 확인과 실제 Gemini 확인 (12-11 사용자 승인)

- 사용자가 브라우저로 직접 한다. 결과는 `docs/flow/day1-2.md`의 "확인 기록"에 남긴다.
- 준비 : `scripts/seed.py --reset` → `run.py` → `http://127.0.0.1:5000`

| # | 할 일 | 통과 기준 |
|---|---|---|
| B1 | 목록 열기 | 30개 이상, 줄마다 제목 · 작성자 · 태그 · 작성일 |
| B2 | 제목 클릭 / `/posts/99999` 열기 | 본문 · 태그 · 댓글이 보임 / "게시글을 찾을 수 없습니다" |
| B3 | `/new`에서 태그 `RAG, chunk`로 저장 / 제목 비우고 저장 | 새 글 상세로 이동, 목록 맨 위에 보임 / 오류 문구가 뜨고 저장 안 됨 |
| B4 | 댓글 등록 후 새로고침 / 빈 댓글 | 바로 보이고 새로고침 뒤에도 남음 / 오류 문구 |
| B5 | 제목이 `<script>alert(1)</script>`인 글 작성 | 알림창 없이 글자 그대로 보임 |
| B6 | `.env`에 키 없이 서버 실행 → AI 요약 | "요약 중…" 다음에 "GEMINI_API_KEY가 설정되지 않았습니다", 버튼 다시 눌림 |
| B7 | 키를 넣고 재시작 → 댓글 있는 seed 글에서 AI 요약 | `질문 요지:` · `댓글 흐름:` · `결론:` 세 줄 |

- 실제 Gemini 확인
	- G1 : `.venv/Scripts/python scripts/llm_smoke.py` → 종료 코드 0, 모델 이름과 비어 있지 않은 한국어 답이 출력된다.
	- G2 : 위 B7
	- 기록하는 것 : 날짜, 모델 이름, 결과 한 줄. 키는 기록하지도 커밋하지도 않는다.
- 자동 테스트는 계속 실제 Gemini를 부르지 않는다.

### 5.9 흐름 설명 (사용자용)

- `docs/flow/day1-2.md` : 브라우저 → API → DB, 요약 버튼 → llm.py → Gemini, 게시글 → 문서 → chunk 흐름을 그림 한 장과 짧은 설명으로
- 실행 방법(가상환경, `.env`, seed, 서버 실행, `llm_smoke.py`, `build_docs.py`)을 같이 적는다. README로 옮겨 쓸 수 있게 쓴다.
- 끝에 "확인 기록" 표를 둔다 (5.8.1의 B1~B7 · G1, 날짜 · 결과 칸은 비워 둔다).

### 5.10 Day 3 이후로 미룬 것 (12-11 Codex 리뷰 반영 때 사용자 승인)

- 제목 · 본문 길이 상한, 태그 개수 상한
- 요약 때 Gemini에 넘길 입력 길이 상한과 넘칠 때 고르는 방식 (Day 3 RAG context 길이와 함께 정한다)
- seed 전 DB 백업, 실행 중인 앱의 DB를 파일째 바꾸기
- JSONL 형식 검증 도구, 문서 모듈을 별도 패키지로 떼어 내기
- (12-11 독립 검증 뒤 사용자 승인으로 더함)
	- Gemini 시간 상한을 호출 전체 시간으로 걸기 : 지금 `HttpOptions.timeout`은 연결 · 읽기 단계마다 걸린다
	- seed 여유 : 글이 딱 30개다. 댓글은 글마다 최대 2개라 Day 5 댓글 흐름 요약 재료가 얇다
	- "논쟁" 태그가 답을 알려 준다 : Agent가 댓글을 읽지 않고 태그만 보고 판단해도 맞아 보일 수 있다. 운영자 보조 평가 때 태그를 빼고 확인한다

### 5.11 독립 검증 뒤 수정 (12-11 사용자 승인)

opus-critic 독립 검증에서 나온 지적 중 아래 여섯 가지를 고친다.

1. 테스트의 파일 경로는 `REPO_ROOT` 기준 절대 경로로 쓴다. 저장소 밖 폴더에서 `pytest <저장소>/tests`를 실행해도 결과가 같아야 한다.
2. `export_chunks`에 없는 DB 경로를 주면 DB 파일을 만들지 않고 `FileNotFoundError("DB 파일이 없습니다: <경로>")`를 올린다. `build_docs.py`는 이 문구를 출력하고 종료 코드 1로 끝낸다.
3. 스크립트의 상대 경로 인자(`seed.py --db`, `build_docs.py --db` · `--out`)는 실행 위치가 아니라 저장소 루트 기준으로 푼다 (5.7 DB 경로 규칙과 같게). `--out` 기본값은 저장소 루트 기준 `data/rag_docs.jsonl`이다.
4. `/api`(슬래시 없음)도 `/api/` 아래와 같게 JSON 오류를 준다.
5. `run.py`는 `debug=False`로 실행한다.
6. 화면 fetch 오류 문구는 한국어로 보여준다.
	- 서버에 닿지 못함 → "서버에 연결할 수 없습니다"
	- 응답이 JSON이 아니거나 `error`가 없음 → "서버 응답을 읽을 수 없습니다 (HTTP <상태 코드>)"

## 6. 구현자에게 맡기는 것

- CSS 모양, HTML 세부 구조, JS 파일 나누기
- Blueprint · 함수 안쪽 구조, 에러 처리 세부
- seed 글의 구체적인 내용 (5.7의 조건만 지키면 된다)
- `requirements.txt` 버전 고정 방식
