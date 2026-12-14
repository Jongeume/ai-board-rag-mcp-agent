# week16 · AI 게시판 도우미

크래프톤 정글 16주차 과제. 게시글과 댓글을 PostgreSQL에 저장하고, 게시판을 근거로 질문에 답하거나 새 글 초안을 점검한다. Flask, HTML/CSS/JavaScript, PostgreSQL + pgvector, Gemini, FastMCP, LangGraph를 사용한다.

## 로컬 실행

처음 받는 사람 기준 순서다. 명령은 저장소 루트의 PowerShell 기준이다 (macOS · Linux 는 `.venv/Scripts/python` 을 `.venv/bin/python` 으로 바꾼다). 필요한 것 : Python 3.13, Docker, Gemini API 키 ([aistudio.google.com](https://aistudio.google.com) 무료 발급).

### 1. PostgreSQL + pgvector 띄우기

```powershell
docker run -d --name board-pg -e POSTGRES_USER=board -e POSTGRES_PASSWORD=board -e POSTGRES_DB=board -p 5432:5432 pgvector/pgvector:0.8.1-pg17
```

- 게시판 테이블과 검색 색인(`chunks`)이 이 DB 하나에 들어간다. 다음부터는 `docker start board-pg` 로 다시 켠다.

### 2. 설정 (`.env`)

`.env.example` 을 `.env` 로 복사하고 두 값을 확인한다.

```text
GEMINI_API_KEY=<발급받은 키>
DATABASE_URL=postgresql://board:board@localhost:5432/board
```

- `DATABASE_URL` 하나가 게시판과 검색 색인의 주소다. 비워 두면 위 값이 기본값이다.

### 3. 의존성 설치와 스키마 생성

```powershell
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
.venv/Scripts/python -c "from app import create_app; create_app()"
```

- 마지막 줄은 앱을 한 번 만들어 테이블(`posts` · `comments` · `tags` · `post_tags` · `chunks` · `index_jobs`)과 `vector` 확장을 만든다. 이미 있으면 건드리지 않는다. 웹 서버를 처음 켤 때도 같은 일을 하므로 건너뛰어도 된다.

### 4. seed 글 30개 넣기와 색인 작업 등록

```powershell
.venv/Scripts/python scripts/seed.py --reset
.venv/Scripts/python scripts/build_index.py
```

- `--reset` 은 기존 글과 댓글을 지우고 테이블을 다시 만든다. 처음이면 빼도 된다 (이미 글이 있으면 멈추고 안내한다).
- 둘 다 임베딩을 하지 않는다. 색인 작업을 대기열(`index_jobs`)에 넣을 뿐이고, 실제 임베딩은 다음 단계의 워커가 한다.
- seed 는 글을 넣으면서 이미 글마다 작업을 등록하므로, 바로 뒤의 `build_index.py` 는 "0개 등록" 을 출력한다 (정상). `build_index.py` 는 작업이 없는 글을 등록할 때 · 임베딩 모델을 바꿨을 때 쓴다. 다시 실행하면 전체를 다시 색인한다 (글 수만큼 임베딩 호출).

### 5. 색인 워커 실행 (별도 터미널)

```powershell
.venv/Scripts/python scripts/worker.py
```

- 1초마다 대기열을 보고, 작업을 하나씩 잡아 그 글만 Gemini 로 임베딩해 `chunks` 를 바꾼다. 켜 둔 채로 두면 새 글 · 댓글이 자동으로 검색에 반영된다.
- 지금 처리할 수 있는 작업만 처리하고 끝내려면 `--drain`, 하나만 처리하려면 `--once`.
- 429 · 타임아웃 같은 일시 오류는 2 · 4 · 8 · 16 · 32초 간격으로 최대 5번 다시 시도한다. 키 없음 같은 영구 오류는 바로 실패로 기록한다.

### 6. 웹 서버 실행

```powershell
.venv/Scripts/python run.py
```

- 주소 `http://127.0.0.1:5000`. 글쓰기 화면(`/new`)의 **AI로 점검** 이 통합 시나리오다.
- ‘아직 색인 중인 글 N개’ 는 색인이 없거나 최근 변경이 아직 반영되지 않은 글 수다. 그중 대기 · 실행 중 작업이 없고 영구 실패한 작업이 있는 글은 ‘색인 실패 N개’ 로 따로 보인다. 댓글을 달거나 `build_index.py` 를 다시 돌리면 색인 중으로 돌아간다.
- PostgreSQL 이 꺼진 채로는 웹 서버가 켜지지 않는다 (시작할 때 스키마를 확인한다). 실행 중에 꺼지면 `/api/posts` 류 · `/api/rag/ask` 는 503 과 “데이터베이스에 연결할 수 없습니다” 안내를 돌려주고, `/api/agent/run` 은 200 에 tool 실패(`failures`)로 보고한다.

### 7. 테스트

```powershell
.venv/Scripts/python -m pip install ruff==0.17.7
.venv/Scripts/python -m ruff check .
.venv/Scripts/python -m pytest -m "not integration"   # 단위 : DB 없이
node --test tests/test_new_check.js                     # 화면 JS 단위
.venv/Scripts/python -m pytest                          # 전체 : 1번의 PostgreSQL 이 켜져 있어야 함
```

- 단위 묶음은 DB · Gemini 없이 돈다. Gemini 는 테스트 전체에서 `tests/fakes.py` 의 가짜로 대신하고, 실제 호출은 막혀 있다.
- 전체(통합 포함)는 `TEST_DATABASE_URL` (기본 `postgresql://board:board@localhost:5432/board_test`) 을 쓴다. `board_test` 가 없으면 첫 실행 때 만들고, 테스트마다 임시 스키마를 만들었다 지운다.
- `integration` 표시 : PostgreSQL 이 필요하거나 서브프로세스를 띄우는 테스트 (`pg_server` 고정물을 쓰면 자동으로 붙는다).

### 환경 변수

| 환경 변수 | 기본값과 용도 |
| --- | --- |
| `GEMINI_API_KEY` | 요약, 임베딩, 답변 생성, Agent의 LLM 단계에 사용 |
| `GEMINI_MODEL` | `gemini-3.1-flash-lite`, 요약 및 답변 모델 |
| `GEMINI_EMBED_MODEL` | `gemini-embedding-001`, 색인과 질의 임베딩 모델 (바꾸면 `build_index.py` 로 전체 재색인) |
| `DATABASE_URL` | `postgresql://board:board@localhost:5432/board`, 게시판과 검색 색인 DB |
| `RAG_MIN_SCORE` | `0.67`, RAG 근거와 초안 관련 글의 최소 점수 |
| `DUP_HIGH` / `DUP_MEDIUM` | `0.85` / `0.70`, 초안 중복 수준 문턱 |
| `TOOL_LOG_PATH` / `AGENT_LOG_PATH` | `data/logs/tool_calls.jsonl` / `data/logs/agent_runs.jsonl` |

### CI

| 워크플로 | 언제 | 하는 일 |
| --- | --- | --- |
| `quick-checks` | `dev` 대상 PR | ruff, 단위 테스트, `node --test` |
| `full-checks` | `main` 대상 PR · `main` push · PR 에 `full-checks` 라벨 · 수동 | PostgreSQL + pgvector 서비스 컨테이너에서 전체 테스트 |
| `smoke` | 수동 · PR 에 `real-smoke` 라벨 | 저장소 시크릿 `GEMINI_API_KEY` 로 seed 30개 색인 → `scripts/agent_smoke.py` 로 `check_draft` · `rag_qa` · `thread_summary` 1회씩 → 로그를 `smoke-logs` artifact 로 (로그에 키가 있으면 실패) |

실제 Gemini 스모크 실행법 :

1. 시크릿 등록 (한 번) — 값이 화면에 남지 않게 표준입력으로 넘긴다 : `gh secret set GEMINI_API_KEY --repo <owner>/<repo>` 를 실행하고 키를 붙여 넣는다.
2. 실행 — Actions 탭에서 `smoke` → Run workflow (기본 브랜치에 워크플로가 있어야 함), 또는 `gh workflow run smoke --ref <브랜치>`, 또는 PR 에 `real-smoke` 라벨을 붙인다 (라벨이 붙어 있는 동안은 push 할 때마다 다시 돌아 Gemini 할당량을 쓴다).
3. 결과 — 실행 페이지의 `smoke-logs` artifact (`summary.jsonl` 에 요청별 tool · 반복 · 빈 칸, `agent_runs.jsonl` · `tool_calls.jsonl` 에 단계 로그). 빈 칸이 있어도 요청 예외가 없으면 워크플로는 성공이다.

## 화면과 API

| 화면 | 기능 |
| --- | --- |
| `/` | 게시글 제목, 작성자, 태그, 작성일 |
| `/posts/<id>` | 게시글 본문, 댓글 작성, AI 댓글 요약 |
| `/new` | 게시글 작성, AI로 점검, 추천 제목·태그 적용 및 저장 |
| `/assistant` | 게시판 질문과 참고 글, Agent 분류·도구·단계·실패 표시 |

| 메서드와 경로 | 기능 |
| --- | --- |
| `GET /api/posts` | 게시글 목록 |
| `GET /api/posts/<id>` | 글과 댓글 상세 |
| `POST /api/posts` | 게시글 작성 |
| `POST /api/posts/<id>/comments` | 댓글 작성 |
| `POST /api/posts/<id>/summary` | 글과 댓글 요약 |
| `POST /api/rag/ask` | 게시판 근거로 답변 |
| `POST /api/agent/run` | 자연어 요청 또는 초안 점검 |

`/api/agent/run`의 `post_id` 필드는 누락 또는 `null`이거나 1 이상 9223372036854775807 이하의 정수여야 한다 (아니면 400). 초안 점검(`mode: "check"`)이 아니고 필드 값이 없으면 요청 본문의 `#N`·`N번 글`·`N번 게시글`·`제N번 글`에서 첫 유효한 글 번호를 쓰고, `#0`이나 범위 밖 큰 수는 건너뛴다 (예: `#0 #5` → 5). 유효한 번호가 없으면 글 번호 없이 Agent에 넘기고, 요청 유형과 대상 번호는 분류 단계가 정한다 (400 아님). 초안은 제목 200자, 본문 5,000자, 태그 20개와 태그당 50자까지 받는다.

PostgreSQL의 `posts`와 `comments`는 글 ID로 연결된다. `post_tags`가 `posts`와 `tags`의 다대다 관계를 기록한다. `seed/posts.json`의 글과 댓글은 로컬 DB 초기 데이터로 사용된다.

## RAG, MCP, Agent

- **RAG**는 제목·본문·태그·댓글을 검색 문서로 만든다. pgvector(HNSW)로 질문과 chunk의 코사인 유사도를 비교하고 글마다 가장 높은 점수의 chunk를 고른다. 문턱 이상 근거를 context에 담고 Gemini 답변과 출처 ID·제목을 표시한다. 근거가 없으면 근거 부족 문구를 반환한다.
- **MCP**는 `search_posts`(키워드·태그·기간 검색), `get_post`(본문·댓글 조회), `summarize_thread`(댓글 흐름 요약), `suggest_tags`(기존 태그 추천), `detect_duplicate`(초안 유사도)를 제공한다. 레지스트리가 입력을 검증하고, 호출의 성공 여부와 실패 시 오류 코드를 로그로 남긴다.
- **Agent**는 게시판 질문, 중복 확인, 글쓰기 보조, 댓글 요약 요청을 분류한다. LLM의 도구 선택과 그 호출 실행을 한 번의 반복으로 세며 최대 8회 반복한다. 도구 결과를 확인한 뒤 출력 칸이 비어 있으면 LLM에 알려 다시 도구를 고르게 한다. LLM의 선택이 실패하고 도구 호출 시도가 0회면 유형별 기본 도구를 한 번 부른다(`rag_qa`는 `rag_ask` 실패 시 `search_posts`까지). 이 호출의 출처는 `fallback`으로 표시한다. 같은 도구와 인자의 재호출을 막고 도구별 실행을 최대 3회로 제한한다. 채우지 못한 칸은 ‘확인하지 못함’으로 보고한다. 초안 점검은 중복 가능성, 관련 글, 새 글 또는 기존 글 댓글 제안, 개선 제목, 태그를 반환한다. 중복 점검 결과가 없으면 중복 판단과 제안 값은 `null`이다.

```powershell
.venv/Scripts/python scripts/mcp_demo.py
.venv/Scripts/python scripts/agent_graph.py
.venv/Scripts/python -m pytest -q
```

[Day 1~2 게시판 흐름](docs/flow/day1-2.md) · [Day 3~5 AI 처리 흐름과 실행 기록](docs/flow/day3-5.md)

## 테스트 질문과 실행 결과

12월 12일, seed 글 30개를 색인한 DB에서 `.env`의 `GEMINI_MODEL=gemini-3.5-flash-lite`로 확인했다 (기본값 `gemini-3.1-flash-lite`가 아님). 첫째와 넷째 질문은 Orca 브라우저의 AI 도우미에서, 나머지는 `POST /api/rag/ask`에서 실행했다.

| 질문 | 답변 요지 | 화면 또는 API의 첫 출처 |
| --- | --- | --- |
| 프로세스와 스레드의 문맥 교환 비용은 왜 다른가요? | 프로세스 전환은 주소 공간도 바꾸므로 페이지 테이블과 주소 변환 캐시 상태에 영향을 준다. | #1 프로세스와 스레드의 문맥 교환 비용은 왜 다른가요? (0.836) |
| 통합 테스트에서 임시 DB를 어디서 만들면 좋을까요? | 테스트별 임시 파일을 fixture에서 만들고 앱 설정에 DB 경로를 넘긴다. | #2 통합 테스트에서 임시 DB를 어디서 만들면 좋을까요? (0.804) |
| 다익스트라에서 큐에 남은 오래된 거리를 건너뛰는 이유는 무엇인가요? | 오래된 거리로 다시 탐색해도 더 짧은 후보가 생기지 않아 같은 간선 순회를 줄일 수 있다. | #3 다익스트라에서 큐에 남은 오래된 거리를 건너뛰는 이유 (0.811) |
| 오늘 점심 메뉴 | 근거가 부족합니다. 관련 게시글을 찾지 못했습니다. | 없음 |
| 베란다에서 바질을 키울 때 물을 얼마나 줘야 하나요? | 근거가 부족합니다. 관련 게시글을 찾지 못했습니다. | 없음 |

## 통합 시나리오

Orca 브라우저에서 과제의 프로세스·스레드 문맥 교환 질문을 입력하고 **AI로 점검**을 눌렀다 (12월 12일 시연). 1번 글이 유사도 0.848로 1위였고 댓글 2개가 표시됐다. 중복 가능성은 `medium`이었고 새 글 작성이 제안됐다. 화면의 도구 목록에는 `detect_duplicate`, `suggest_tags`, `get_post`가 표시됐다.

개선 제목 “프로세스와 스레드의 문맥 교환(Context Switching) 비용 차이가 헷갈립니다”와 추천 태그 “스레드, 운영체제, 프로세스, 게시판, 성능 측정”을 폼에 적용했다. 저장한 뒤 시연용 DB의 `/posts/31`에서 제목과 과제 예시 본문을 확인했다.

12월 14일 최종 수정 뒤 실제 키로 다시 확인했다 (`.ai/runs/final-verify/browser-demo.md`). `dbb4c33`과 `0a36c6c` 두 시연 모두 `medium` 0.848, #1 댓글 2개, 새 글 작성 제안, 도구 `detect_duplicate`·`suggest_tags`·`get_post`, 실패 없음이었다. 개선 제목은 각각 “프로세스와 스레드의 문맥 교환 비용 차이가 헷갈립니다”(새 시연 DB `/posts/31`)와 “프로세스와 스레드의 문맥 교환 비용 차이가 궁금합니다”(`/posts/32`)였다. 최종 코드(`05947b1`)에서도 같은 결과(개선 제목 “…궁금합니다”, `/posts/33`)를 확인했다.

## 배운 점과 한계

- 검색 점수와 답변 품질은 함께 확인해야 한다. 높은 유사도는 관련 글을 고르는 신호이며, 답변 출처는 실제 context에 넣은 글에서 조립해야 화면의 링크와 근거가 일치한다.
- Agent는 MCP 도구 결과 뒤에 빈 출력 칸, 최근 실패 이유, 남은 반복 횟수를 담은 알림을 넣어 LLM이 다음 도구를 선택할 때 참고하게 한다.
- LLM이 도구 호출 없이 끝내려 할 때 채울 수 있는 빈 칸이 남아 있으면 Agent가 한 번 더 알린다. 칸을 채울 도구가 모두 막히면 알림에서 그 칸을 빼고 실패 이유를 남긴다.
- 선택 항목인 `create_post_draft` 도구와 운영자 보조·주간 리포트 요청 유형은 구현하지 않았다. 남은 한계는 [구현 문서의 알려진 한계](docs/impl/overview.md#알려진-한계)에 정리했다.
- 글 · 댓글을 저장하면 색인 작업이 등록되고 워커가 바뀐 글만 다시 색인한다. 이후에는 더 다양한 예시로 유사도 문턱을 재평가할 수 있다.
- Gemini의 응답 속도, 할당량, 분류 결과에 따라 실행이 달라질 수 있다. 로컬 회귀 테스트는 가짜 모델로 오류 경로를 재현하고, 실서비스 품질은 실제 키로 측정한다.

## 팀 과제 저장소 안내 (fork 원본 README)

이 저장소는 [pretty-apple/ai-board-rag-mcp-agent](https://github.com/pretty-apple/ai-board-rag-mcp-agent) 의 fork 다. 아래는 원본 README 에만 있던 내용이다.

게시글을 근거로 답하는 AI 게시판 도우미 (RAG · MCP · Agent 실습)

크래프톤 정글 13기 팀 **pretty-apple**의 1주 과제 레포입니다. 작은 게시판 웹앱 위에 RAG, MCP, Agent를 붙여서
게시글 데이터가 AI 검색, 도구 호출, 에이전트 판단에 어떻게 쓰이는지 직접 구현해 봅니다. 개인 프로젝트이고, 팀원마다 자기 버전을 만듭니다.

- 일정 관리: [GitHub Projects 보드](https://github.com/orgs/pretty-apple/projects/1)

### 참여 방법

1. 이 레포를 **Fork** 합니다 (오른쪽 위 Fork 버튼).
2. 내 포크에서 자유롭게 작업합니다.
3. 제출할 때는 이 레포에 **내 이름 브랜치**로 Pull Request를 보냅니다.
   - 브랜치 이름: 영문 이름 (예: `minseong`)
   - `main`에는 직접 올리지 않습니다.

### 필수 구현

| 영역 | 내용 |
|---|---|
| 게시판 | 목록 · 상세(댓글, AI 요약 버튼) · 작성 · AI 도우미 화면, seed 글 30개 이상 |
| API | `GET/POST /api/posts`, `GET /api/posts/<id>`, `POST /api/posts/<id>/comments`, `POST /api/rag/ask`, `POST /api/agent/run` |
| RAG | 글 → 문서 · chunk · embedding · top-k 검색 · 출처 표시 · 근거 부족 시 그렇다고 답하기 |
| MCP | tool 3개 이상, 입력값 검증 · 오류 응답 · 호출 로그 |
| Agent | 요청 유형 분류(4가지 이상) · 최대 반복 · 같은 tool 무한 반복 방지 · 실패 이유 반영 · 사용한 tool 목록 · 실행 로그 |
| 통합 시나리오 | 글쓰기 화면 "AI로 점검" → 중복 판단, 관련 글, 개선 제목, 추천 태그, 사용한 tool |

### 일정

| 날짜 | 목표 |
|---|---|
| Day 1 | 게시판 웹앱 기본 구현 (목록, 상세, 작성, 댓글) |
| Day 2 | LLM API 연결, 게시글을 RAG 문서로 변환 |
| Day 3 | RAG 질의응답 (출처 있는 답변) |
| Day 4 | MCP tool 3개 이상 |
| Day 5 | Agent와 통합 시나리오 |

### 팀원 결과물

| 팀원 | 브랜치 | 한 줄 소개 |
|---|---|---|
| 김민성 | `minseong` | 내 학습 글을 근거로 답하는 AI 프로필 사이트 |
