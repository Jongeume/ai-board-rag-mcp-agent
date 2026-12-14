# W16 AI 게시판 도우미 — RAG · MCP · Agent 설계 (남은 기능 전부)

- 날짜 : 2026-12-12
- 요구사항 원본 : `D:/ObsidianVaults/크래프톤정글/주차 학습/16주차/W16 과제요구사항.md` 7~10절
- 앞 설계 : `docs/superpowers/specs/2026-12-11-board-day1-2-design.md` (게시판 · Gemini · chunk)
- 범위 : Day 별로 나누지 않고 남은 기능(RAG 질의응답 · MCP tool · Agent · "AI로 점검")을 한 번에 구현한다 (사용자 결정, 12-12). 마감 12-14.
- 구현 계획 : `docs/superpowers/plans/2026-12-12-rag-mcp-agent.md`

---

## 0. 승인 필요 (사용자)

계획은 아래 **추천안** 기준으로 썼다. 다른 안을 고르면 표시한 Task 만 바뀐다.

| # | 질문 | 추천안 | 대안 | 이유 |
|---|---|---|---|---|
| Q1 | 임베딩 모델 · 저장 방식 | Gemini `gemini-embedding-001` (768차원) + `data/rag_index.json` 파일 하나에 벡터 저장, 순수 Python 코사인 유사도 | (a) 로컬 sentence-transformers (b) Chroma · FAISS | 키 · SDK 가 이미 있고 글이 30개(chunk 수십 개)라 벡터 DB 없이 충분하다. 검색 코드가 눈에 보여 흐름 이해에 좋다. 바꾸면 Task 1 · 2 만 바뀐다 |
| Q2 | LLM 제공자 | 지금 쓰는 Gemini `gemini-3.1-flash-lite` 그대로 (답변 · 제목 개선) | Groq 등 다른 무료 API | 추가 설정 0. Agent 1회당 LLM 호출을 1~2번으로 묶어 무료 한도 안에 둔다 |
| Q3 | MCP 를 실제 MCP SDK 서버로 할지 | 둘 다 : tool 본체는 순수 Python 레지스트리(검증 · 오류 · 로그), 그 위에 공식 `mcp` SDK stdio 서버를 얇게 씌우고 스크립트가 진짜 MCP 클라이언트로 호출 | 레지스트리만 (MCP 프로토콜 없이 함수 호출) | 과제 이름이 MCP 라 프로토콜을 한 번은 거쳐 보는 게 학습 가치가 크다. 서버 층은 Task 7 하나라, 막히면 빼도 나머지가 돈다 |
| Q4 | Agent 루프 방식 | 범용 루프(최대 반복 · 같은 호출 차단 · 실패 기록 · 로그) + **규칙 기반 결정자**(요청 유형별로 다음 tool 을 고름). LLM 은 마지막 답변 작성에만 | LLM 이 매 단계 다음 tool 을 JSON 으로 고르는 ReAct 결정자 | 마감이 짧고 시연이 매번 같아야 한다. 테스트도 가짜 없이 결정적이다. 결정자는 갈아 끼우는 구조라 ReAct 는 나중에 붙일 수 있다 (6절) |
| Q5 | 구현할 tool 과 요청 유형 | tool 5개 `search_posts` · `get_post` · `summarize_thread` · `suggest_tags` · `detect_duplicate` (+ Agent 전용 `rag_ask`). 요청 유형 4개 + 통합 1개 : 게시판 질문 답변 · 중복 글 확인 · 글쓰기 보조 · 댓글 요약 + `check_draft`("AI로 점검") | `create_post_draft` 추가, 운영자 보조 · 주간 리포트 추가 | 통합 시나리오에 필요한 것만 고른 최소 집합이다. 개선 제목은 Agent 마지막 LLM 호출이 만든다 |

### 0.1 검토 뒤 승인 필요 (12-12 opus-critic 검토에서 나온 핵심 설계 지적, 반영하지 않음)

| # | 지적 | 지금 설계 | 검토할 대안 |
|---|---|---|---|
| Q4+ | 규칙 결정자는 사실상 순서 고정 파이프라인이라, 최대 반복 · 반복 차단이 가짜 결정자 테스트에서만 작동하고 "tool 선택" 을 보여 주기 약하다 | 규칙 결정자만 | 시연용으로 한 유형(`rag_qa`)만 LLM 이 다음 tool 을 고르는 결정자를 붙인다 (6절 구조로 가능, Task 하나 추가) |
| Q1+ | 중복 탐지는 대칭 비교라 질의(`RETRIEVAL_QUERY`)와 색인(`RETRIEVAL_DOCUMENT`) 비대칭 때문에 같은 글도 0.85 에 못 미칠 수 있다 (확인 안 됨) | 초안을 `query` 로 임베딩, Task 12 에서 실측 | 중복 탐지용으로 `SEMANTIC_SIMILARITY` 색인을 따로 두거나 초안을 `document` 로 임베딩 |
| Q5+ | 키워드 분류는 오분류가 남는다 | 규칙 분류 (5.1 순서 다듬음) + 화면의 대상 글 번호 · 초안 칸 | 분류만 LLM 1회로 하고 규칙은 대체 경로 (Agent 1회당 LLM 호출 +1) |

### 0.2 결정 (12-12 주인 승인) — 1차 구현은 "현업안"

위 Q1 · Q3 · Q4 · Q5+ 의 추천안을 아래로 바꾼다. Q2 · Q5(tool 5개 · 유형 4개 + "AI로 점검")는 그대로. 0.1 의 Q1+ 는 그대로 Task 12 실측.

| # | 결정 | 바뀐 절 · Task |
|---|---|---|
| Q1 | 검색 저장소 : **Chroma 벡터 DB** (`chromadb==1.5.9`, 로컬 영구 저장 `PersistentClient`, 코사인). 임베딩은 Gemini `gemini-embedding-001` 유지 (Chroma 기본 임베딩 함수는 쓰지 않는다 — `embedding_function=None` 으로 벡터를 직접 넣는다) | 3.2 · Task 2 · 3 · 6 |
| Q2 | 답변 LLM : Gemini flash-lite 유지 (Agent 는 `langchain-google-genai` 의 `ChatGoogleGenerativeAI` 로 같은 모델을 부르고, tool 선택은 Gemini 함수 호출) | 5 · Task 8~10 |
| Q3 | MCP : 공식 `mcp` SDK **고수준 서버 `FastMCP`** (데코레이터로 tool 정의) + 입력 검증은 **pydantic 모델(strict · 모르는 필드 금지)**. Agent · 데모는 **MCP 클라이언트로** tool 을 부른다. 오류 응답 형식 · 호출 로그는 유지 | 4 · Task 5 · 7 |
| Q4 | Agent : **LangGraph `StateGraph`** 를 노드로 직접 그린다 (`create_react_agent` 같은 미리 만든 에이전트는 쓰지 않는다). LLM 이 tool calling 으로 다음 tool 을 고르고, 가드레일(상태의 step 수 상한 · 같은 호출 차단 · tool 별 상한 · 실패 이유 · 사용 tool · JSONL 로그)은 노드 · 상태로 구현. MCP tool 은 `langchain-mcp-adapters` 로 붙인다 | 5 · Task 8~10 |
| Q5+ | 요청 유형 분류 : **LLM 라우터 노드 1회 (구조화 출력)**, 실패하면 키워드 규칙으로 대체 | 5.1 · Task 8 |

- 테스트는 외부 API 없이 결정적으로 돈다 : 가짜 채팅 모델(정해진 tool 호출 · 라우터 결과를 순서대로 돌려줌) + 가짜 임베딩 + `tmp_path` 의 Chroma.
- 의존성 고정 (12-12 설치 · 직접 확인) : `chromadb==1.5.9`, `langgraph==1.3.3`, `langchain-core==1.9.4`, `langchain-google-genai==4.6.0`, `langchain-mcp-adapters==0.3.2`, **`mcp==1.30.0`**
	- `langchain-mcp-adapters 0.3.2` (최신) 가 `mcp<2` 를 요구해 계획 Task 0 의 mcp 2.3.0 을 1.30.0 으로 내렸다. 1.x 의 고수준 서버는 `mcp.server.fastmcp.FastMCP` 다 (2.x 의 `MCPServer` 에 해당).
	- `FastMCP` 자체 검증은 느슨하다 (`"1"` · `True` 를 정수로 받아 주고 모르는 필드를 버린다, 오류는 일반 문장 — 직접 실행해 확인). 그래서 tool 정의(이름 · 설명 · 입력 스키마)는 데코레이터로 하고, **호출은 `FastMCP.call_tool` 을 덮어써 레지스트리로 보낸다** — 검증 · 오류 JSON · 로그가 한 길로 간다 (직접 실행해 확인, 4.3).

---

## 1. 의도와 목표

- 앞에서 만든 chunk(`app/rag/documents.py`)와 Gemini 감싸기(`app/llm.py`)를 그대로 다시 쓴다. 게시판 코드(`repo.py` · `posts.py`)는 고치지 않는다.
- 목표 (끝날 때 확인할 것)
	- AI 도우미 화면에서 질문하면 출처(게시글 ID · 제목)가 붙은 답이 나오고, 관련 글이 없으면 "근거가 부족합니다" 가 나온다.
	- tool 5개를 테스트 · 스크립트 · Agent 로 부를 수 있고, 잘못된 입력에 오류 응답, 호출마다 로그가 남는다.
	- Agent 가 요청 유형 4가지를 처리하고, 응답에 사용한 tool 목록과 실행 단계가 있으며 로그 파일이 남는다.
	- 글쓰기 화면의 **AI로 점검** 버튼이 중복 가능성 · 관련 글 · 새 글/댓글 제안 · 개선 제목 · 추천 태그 · 사용 tool 을 보여준다.
- 비목표 : 운영자 보조 · 주간 리포트, 새 글 저장 시 색인 자동 갱신, 실제 Claude Desktop 연결, 스트리밍, LangGraph 체크포인트 · 사람 승인 단계
- 실패 조건 : 테스트가 실제 Gemini(생성 · 임베딩)를 호출한다 / 출처를 LLM 출력에서 파싱해 틀린 ID 가 나올 수 있다 / Agent 가 상한 없이 돈다

## 2. 요구사항 대응표

| 절 | 요구사항 | 충족 위치 (설계 절 · 계획 Task) |
|---|---|---|
| 7 | 제목 · 본문 · 태그 · 댓글을 RAG 문서로 | 기존 `post_to_document` 재사용 (Day 2 완료) |
| 7 | 긴 본문 chunk 분할 | 기존 `chunk_text` · `build_chunks` 재사용 (Day 2 완료) |
| 7 | 각 chunk embedding | 3.1 `embed_texts` · 3.2 `build_index` — Task 1 · 2 |
| 7 | 질문 embedding 과 비교해 top-k | 3.2 Chroma `search` (코사인, 글 단위 중복 제거) — Task 2 |
| 7 | 검색 글을 context 로 LLM 답변 | 3.3 `answer_question` — Task 3 |
| 7 | 답변에 참고 게시글 ID · 제목 | 3.3 `sources` 는 context 에 실제로 넣은 검색 결과에서 만든다 (LLM 출력 파싱 안 함) — Task 3 |
| 7 | 근거 부족이면 "근거가 부족하다" | 3.3 점수 문턱 미달이면 LLM 부르지 않고 고정 문구, 프롬프트에도 지시 — Task 3 |
| 7 | 브라우저 AI 도우미 화면 | 3.5 `/assistant` 질문 · 답변 · 참고 글 목록 — Task 4 |
| 8 | tool 최소 3개 | 4.2 tool 5개 — Task 5 · 6 |
| 8 | 입력값 검증 | 4.1 스키마 검증 (필수 · 타입 · 범위 · 모르는 필드) — Task 5 |
| 8 | 오류 응답 | 4.1 `{"ok": false, "error": {"code", "message"}}` — Task 5 · 6 |
| 8 | 호출 로그 | 4.1 `data/logs/tool_calls.jsonl` — Task 5 |
| 8 | 테스트 · 스크립트 · Agent 로 확인 | pytest (Task 5 · 6), MCP 서버 + `scripts/mcp_demo.py` (Task 7), Agent (Task 10) |
| 9 | 요청 유형 분류 | 5.1 `classify` 노드 (LLM 라우터 + 규칙 대체) — Task 8 |
| 9 | RAG 또는 MCP tool 1회 이상 | 5.3 모든 유형이 tool 을 1개 이상 부른다 (`thread_summary` 번호 없음도 `search_posts` 로 후보를 찾는다) — Task 10 |
| 9 | 최대 반복 횟수 | 5.2 상태의 step 수 `max_steps=6` + `recursion_limit` (그래프 안전망) — Task 9 |
| 9 | 같은 tool 무한 반복 방지 | 5.2 `run_tools` 노드가 같은 (tool, 인자) 재호출 차단 + tool 별 3회 상한 — Task 9 |
| 9 | 실패 이유를 최종 답변에 | 5.2 `failures` → 5.4 답변에 "실패한 단계" 줄 — Task 9 · 10 |
| 9 | 사용 tool 목록 | 5.2 `tools_used` — Task 9 · 11 |
| 9 | 실행 로그 저장 | 5.2 `data/logs/agent_runs.jsonl` — Task 9 |
| 9 | 요청 유형 4가지 | 5.1 · 5.3 질문 답변 · 중복 확인 · 글쓰기 보조 · 댓글 요약 — Task 8 · 10 |
| 10 | 중복 가능성 판단 | 5.3 `check_draft` → `detect_duplicate` level — Task 10 · 11 |
| 10 | 관련 게시글 목록 | `detect_duplicate` 후보 + `get_post` 상세 — Task 10 · 11 |
| 10 | 새 글 / 기존 글 댓글 제안 | 5.3 규칙 (level high → 댓글) — Task 10 |
| 10 | 개선된 제목 | 5.4 마지막 LLM 호출 (실패 시 대체 제목 + 실패 이유) — Task 10 |
| 10 | 추천 태그 | `suggest_tags` — Task 6 · 10 |
| 10 | 사용한 tool 목록 | 화면 표시 — Task 11 |

## 3. RAG

### 3.1 임베딩 (`app/rag/embeddings.py`)

- `embed_texts(texts: list[str], task: "document" | "query") -> list[list[float]]`
	- Gemini `embed_content`, 모델 `GEMINI_EMBED_MODEL`(빈 값이면 `gemini-embedding-001`), `output_dimensionality=768`, task_type `RETRIEVAL_DOCUMENT` / `RETRIEVAL_QUERY`
	- 한 번에 최대 100개씩 나눠 부른다. 결과는 L2 정규화해서 돌려준다 (768차원은 정규화가 안 돼 있다).
	- 실제 호출은 `_call_embed(texts, task_type, api_key, model)` 한 곳. 테스트는 `conftest.py` 에서 이것을 막는다 (`_call_gemini` 와 같은 방식).
	- 오류는 `llm.LLMError` 로 바꾼다 (키 없음 · 429 · 시간 초과 문구는 `llm._classify_error` 재사용). 개수가 입력과 다르면 오류.
	- 임베딩 전에 텍스트마다 앞 2000자만 쓴다 (모델 입력 한도 보호, `MAX_EMBED_CHARS`).
- 테스트용 가짜 : `tests/fakes.py` (12-12 opus-critic 검토 반영 — 글자 bigram 해시 64칸은 seed 글끼리 점수 차가 0.001~0.02 라 순위 테스트가 불안정했다)
	- `fake_embed(texts, task)` : 고정 키워드 사전 `FAKE_VOCAB`(20개 안팎, 예 `프로세스` `스레드` `문맥` `교환` `RAG` `청크` `TCP` `DNS` `BFS` ...) 1칸 = 1단어 등장 횟수, 사전 밖 글자는 마지막 칸 하나에 약하게, 정규화.
	- `SAMPLE_POSTS` : 주제가 확실히 다른 손수 만든 글 4~5개 (문맥 교환 · RAG chunk · TCP · BFS · 회고). 순위 · 문턱 테스트는 seed 가 아니라 이것으로 하고, 기대 순위와 점수 범위를 숫자로 적는다.

### 3.2 색인 · 검색 (`app/rag/store.py`, `scripts/build_index.py`) — Chroma (0.2 Q1)

- 저장 : Chroma `PersistentClient(path=RAG_INDEX_PATH, settings=Settings(anonymized_telemetry=False))`, 컬렉션 `posts`, `metadata={"hnsw:space": "cosine", "embed_model": ..., "dim": 768, "built_at": ...}`, `embedding_function=None` (벡터를 직접 넣는다).
	- 경로 : 앱 설정 · 환경 변수 `RAG_INDEX_PATH` (기본 **`data/chroma`** 폴더, 상대 경로는 `resolve_repo_path`). `data/` 는 이미 `.gitignore`.
	- 같은 경로의 클라이언트는 모듈 안 사전에 하나만 만들어 다시 쓴다 (`_client(path)`).
- `build_index(posts, embed, path) -> {"posts": n, "chunks": m, "model", "dim"}` : `build_chunks(posts)` → `embed(texts, "document")` → 기존 `posts` 컬렉션을 지우고 새로 만든 뒤 `add(ids=chunk_id, embeddings, documents=text, metadatas={post_id, title, tags(list), chunk_index})`. 글이 없으면 빈 컬렉션.
- `search(path, query_vector, k=5) -> list[hit]` : `query(query_embeddings=[v], n_results=min(k*4, count), include=["documents","metadatas","distances"])`, **score = 1 - distance** (코사인 유사도), 같은 글의 chunk 는 가장 높은 점수 하나만 남겨 **글 단위 top-k**, 점수 내림차순. hit = `{post_id, title, tags, score, chunk_id, text}`. 빈 컬렉션 → `[]`.
- 오류
	- 폴더나 컬렉션이 없으면 `IndexMissingError("검색 색인이 없습니다. scripts/build_index.py 를 먼저 실행하세요")` — 없는 폴더에 Chroma 가 새 DB 를 만들지 않도록 `search` 는 폴더 존재부터 확인한다.
	- 컬렉션 `dim` 과 질의 벡터 길이가 다르거나 Chroma 가 차원 오류를 내면 `IndexMismatchError("검색 색인이 현재 임베딩 설정과 맞지 않습니다. scripts/build_index.py 로 다시 만드세요")`. API 503, tool `upstream_error`.
- `scripts/build_index.py [--db 경로] [--out 폴더]` : 글 수 · chunk 수 · 모델 출력. 새 글은 이 스크립트를 다시 돌려야 검색된다 (README 에 적는다).
	- 테스트용 시험 스위치(환경 변수)는 두지 않는다. 스크립트는 `main(argv, embed=None)` 를 두고, 테스트는 가짜 `embed` 를 넘겨 `main` 을 직접 부른다.
- 테스트는 `tmp_path` 아래 폴더로 `PersistentClient` 를 쓴다 (`EphemeralClient` 는 한 프로세스 안에서 상태를 공유해 테스트끼리 섞일 수 있다).

### 3.3 질의응답 (`app/rag/ask.py`)

- `answer_question(question, index_path, embed, generate, k=5, min_score=MIN_SCORE) -> {"answer", "sources", "insufficient"}`
	1. 질문 임베딩 → `store.search(index_path, ...)` → `score >= min_score` 인 hit 만 남긴다.
	2. 남은 게 없으면 LLM 을 부르지 않고 `answer = INSUFFICIENT_ANSWER` ("근거가 부족합니다. 관련 게시글을 찾지 못했습니다."), `insufficient: true`, `sources: []`.
	3. 있으면 context = `[글 #ID] 제목\n chunk 본문` 묶음 (총 4000자 상한, 점수 순으로 넣다가 넘치면 그 hit 부터 뺀다). 프롬프트 : context 안에서만 답하고, 문장 끝에 `(글 #ID)` 를 달고, context 로 답할 수 없으면 정확히 `근거가 부족합니다` 로 시작하라.
	4. LLM 답이 `근거가 부족합니다` 로 시작하면 `insufficient: true`.
	- `sources` 는 **context 에 실제로 들어간** hit 에서 만든다 : `[{post_id, title, score}]` (score 소수 3자리).
- `MIN_SCORE` 기본 0.55, 환경 변수 `RAG_MIN_SCORE` 로 바꿀 수 있다. **실제 임베딩으로 값을 한 번 맞춰야 한다** (Task 12 수동 확인).

### 3.4 API (`app/ai_api.py`, Blueprint `/api`)

- `POST /api/rag/ask` `{"question": str, "k"?: 1~10}` → 200 `{answer, sources, insufficient}`
	- 400 : JSON 아님 · 질문 비었음 · 500자 넘음 · k 범위 밖
	- 503 : 색인 없음 (`IndexMissingError` 문구) · 색인 불일치 (`IndexMismatchError` 문구) · `LLMError` 문구
- 앱에서 쓰는 임베딩 · 생성 함수는 모듈 속성(`embeddings.embed_texts`, `llm.generate`)으로 부른다 → 테스트가 monkeypatch 로 가짜를 넣는다.

### 3.5 AI 도우미 화면 (`/assistant`, `static/assistant.html` · `static/js/assistant.js`)

- 질문 입력창, 버튼 두 개 : **게시판에 질문**(RAG) · **Agent 에게 맡기기**(5절)
- Agent 용 선택 입력칸 두 개 : **대상 글 번호**(댓글 요약용) · **초안**(중복 확인 · 글쓰기 보조용). 과제 예시 "이 게시글 댓글 흐름을 정리해줘" · "제목과 태그를 추천해줘" 는 문장만으로 대상이 없어서 이 칸으로 넘긴다.
- 답변 영역, 참고 게시글 목록 (`#ID 제목` → `/posts/ID` 링크, 점수), 근거 부족이면 회색 안내
- Agent 결과일 때 : 요청 유형, 사용한 tool 목록, 실패한 단계, 단계 목록(접기)
- 모든 페이지 nav 에 "AI 도우미" 링크. 사용자 데이터는 `textContent` 로만 넣는다 (기존 규칙).

## 4. MCP tool (0.2 Q3)

### 4.1 레지스트리 (`app/mcp/registry.py`)

- `ToolSpec(name, description, model, handler)` — `model` 은 tool 마다 pydantic 입력 모델 (`ConfigDict(extra="forbid", strict=True)`, 범위 · 길이는 `Field(ge, le, max_length)`). **입력 검증 규칙의 원본은 이 모델 하나**다.
	- strict 이므로 `post_id: "1"` · `True` 는 정수가 아니다 (직접 확인). 날짜 `since` · `until` 은 `YYYY-MM-DD` 문자열을 validator 로 확인.
	- MCP 에 보이는 입력 스키마의 기준은 `model.model_json_schema()`.
- `call_tool(name, args, ctx, caller="test") -> dict`
	- 성공 `{"ok": true, "result": ...}`, 실패 `{"ok": false, "error": {"code", "message"}}`
	- code : `unknown_tool` · `invalid_input`(pydantic `ValidationError` → `"필드: 이유"` 를 `; ` 로 이은 message, 필드 이름 포함) · `not_found` · `upstream_error`(LLM · 임베딩 · 색인 없음 · 색인 불일치) · `internal_error`(그 밖의 예외, 문구는 일반화)
	- 예외를 밖으로 던지지 않는다. args 가 dict 가 아니어도 `invalid_input`.
	- 호출마다 로그 한 줄 : `{ts, caller, tool, args(문자열 200자로 자름), ok, error_code, duration_ms}` → `ctx.tool_log_path` (기본 `data/logs/tool_calls.jsonl`, 앱 설정 `TOOL_LOG_PATH`)
- `list_tools() -> [{name, description, input_schema}]`
- `ToolContext(db_path, index_path, tool_log_path, embed, generate, min_score, dup_high, dup_medium)` : tool 이 DB · 색인 · AI · 문턱에 닿는 유일한 길. 테스트는 tmp 경로와 가짜 함수로 만든다.
	- 만드는 곳 두 개 : `context_from_app(app)` (Flask 설정) · `context_from_env()` (환경 변수, Flask 없는 MCP 서버 프로세스용). 둘 다 빈 값이면 같은 기본값.

### 4.2 tool 5개 (`app/mcp/tools.py`)

| Tool | 입력 | 결과 | 쓰는 것 |
|---|---|---|---|
| `search_posts` | `keyword?` (≤100자), `tag?`, `since?` · `until?` (YYYY-MM-DD), `limit?` 1~20 (기본 10). 넷 중 하나 이상 필요 | `[{id, title, author, tags, created_at}]` 최신순 | `repo.list_posts_full` + 제목 · 본문 부분 일치 (대소문자 무시). 기간은 `created_at[:10]` 과 비교해 양 끝 날짜 포함 |
| `get_post` | `post_id` ≥1 | 글 + 댓글 전체 | `repo.get_post`, 없으면 `not_found` |
| `summarize_thread` | `post_id` | `{post_id, title, summary}` | 기존 `summary.build_summary_prompt` + `ctx.generate` (`summarize_post` 는 `llm.generate` 를 직접 불러 ctx 를 우회하므로 쓰지 않는다) |
| `suggest_tags` | `title?` (빈 문자열 허용), `body` (≤5000자), `limit?` 1~10 (기본 5) | `{tags: [..]}` | LLM 없이 : Chroma 검색 상위 글들의 태그를 점수 가중 합산 + 기존 태그 이름이 제목 · 본문에 나오면 가산. 기존 태그 사전 안에서만 고른다 |
| `detect_duplicate` | `title?`, `body` (≤5000자), `k?` 1~10 (기본 5) | `{level: high/medium/low, top_score, candidates: [{post_id, title, score}]}` | Chroma 검색 (초안은 `query` task 로 임베딩, 0.1 Q1+ 참고). level : top ≥ `ctx.dup_high`(0.85) high, ≥ `ctx.dup_medium`(0.70) medium. 문턱은 환경 변수로 조절, Task 12 에서 실제 값 확인 |

### 4.3 MCP 서버 · 클라이언트 (`app/mcp/server.py`, `app/mcp/client.py`, `scripts/mcp_server.py`, `scripts/mcp_demo.py`)

- 서버 : `mcp==1.30.0` 의 고수준 `mcp.server.fastmcp.FastMCP` 를 상속한 `BoardMCP`. `build_server(ctx, caller="mcp") -> BoardMCP`
	- tool 5개를 **`@server.tool(name=, description=)` 데코레이터**로 정의한다. 함수 서명은 4.2 입력을 타입 · `Annotated[..., Field(...)]` 로 적어 클라이언트가 보는 입력 스키마가 된다. 함수 본문은 `call_tool(name, 인자, ctx, caller)` 를 부른다.
	- `BoardMCP.call_tool(name, arguments)` 를 **덮어써** 인자를 그대로 레지스트리 `call_tool(..., caller=caller)` 로 보낸다 → FastMCP 의 느슨한 검증(문자열 → 정수 변환, 모르는 필드 버림)을 건너뛰고 레지스트리의 strict 검증 · 오류 JSON · 로그가 적용된다. 반환은 `CallToolResult(content=[TextContent(type="text", text=json.dumps(결과, ensure_ascii=False))], isError=not 결과["ok"])`.
	- 서명과 pydantic 모델이 어긋나지 않게 테스트한다 : 서버가 내놓는 각 tool 입력 스키마의 `properties` 이름 · `required` 가 레지스트리 모델 스키마와 같다.
- 클라이언트 (앱 안) : `open_session(ctx, caller)` 비동기 컨텍스트 매니저 — `mcp.shared.memory.create_connected_server_and_client_session(build_server(ctx, caller)._mcp_server)` 로 **같은 프로세스 안 메모리 연결**의 MCP `ClientSession`. Agent 는 이 세션을 `langchain_mcp_adapters.tools.load_mcp_tools(session)` 에 넘겨 LangChain tool 로 받는다 (MCP 프로토콜을 실제로 거친다, 서브프로세스는 띄우지 않는다).
- `scripts/mcp_server.py` : `build_server(context_from_env()).run("stdio")`. stdout 에 아무것도 출력하지 않는다 (stdout 이 프로토콜 통로). 진단은 stderr, FastMCP 로그 수준은 WARNING.
- `scripts/mcp_demo.py` : `mcp.client.stdio.stdio_client(StdioServerParameters(command=sys.executable, args=[mcp_server.py], env=...))` + `ClientSession` 으로 서버를 띄워 tool 목록 → `search_posts{keyword}` · `get_post{1}` → 잘못된 입력 `get_post{"x"}` 결과를 출력. "실제 클라이언트 연결" 대신 이것으로 확인한다.
	- SDK stdio 클라이언트는 정해진 환경 변수만 자식에게 넘기므로 `env` 에 `DATABASE_PATH` · `RAG_INDEX_PATH` · `GEMINI_*` · `TOOL_LOG_PATH` 를 명시해 넘긴다.
- 테스트 : 프로세스 없이 메모리 연결로 tool 목록 · 호출 결과가 `call_tool` 과 같은지, 잘못된 입력이 같은 `invalid_input` JSON 인지, 로그 caller.

## 5. Agent — LangGraph `StateGraph` (0.2 Q4 · Q5+)

### 5.0 그래프

과제 9절 흐름(요청 분류 → LLM tool 선택 → tool 실행 → 결과 확인 · 가드 → 최종 답변)을 노드 그대로 그린다. `create_react_agent` 같은 미리 만든 에이전트는 쓰지 않는다.

```mermaid
graph TD;
	__start__([__start__]) --> classify;
	classify["classify<br/>요청 분류 (LLM 라우터, 실패 시 키워드 규칙)"] --> select_tool;
	select_tool["select_tool<br/>LLM tool 선택 (Gemini 함수 호출)"] -.tool 호출 있음.-> run_tools;
	select_tool -.tool 호출 없음.-> compose;
	run_tools["run_tools<br/>가드레일 검사 + MCP tool 실행"] --> check_result;
	check_result["check_result<br/>결과 확인 · 실패 기록 · step 수 확인"] -.계속.-> select_tool;
	check_result -.max_steps 도달.-> compose;
	compose["compose<br/>최종 답변 (유형별 result + 사용 tool + 실패 단계)"] --> __end__([__end__]);
```

- 실제 그림은 `scripts/agent_graph.py` 가 `graph.get_graph().draw_mermaid()` 로 출력한다 (네트워크 없이). 노드 이름 · 간선이 위 그림과 같아야 한다 (테스트로 노드 · 간선 집합 확인).

### 5.1 상태와 요청 분류 (`app/agent/state.py`, `app/agent/intent.py`)

- `AgentState` (TypedDict) : `run_id, request, draft, mode, post_id, intent, matched, route_source("llm"|"rules"|"mode"), messages(add_messages), steps(operator.add), tools_used, failures(operator.add), call_counts, seen_calls, step_count, supplemented, result, answer`
- `classify` 노드
	1. `mode == "check"` 이고 draft 본문이 있으면 LLM 없이 `check_draft` (`route_source="mode"`)
	2. 아니면 **LLM 라우터 1회** : `model.with_structured_output(RouteDecision)` — `RouteDecision(intent: Literal["rag_qa","duplicate_check","writing_help","thread_summary"], post_id: int | None, reason: str)`. 요청 문장 · 대상 글 번호 칸 · 초안 유무를 프롬프트에 넣는다. `post_id` 칸이 있으면 칸 값이 우선.
	3. LLM 이 오류를 내거나 결과가 스키마에 안 맞으면 **규칙 분류**로 대체하고 `failures` 에 "요청 분류 LLM 실패, 규칙으로 분류: 이유" (`route_source="rules"`)
- 규칙 분류 `classify_rules(request, draft, mode, post_id) -> {intent, post_id, matched}` (키워드, 순서대로 첫 일치)
	1. `mode == "check"` 이고 draft 본문 → `check_draft`
	2. "댓글 · 요약 · 흐름" → `thread_summary`. 글 번호는 요청의 `#12` · `12번 글` 또는 `post_id` 칸 (없으면 None)
	3. "중복 · 올려도 · 새 글로" → `duplicate_check`
	4. "찾아 · 알려 · 설명 · 있나 · 어떤 글" → `rag_qa` ("제목에 TCP 들어간 글 찾아줘" 가 글쓰기 보조로 가지 않게)
	5. ("제목" 또는 "태그") 와 ("추천 · 다듬 · 지어 · 고쳐") 가 함께 → `writing_help`
	6. 그 밖 → `rag_qa`
- 핵심어 `extract_keyword(request)` : 공백으로 나누고, 끝 조사(`은 는 이 가 을 를 에 의 와 과 도 로`)를 떼고, 불용어(`이 그 저 글 게시글 질문 좀 해줘 알려줘 찾아줘 정리해줘 ...`)와 1글자 토큰을 뺀 뒤 가장 긴 토큰 1개 (100자 자름), 없으면 None. 규칙 보충(5.2)에서 쓴다.
- Agent 가 다룰 본문 : draft 본문이 있으면 그것, 없으면 요청 문장.

### 5.2 tool 선택 · 실행 · 확인 (`app/agent/graph.py`)

- 쓸 수 있는 tool : MCP tool 5개 (`load_mcp_tools`, 4.3) + Agent 전용 `rag_ask(question)` (3.3 `answer_question` 을 감싼 LangChain tool, 같은 ok/error JSON). 모든 tool 결과는 ok/error JSON 문자열이다.
- `select_tool` 노드 : `model.bind_tools(tools)` 에 시스템 프롬프트(유형별 지침 · 꼭 부를 tool · 초안 · 대상 글 번호) + 지금까지의 `messages` 를 넣어 1번 부른다 (Gemini 함수 호출).
	- 유형별 **꼭 부를 tool** `REQUIRED` : `rag_qa` → `rag_ask`, `duplicate_check` → `detect_duplicate`, `writing_help` → `suggest_tags`, `thread_summary` → (번호 있으면 `get_post` · `summarize_thread`, 없으면 `search_posts`), `check_draft` → `detect_duplicate` · `suggest_tags`
	- **규칙 보충** : LLM 이 tool 호출 없이 끝내려 하는데 REQUIRED 중 아직 성공하지 않은 것이 있거나, LLM 호출이 실패하면 → 규칙으로 그 tool 호출을 만든다 (인자는 본문 · 제목 · 대상 번호 · 핵심어, 핵심어가 없으면 그 tool 은 빼고 실패 이유). 보충은 한 실행에 한 번만 (`supplemented`), `steps` 에 `source: "rules"` 로 남긴다. LLM 실패는 `failures` 에 "tool 선택 LLM 실패: 이유". 보충 뒤에도 LLM 이 실패하면 `compose` 로 간다.
	- `check_draft` 는 `detect_duplicate` 성공 뒤 `min_score` 이상 후보 중 상위 2개까지 `get_post` 도 REQUIRED 로 본다 (관련 글 상세가 화면에 필요).
- `run_tools` 노드 (가드레일) : 마지막 AIMessage 의 tool 호출마다
	- 같은 (name, 정렬된 args JSON) 를 이미 실행했으면 실행하지 않고 ToolMessage `{"ok": false, "error": {"code": "blocked", "message": "같은 호출 반복 차단: name"}}`
	- 한 tool 이 3번 넘게 불리면 같은 방식 (`"tool 별 상한(3회) 차단: name"`)
	- 통과하면 실행 → ToolMessage (tool_call_id 맞춤). 예외는 ok/error JSON 으로 바꾼다 (그래프 밖으로 던지지 않는다).
	- 차단된 호출도 1 step 으로 센다 (`step_count += 1`, 실행 · 차단 모두).
- `check_result` 노드 : 이번 ToolMessage 들을 파싱해 `steps` 에 `{n, tool, args, ok, summary, source}`, 실패면 `failures` 에 `"{tool}: {message}"`, 성공한 tool 을 `tools_used` 에 (순서 유지 · 중복 없음 · 차단된 것은 넣지 않음). `step_count >= max_steps(6)` 이면 `failures` 에 "최대 반복(6회)에 도달해 멈췄습니다" 를 넣고 `compose` 로, 아니면 `select_tool` 로.
- 안전망 : `ainvoke(..., {"recursion_limit": 4 * max_steps + 10})`. `GraphRecursionError` 가 나도 API 는 200 으로 끝난다 (`failures` 에 "그래프 반복 상한 초과", 마지막으로 알려진 상태로 대체 답변).
- 로그 : 노드마다 `{run_id, ts, node, kind, ...}` 를 `AGENT_LOG_PATH`(기본 `data/logs/agent_runs.jsonl`) 에 덧붙이고, 끝에 `kind: "final"` 한 줄 (intent · route_source · tools_used · failures · step 수). args · 요청 문자열은 200자로 자른다.

### 5.3 유형별 결과 (`app/agent/compose.py`)

| 유형 | `result` |
|---|---|
| `rag_qa` | `{answer, sources, insufficient}` (`rag_ask` 결과 그대로, 실패면 `search_posts` 결과를 `candidates` 로) |
| `duplicate_check` | `{duplicate, related_posts, recommendation, target_post_id}` |
| `writing_help` | `{improved_title, suggested_tags}` |
| `thread_summary` | `{post, summary}` 또는 번호가 없을 때 `{candidates}` + 실패 이유 "게시글 번호가 필요합니다" |
| `check_draft` | `{duplicate, related_posts, recommendation, target_post_id, improved_title, suggested_tags}` |

- `result` 는 **tool 결과(ToolMessage JSON)에서 코드로** 만든다 (LLM 출력에서 ID 를 파싱하지 않는다).
- 제안 규칙 : `detect_duplicate` level high → `comment` (1위 글에 댓글), 아니면 `new_post`. `detect_duplicate` 실패면 `new_post` + 실패 이유.
- `related_posts` : `min_score` 이상 후보만, 각 글에 점수 · 제목 · (가져왔으면) 댓글 수.

### 5.4 최종 답변 (`compose` 노드)

- `writing_help` · `check_draft` · `duplicate_check` 는 LLM 을 **1번** 부른다 : `model.with_structured_output(ComposeOut)` (`improved_title: str, message: str`). 실패하면 대체 : 제목 = 초안 제목(없으면 본문 첫 줄 40자), 메시지 = 규칙 문장, `failures` 에 "답변 작성 LLM 실패: 이유".
- `rag_qa` 는 `rag_ask` 의 답, `thread_summary` 는 요약을 그대로 쓴다 (LLM 추가 호출 없음).
- 최종 `answer` 끝에 항상 `사용한 tool: a, b, c` 와 (있으면) `실패한 단계: ...` 줄.
- 결과 : `{run_id, intent, route_source, answer, tools_used, failures, steps, result}`

### 5.5 진입점 · 모델 (`app/agent/run.py`, `app/agent/chat_model.py`)

- `run_request(request, draft, mode, post_id, ctx, model=None, max_steps=6) -> dict` (동기, 안에서 `asyncio.run`). `model` 이 None 이면 `chat_model.make_chat_model()` = `ChatGoogleGenerativeAI(model=GEMINI_MODEL 또는 llm 기본, google_api_key=GEMINI_API_KEY, max_retries=0, timeout=30)`. 키가 없으면 `make_chat_model` 이 `LLMError` 를 내고, 그래프는 모델 없이 돈다 — LLM 단계가 모두 실패로 기록되고 규칙 분류 · 규칙 보충 · 대체 답변으로 끝난다 (200).
- 테스트 : `conftest.py` 가 `chat_model.make_chat_model` 을 막는다 (`pytest.fail`). 가짜 모델 `tests/fakes.py` 의 `FakeToolModel` — `invoke` · `ainvoke` 는 미리 정한 `AIMessage`(tool_calls 포함) 또는 예외를 순서대로, `bind_tools` 는 자신을, `with_structured_output(schema)` 는 미리 정한 결과(dict · 모델 · 예외)를 순서대로 돌려주는 runnable. 대본이 바닥나면 tool 호출 없는 `AIMessage("끝")`. 호출 기록(`calls`)을 남겨 테스트가 LLM 호출 수를 센다.

### 5.6 API · 화면

- `POST /api/agent/run` `{"request": str (≤1000자), "draft"?: {"title", "body", "tags"}, "mode"?: "check", "post_id"?: ≥1 정수}` → 200 결과 (tool · LLM 실패가 있어도 200, 실패는 `failures`). 400 : 입력 오류. 500 은 공통 처리. 앱은 `run.run_request` 를 모듈 속성으로 부르고, 모델은 `chat_model.make_chat_model` 로 만든다 (테스트가 가짜로 바꿔 넣는다).
- 글쓰기 화면 `AI로 점검` 버튼 : 폼 값으로 `mode: "check"` 요청 → 패널에 중복 가능성(level · 점수), 관련 글 링크, 제안(새 글 / `#ID` 에 댓글), 개선 제목, 추천 태그, 사용 tool, 실패 단계. **제목 적용** · **태그 적용** 버튼이 폼 칸을 채운다. 저장은 기존 저장 버튼.
	- 점검 · 제목 적용 · 태그 적용 버튼은 모두 `type="button"`. `new.js` 는 저장 버튼을 `button[type=submit]` 로 고른다.
- AI 도우미 화면의 Agent 결과 : 요청 유형 · 분류 방법(route_source), 사용한 tool 목록, 실패한 단계, 단계 목록(접기).

## 6. 바꿔 끼울 수 있게 둔 곳

- 임베딩 : `embed_texts` 한 함수
- 벡터 저장 : `store.build_index` · `store.search` (Chroma 를 다른 저장소로 바꾸면 이 둘만)
- 채팅 모델 : `make_chat_model` (다른 제공자의 LangChain 채팅 모델로 바꿔 끼움)
- 노드 : 그래프 노드를 더하면 (예 : 사람 승인 노드, 재순위 노드) 흐름이 그림에 그대로 보인다

## 7. 테스트 원칙

- 실제 Gemini 생성 · 임베딩 · 채팅 모델 호출 금지 (`conftest.py` 가 `_call_gemini` · `_call_embed` · `make_chat_model` 을 막는다). 가짜는 `tests/fakes.py`.
- 테스트용 DB · Chroma 폴더 · 로그는 `tmp_path` 에. `conftest.py` 의 `app` 픽스처가 `RAG_INDEX_PATH` · `TOOL_LOG_PATH` · `AGENT_LOG_PATH` 를 모두 tmp 로 주고, `RAG_MIN_SCORE` · `DUP_HIGH` · `DUP_MEDIUM` · `GEMINI_EMBED_MODEL` · `RAG_INDEX_PATH` · `TOOL_LOG_PATH` · `AGENT_LOG_PATH` 환경 변수를 지운다. `tests/fakes.py` 의 `make_index(posts, path)` 로 가짜 임베딩 Chroma 색인을 만든다.
- Agent 테스트는 가짜 모델의 대본으로 결정적이다 (라우터 결과 → tool 호출들 → 마지막 텍스트 → compose 결과). 실제 MCP 메모리 연결 · 실제 레지스트리 · tmp Chroma 를 쓴다.
- 실제 임베딩 문턱 맞추기, 실제 Gemini 함수 호출 확인, 화면 확인은 Task 12 수동 확인 (실제 키 필요).

## 8. 미룬 것

- 새 글 저장 시 색인 자동 갱신 (지금은 `build_index.py` 다시 실행)
- 운영자 보조 · 주간 리포트 요청 유형, `create_post_draft` tool
- LangGraph 체크포인트 · 사람 승인(interrupt) 노드, 하이브리드 검색(BM25 + 벡터) · 재순위 — 2차
- README 의 테스트 질문 5개 결과 · 배운 점 · 한계 (4 · 12절) — 계획 Task 13 자리만 잡아 둠
