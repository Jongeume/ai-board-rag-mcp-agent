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

---

## 1. 의도와 목표

- 앞에서 만든 chunk(`app/rag/documents.py`)와 Gemini 감싸기(`app/llm.py`)를 그대로 다시 쓴다. 게시판 코드(`repo.py` · `posts.py`)는 고치지 않는다.
- 목표 (끝날 때 확인할 것)
	- AI 도우미 화면에서 질문하면 출처(게시글 ID · 제목)가 붙은 답이 나오고, 관련 글이 없으면 "근거가 부족합니다" 가 나온다.
	- tool 5개를 테스트 · 스크립트 · Agent 로 부를 수 있고, 잘못된 입력에 오류 응답, 호출마다 로그가 남는다.
	- Agent 가 요청 유형 4가지를 처리하고, 응답에 사용한 tool 목록과 실행 단계가 있으며 로그 파일이 남는다.
	- 글쓰기 화면의 **AI로 점검** 버튼이 중복 가능성 · 관련 글 · 새 글/댓글 제안 · 개선 제목 · 추천 태그 · 사용 tool 을 보여준다.
- 비목표 : 운영자 보조 · 주간 리포트, 새 글 저장 시 색인 자동 갱신, 벡터 DB, 실제 Claude Desktop 연결, 스트리밍
- 실패 조건 : 테스트가 실제 Gemini(생성 · 임베딩)를 호출한다 / 출처를 LLM 출력에서 파싱해 틀린 ID 가 나올 수 있다 / Agent 가 상한 없이 돈다

## 2. 요구사항 대응표

| 절 | 요구사항 | 충족 위치 (설계 절 · 계획 Task) |
|---|---|---|
| 7 | 제목 · 본문 · 태그 · 댓글을 RAG 문서로 | 기존 `post_to_document` 재사용 (Day 2 완료) |
| 7 | 긴 본문 chunk 분할 | 기존 `chunk_text` · `build_chunks` 재사용 (Day 2 완료) |
| 7 | 각 chunk embedding | 3.1 `embed_texts` · 3.2 `build_index` — Task 1 · 2 |
| 7 | 질문 embedding 과 비교해 top-k | 3.2 `search` (코사인, 글 단위 중복 제거) — Task 2 |
| 7 | 검색 글을 context 로 LLM 답변 | 3.3 `answer_question` — Task 3 |
| 7 | 답변에 참고 게시글 ID · 제목 | 3.3 `sources` 는 검색 결과에서 만든다 (LLM 출력 파싱 안 함) — Task 3 |
| 7 | 근거 부족이면 "근거가 부족하다" | 3.3 점수 문턱 미달이면 LLM 부르지 않고 고정 문구, 프롬프트에도 지시 — Task 3 |
| 7 | 브라우저 AI 도우미 화면 | 3.5 `/assistant` 질문 · 답변 · 참고 글 목록 — Task 4 |
| 8 | tool 최소 3개 | 4.2 tool 5개 — Task 5 · 6 |
| 8 | 입력값 검증 | 4.1 스키마 검증 (필수 · 타입 · 범위 · 모르는 필드) — Task 5 |
| 8 | 오류 응답 | 4.1 `{"ok": false, "error": {"code", "message"}}` — Task 5 · 6 |
| 8 | 호출 로그 | 4.1 `data/logs/tool_calls.jsonl` — Task 5 |
| 8 | 테스트 · 스크립트 · Agent 로 확인 | pytest (Task 5 · 6), MCP 서버 + `scripts/mcp_demo.py` (Task 7), Agent (Task 10) |
| 9 | 요청 유형 분류 | 5.1 `classify` — Task 8 |
| 9 | RAG 또는 MCP tool 1회 이상 | 5.3 모든 유형이 tool 을 1개 이상 부른다 — Task 10 |
| 9 | 최대 반복 횟수 | 5.2 `max_steps=6` — Task 9 |
| 9 | 같은 tool 무한 반복 방지 | 5.2 같은 (tool, 인자) 재호출 차단 + tool 별 3회 상한 — Task 9 |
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
- 테스트용 가짜 : `tests/fakes.py` 의 `fake_embed(texts, task)` — 글자 bigram 해시를 64차원에 모아 정규화. 같은 단어가 많을수록 점수가 높아 검색 순위 테스트가 된다.

### 3.2 색인 (`app/rag/index.py`, `scripts/build_index.py`)

- `build_index(posts, embed) -> dict` : `build_chunks(posts)` → `embed(texts, "document")` → `{"model", "dim", "built_at", "chunks": [{chunk_id, text, metadata, vector}]}`
- `save_index(index, path)` / `load_index(path)` : JSON, 임시 파일 후 교체 (export.py 와 같은 방식). 파일이 없으면 `IndexMissingError("검색 색인이 없습니다. scripts/build_index.py 를 먼저 실행하세요")`
- `search(index, query_vector, k=5) -> list[hit]` : 코사인(=내적), 같은 글의 chunk 는 가장 높은 점수 하나만 남겨 **글 단위 top-k**. hit = `{post_id, title, tags, score, chunk_id, text}`
- 경로 : 앱 설정 `RAG_INDEX_PATH` (기본 `data/rag_index.json`, 환경 변수 `RAG_INDEX_PATH` 빈 값이면 기본). `data/` 는 이미 `.gitignore`.
- `scripts/build_index.py [--db 경로] [--out 경로]` : 글 수 · chunk 수 · 모델 출력. 새 글은 이 스크립트를 다시 돌려야 검색된다 (README 에 적는다).

### 3.3 질의응답 (`app/rag/ask.py`)

- `answer_question(question, index, embed, generate, k=5, min_score=MIN_SCORE) -> {"answer", "sources", "insufficient"}`
	1. 질문 임베딩 → `search` → `score >= min_score` 인 hit 만 남긴다.
	2. 남은 게 없으면 LLM 을 부르지 않고 `answer = INSUFFICIENT_ANSWER` ("근거가 부족합니다. 관련 게시글을 찾지 못했습니다."), `insufficient: true`, `sources: []`.
	3. 있으면 context = `[글 #ID] 제목\n chunk 본문` 묶음 (총 4000자 상한, 점수 순으로 자른다). 프롬프트 : context 안에서만 답하고, 문장 끝에 `(글 #ID)` 를 달고, context 로 답할 수 없으면 정확히 `근거가 부족합니다` 로 시작하라.
	4. LLM 답이 `근거가 부족합니다` 로 시작하면 `insufficient: true`.
	- `sources` 는 검색 hit 에서 만든다 : `[{post_id, title, score}]` (score 소수 3자리).
- `MIN_SCORE` 기본 0.55, 환경 변수 `RAG_MIN_SCORE` 로 바꿀 수 있다. **실제 임베딩으로 값을 한 번 맞춰야 한다** (Task 12 수동 확인).

### 3.4 API (`app/ai_api.py`, Blueprint `/api`)

- `POST /api/rag/ask` `{"question": str, "k"?: 1~10}` → 200 `{answer, sources, insufficient}`
	- 400 : JSON 아님 · 질문 비었음 · 500자 넘음 · k 범위 밖
	- 503 : 색인 없음 (`IndexMissingError` 문구) · `LLMError` 문구
- 앱에서 쓰는 임베딩 · 생성 함수는 모듈 속성(`embeddings.embed_texts`, `llm.generate`)으로 부른다 → 테스트가 monkeypatch 로 가짜를 넣는다.

### 3.5 AI 도우미 화면 (`/assistant`, `static/assistant.html` · `static/js/assistant.js`)

- 질문 입력창, 버튼 두 개 : **게시판에 질문**(RAG) · **Agent 에게 맡기기**(5절)
- 답변 영역, 참고 게시글 목록 (`#ID 제목` → `/posts/ID` 링크, 점수), 근거 부족이면 회색 안내
- Agent 결과일 때 : 요청 유형, 사용한 tool 목록, 실패한 단계, 단계 목록(접기)
- 모든 페이지 nav 에 "AI 도우미" 링크. 사용자 데이터는 `textContent` 로만 넣는다 (기존 규칙).

## 4. MCP tool

### 4.1 레지스트리 (`app/mcp/registry.py`)

- `Tool(name, description, schema, handler)` — `schema` 는 필드별 `{type: "string"|"integer"|"string_list", required, min, max, max_length}` 의 작은 사전 (JSON Schema 부분 집합). MCP 서버용 JSON Schema 는 여기서 변환해 만든다.
- `call_tool(name, args, ctx, caller="test") -> dict`
	- 성공 `{"ok": true, "result": ...}`, 실패 `{"ok": false, "error": {"code", "message"}}`
	- code : `unknown_tool` · `invalid_input`(필수 없음 · 타입 · 범위 · 모르는 필드, message 에 필드 이름) · `not_found` · `upstream_error`(LLM · 임베딩 · 색인 없음) · `internal_error`(그 밖의 예외, 문구는 일반화)
	- 예외를 밖으로 던지지 않는다.
	- 호출마다 로그 한 줄 : `{ts, caller, tool, args(문자열 200자로 자름), ok, error_code, duration_ms}` → `ctx.tool_log_path` (기본 `data/logs/tool_calls.jsonl`, 앱 설정 `TOOL_LOG_PATH`)
- `ToolContext(db_path, index_path, tool_log_path, embed, generate)` : tool 이 DB · 색인 · AI 에 닿는 유일한 길. 테스트는 tmp 경로와 가짜 함수로 만든다.

### 4.2 tool 5개 (`app/mcp/tools.py`)

| Tool | 입력 | 결과 | 쓰는 것 |
|---|---|---|---|
| `search_posts` | `keyword?` (≤100자), `tag?`, `since?` · `until?` (YYYY-MM-DD), `limit?` 1~20 (기본 10). 넷 중 하나 이상 필요 | `[{id, title, author, tags, created_at}]` 최신순 | `repo.list_posts_full` + 제목 · 본문 부분 일치 (대소문자 무시) |
| `get_post` | `post_id` ≥1 | 글 + 댓글 전체 | `repo.get_post`, 없으면 `not_found` |
| `summarize_thread` | `post_id` | `{post_id, title, summary}` | 기존 `summary.summarize_post` |
| `suggest_tags` | `title`, `body` (≤5000자), `limit?` 1~10 (기본 5) | `{tags: [..]}` | LLM 없이 : 색인 검색 상위 글들의 태그를 점수 가중 합산 + 기존 태그 이름이 제목 · 본문에 나오면 가산. 기존 태그 사전 안에서만 고른다 |
| `detect_duplicate` | `title?`, `body` (≤5000자), `k?` 1~10 (기본 5) | `{level: high/medium/low, top_score, candidates: [{post_id, title, score}]}` | 색인 검색. level : top ≥ `DUP_HIGH`(0.85) high, ≥ `DUP_MEDIUM`(0.70) medium. 문턱은 환경 변수로 조절, Task 12 에서 실제 값 확인 |

### 4.3 MCP 서버 (`app/mcp/server.py`, `scripts/mcp_server.py`, `scripts/mcp_demo.py`)

- 공식 `mcp` 패키지 2.3.0 의 저수준 `mcp.server.lowlevel.Server` 로 stdio 서버 (고수준 `MCPServer` 는 스키마를 함수 서명에서 만들어 레지스트리 스키마 · 오류 형식을 그대로 쓸 수 없어서 쓰지 않는다, 계획 Task 0). 레지스트리의 tool 을 이름 · 설명 · JSON Schema 그대로 등록하고, 호출은 `call_tool(..., caller="mcp")` 로 넘긴다. 결과 dict 를 JSON 텍스트로 돌려준다.
- `scripts/mcp_demo.py` : MCP stdio 클라이언트로 서버를 띄워 tool 목록 → 정상 호출 2개 → 잘못된 입력 1개를 출력. "실제 클라이언트 연결" 대신 이것으로 확인한다.
- 테스트 : 서버 객체의 tool 목록이 레지스트리와 같은지, 서버 경유 호출 결과가 `call_tool` 과 같은지 (프로세스 없이).

## 5. Agent

### 5.1 요청 유형 분류 (`app/agent/intent.py`)

- `classify(request: str, draft: dict | None) -> intent` — 규칙(키워드) 기반, 순서대로 첫 일치
	1. `draft` 가 있고 mode 가 `check` → `check_draft`
	2. 글 번호(`#12` · `12번 글`)가 있고 "요약 · 정리 · 흐름 · 댓글" → `thread_summary`
	3. "중복 · 올려도 · 비슷한 글 · 이미 있" → `duplicate_check`
	4. "제목 · 태그 · 추천 · 다듬" → `writing_help`
	5. 그 밖 → `rag_qa`
- 결과는 `{intent, post_id?}`. 분류 근거(맞은 키워드)도 단계 로그에 남긴다.

### 5.2 루프 (`app/agent/loop.py`)

- `run_agent(request, draft, ctx, decider, compose, max_steps=6) -> result`
- 상태 : `steps`, `observations`(tool 결과), `failures`, `tools_used`(순서 유지, 중복 없음)
- 반복 : `action = decider(state)` → `ToolCall(name, args)` 또는 `Finish`
	- 같은 (name, 정렬된 args) 를 다시 부르려 하면 실행하지 않고 `failures` 에 "같은 호출 반복 차단: name" 을 넣는다. 한 tool 이 3번 넘게 불리면 같은 방식으로 막는다.
	- 실행은 `call_tool(..., caller="agent")` 와 `rag_ask`(3.3 을 감싼 Agent 전용 동작, 같은 ok/error 형식). 실패면 `failures` 에 `"{tool}: {message}"`.
	- `max_steps` 에 닿으면 멈추고 `failures` 에 "최대 반복(6회)에 도달해 멈췄습니다".
- 끝나면 `compose(state)` 로 최종 답변을 만든다.
- 결과 : `{run_id, intent, answer, tools_used, failures, steps: [{n, action, args, ok, summary}], result(유형별 구조)}`
- 로그 : 단계마다 `{run_id, ts, n, kind, ...}` 를 `data/logs/agent_runs.jsonl` 에 덧붙이고 마지막에 `kind: "final"` 한 줄 (앱 설정 `AGENT_LOG_PATH`).

### 5.3 규칙 결정자 (`app/agent/policy.py`)

| 유형 | tool 순서 (앞 결과에 따라 고름) | `result` |
|---|---|---|
| `rag_qa` | `rag_ask(question)` → 실패면 `search_posts(keyword=요청에서 뽑은 핵심어)` → 끝 | `{answer, sources, insufficient}` |
| `duplicate_check` | `detect_duplicate(body=요청 또는 draft)` → 후보 있으면 `get_post(1위)` → 끝 | `{duplicate, related_posts}` |
| `writing_help` | `suggest_tags(title, body)` → 끝 (제목은 compose) | `{improved_title, suggested_tags}` |
| `thread_summary` | post_id 없으면 바로 끝(실패 이유) → `get_post` → `summarize_thread` → 끝 | `{post, summary}` |
| `check_draft` | `detect_duplicate` → 후보 상위 2개 `get_post` (인자가 달라 허용) → `suggest_tags` → 끝 | `{duplicate, related_posts, recommendation, target_post_id, improved_title, suggested_tags}` |

- 제안 규칙 (`check_draft` · `duplicate_check`) : level high → `comment` (1위 글에 댓글), 아니면 `new_post`. `detect_duplicate` 가 실패하면 `new_post` 로 두고 실패 이유를 남긴다.

### 5.4 최종 답변 (`app/agent/compose.py`)

- LLM 을 **최대 1번** 부른다 (`writing_help` · `check_draft` 의 개선 제목 + 한 문단 안내, `duplicate_check` 의 안내). `rag_qa` 는 `rag_ask` 답을 그대로, `thread_summary` 는 요약을 그대로 쓴다.
- LLM 에는 JSON `{"improved_title": "...", "message": "..."}` 로 답하라고 하고, 코드 블록 · 앞뒤 글을 벗겨 파싱한다. 실패하면 대체 : 제목 = 초안 제목(없으면 본문 첫 줄 40자), 메시지 = 규칙 문장, `failures` 에 "답변 작성 LLM 실패: 이유".
- 최종 `answer` 텍스트 끝에 항상 `사용한 tool: a, b, c` 와 (있으면) `실패한 단계: ...` 줄을 붙인다.

### 5.5 API · 화면

- `POST /api/agent/run` `{"request": str (≤1000자), "draft"?: {"title", "body", "tags"}, "mode"?: "check"}` → 200 결과 (Agent 는 tool 실패가 있어도 200, 실패는 `failures` 로). 400 : 입력 오류. 500 은 공통 처리.
- 글쓰기 화면 `AI로 점검` 버튼 : 폼 값으로 `mode: "check"` 요청 → 패널에 중복 가능성(level · 점수), 관련 글 링크, 제안(새 글 / `#ID` 에 댓글), 개선 제목, 추천 태그, 사용 tool, 실패 단계. **제목 적용** · **태그 적용** 버튼이 폼 칸을 채운다. 저장은 기존 저장 버튼.

## 6. 바꿔 끼울 수 있게 둔 곳

- 임베딩 : `embed_texts` 한 함수 (Q1 대안이면 이것만)
- 결정자 : `decider(state) -> action` (Q4 대안인 LLM ReAct 결정자는 같은 서명으로 추가)
- 벡터 저장 : `build_index` · `search` (Chroma 등으로 바꾸면 이 둘만)

## 7. 테스트 원칙

- 실제 Gemini 생성 · 임베딩 호출 금지 (`conftest.py` 가 `_call_gemini` · `_call_embed` 를 막는다). 가짜는 `tests/fakes.py`.
- 테스트용 DB · 색인 · 로그는 `tmp_path` 에. `tests/fakes.py` 의 `make_index(posts)` 로 가짜 임베딩 색인을 만든다.
- 실제 임베딩 문턱(MIN_SCORE · DUP_HIGH · DUP_MEDIUM) 맞추기와 화면 확인은 Task 12 수동 확인 (실제 키 필요).

## 8. 미룬 것

- 새 글 저장 시 색인 자동 갱신 (지금은 `build_index.py` 다시 실행)
- 운영자 보조 · 주간 리포트 요청 유형, `create_post_draft` tool
- LLM ReAct 결정자, 하이브리드 검색(BM25 + 벡터) · 재순위 — 최신 RAG 시도용 (사용자 관심사)
- README 의 테스트 질문 5개 결과 · 배운 점 · 한계 (4 · 12절) — 이 구현 뒤 따로
