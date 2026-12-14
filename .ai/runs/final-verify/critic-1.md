# 독립 검증 보고 (critic-1) — feat/day1-2 @ 691f093

## 판정 : FAIL (결함 6의 Agent 경로에서 500 재현) — 나머지 결함 1~5·7은 코드·실행으로 확인됨

- 전체 테스트는 통과했다 : pytest 288 passed / node 1 pass.
- 하지만 LLM 이 고른 tool 인자에 int64 범위 밖 정수가 들어오면 /api/agent/run 이 500 을 낸다 (직접 재현).
- 원인은 입력 검증이 아니라 LangGraph InMemorySaver 의 msgpack 직렬화 실패다 (TypeError: Type is not msgpack serializable: AIMessage).
- 실제 Gemini 가 이런 정수를 int 로 돌려주는지는 검증하지 않았다 (실제 키 호출 금지). 가짜 모델로만 입증.

## 1. 과제 원본 7~10절 대조

| 항목 | 판정 | 근거 |
|---|---|---|
| 7 제목·본문·태그·댓글 → RAG 문서 | 됨 | app/rag/documents.py:1-22 |
| 7 긴 본문 chunk 분할 | 됨 | documents.py:25-55 (500/100) |
| 7 chunk embedding | 됨 (코드) | scripts/build_index.py → store.build_index. 실제 Gemini 임베딩은 검증 안 함 |
| 7 질문 embedding top-k | 됨 | app/rag/ask.py:20-21, store.py:94-130 (score = 1 - distance) |
| 7 context 로 LLM 답변 | 됨 | ask.py:41-49 |
| 7 출처 ID·제목 표시 | 됨 | ask.py:36, static/js/assistant.js:24-33 |
| 7 근거 부족 응답 | 됨 | ask.py:38-39 (문턱 0.67, ask.py:6) |
| 7 브라우저 질문창·답변·참고 목록 | 됨 (코드) | static/assistant.html:27, assistant.js |
| 8 tool 3개 이상 | 됨 (5개) | app/mcp/tools.py:153-159 |
| 8 입력 검증·오류 응답·호출 로그 | 됨 | registry.py:91-145 (pydantic strict, 오류 코드, JSONL) |
| 8 클라이언트 없이 확인 가능 | 됨 | in-memory open_session 으로 직접 호출해 응답 확인 (repro.py) |
| 9 요청 유형 분류 | 됨 | intent.py:77-114 (LLM → 규칙 대체) |
| 9 RAG/MCP 1회 이상 호출 | 됨 | graph.py:_rule_calls 가 필수 tool 보충 |
| 9 최대 반복 | 됨 | graph.py:189-190, 298-301 (max_steps=6) |
| 9 같은 tool 무한 반복 방지 | 됨 | graph.py:202-209 (서명 차단 + tool 별 3회) |
| 9 실패 이유 최종 답변 반영 | 됨 | compose.py:80-89 footer |
| 9 사용 tool 목록 표시 | 됨 | compose.py:81 |
| 9 실행 로그 저장 | 됨 | graph.py:35-52 (AGENT_LOG_PATH) |
| 9 요청 유형 4가지 | 됨 | rag_qa · duplicate_check · writing_help · thread_summary (+check_draft) |
| 10 "AI로 점검" 버튼 → Agent | 됨 | static/new.html:24, new.js:74-95 |
| 10 유사 글 검색 → get_post 상세 | 됨 | graph.py:80-86 (detect_duplicate 후 후보 get_post) |
| 10 출력 6요소 | 됨 | compose.py:142-160, new.js:42-72 |
| 10 브라우저 시연 | 검증 안 됨 | docs/flow/day3-5.md 기록뿐, 재현하지 않음 |

## 2. 결함 1~8

| # | 판정 | 근거 |
|---|---|---|
| 1 반복 차단·3회 상한 (compose 보충 포함) | 됨 | compose 보충이 execute_calls 를 거친다 graph.py:263-273. 테스트 test_compose_fallback_shares_attempt_limits 통과 |
| 2 요청 글 번호 = 요약 대상 | 됨 (조건부) | graph.py:199, 210-221 인자·결과 둘 다 대조. 단 본문 "#3" + post_id=1 동시 입력 시 1 을 요약 (repro: steps [{"post_id":1}×2]) — 설계 의도 확인 필요 |
| 3 실패 이유 정확히 | 됨 | run.py:9-14 model_error 전달, graph.py:170-173 invalid_tool_calls. RuntimeError 이유가 그대로 기록됨(테스트 + repro). 단 같은 이유가 중복 기록됨 (아래 새 지적 3) |
| 4 재점검 실패 뒤 이전 제목 적용 안 됨 | 됨 | new.js:76-81 비우고 버튼 disabled. node 테스트 통과 |
| 5 여러 failure 표시 | 됨 | compose.py:83 공백 접기, new.js:70 · assistant.js:104 " / " 결합. JS 쪽 failures 표시는 테스트 없음 |
| 6 아주 큰 글 번호 → 4xx/invalid_input (API·MCP·Agent) | 안 됨 (부분) | API 필드·본문 "#N"/"N번 글" → 400 확인. MCP → not_found (invalid_input 아님, 500 은 아님). Agent LLM tool 인자 2^64 → **500** |
| 7 초안 크기 상한 | 됨 (API) / 부분 (MCP) | ai_api.py:51-79 title 200·body 5000·tags 20×50. MCP 직접 호출의 title·tag 는 상한 없음 (title 100,000자 ok=true) |
| 8 테스트 강도 | 부분 | LLM 이 고른 큰 정수 인자, MCP 큰 ID, "#0" 오탐, JS failures 표시를 잡는 테스트 없음 |

## 3. 실행 결과 (직접 실행)

- `.venv/Scripts/python -m pytest -q -p no:cacheprovider` → `288 passed in 155.90s`, exit=0
- `node --test tests/test_new_check.js` (v22.16.0) → `tests 1, pass 1, fail 0`
- 재현 스크립트 (scratchpad repro.py · repro2.py, 임시 DB·가짜 임베딩·FakeToolModel) 실제 출력 발췌
  - `rag_qa, LLM picks get_post 2^64 -> 500 {"error": "서버 오류가 발생했습니다"}`
  - `rag_qa, LLM picks get_post 2^63 -> 200 ['get_post: 게시글을 찾을 수 없습니다']`
  - `-2^63-1 -> 500`, `10**30 -> 500`
  - `LLM search_posts limit 2^64 -> 500`, `check, LLM detect_duplicate k 2^64 -> 500`
  - `registry get_post 2**64 -> {"code": "not_found"}` (MCP 세션 경유도 동일)
  - `API "이슈 #0 관련 글 찾아줘" -> 400 post_id는 1부터 ...`
  - `API check no model failures -> ["tool 선택 LLM 실패: ...", "tool 선택 LLM 실패: ...", "답변 작성 LLM 실패: ..."]`
  - `registry detect_duplicate title 100000자 -> ok true`
- git status 는 실행 전후 모두 clean.

## 4. 새 지적

### 높음 — Agent 경로 500 (결함 6 미해결 경로)
- 재현 : FakeToolModel 이 `{"intent":"rag_qa"}` 다음 `AIMessage(tool_calls=[{"name":"get_post","args":{"post_id":2**64}}])` 를 반환. 요청 "18446744073709551616 글 내용 보여줘" (정규식 `#N`/`N번 글` 에 안 걸려 API 사전 검증을 통과).
- 기대 : 200 + steps 에 invalid_input 또는 not_found 실패 기록.
- 실제 : 500. select_tool 이 돌려준 AIMessage 를 InMemorySaver 가 msgpack 으로 저장하다 TypeError.
- 범위 : post_id 뿐 아니라 limit·k 등 모든 정수 인자, 음수 -2^63-1 이하도 같음.
- 공백 우회 : "18446744073709551616 번 글" (숫자와 '번' 사이 공백)도 API 정규식 `\b([0-9]+)번\s*글` 을 피함 (intent.py:26).
- 실제 Gemini 에서 발생하는지는 검증 안 됨 (Gemini 함수 인자가 float 로 올 가능성 있음).

### 중간 — 본문 속 "#0" · "#큰수" 로 정상 질문이 400
- ai_api.py:107-110 이 mode 가 없으면 요청 본문 전체에서 글 번호를 뽑아 검증한다.
- 재현 : `{"request":"이슈 #0 관련 글 찾아줘"}` → 400 "post_id는 1부터 ...".
- 기대 : 게시판 질문(rag_qa)로 처리. 이전 규칙(classify_rules)은 0 을 무시했다.
- 부수 효과 : "#3 TCP 글 찾아줘" 같은 비요약 요청에도 post_id 가 채워져 LLM 프롬프트에 "대상 글 번호: 3" 으로 들어간다 (graph.py:165, intent.py:91) — 분류를 thread_summary 로 끌 수 있음 (실제 모델 영향은 검증 안 됨).

### 중간 — MCP tool 의 큰 ID 는 invalid_input 이 아니라 not_found
- tools.py:52 `post_id: int = Field(ge=1)` 상한 없음, server.py:44 도 동일. repo.get_post 가 범위 밖이면 None → not_found.
- 500 은 아니지만 결함 6 원문("도구 invalid_input")과 다르다. `le=2**63-1` 이 없어 입력 검증 단계에서 거르지 못함.

### 중간 — MCP 직접 경로의 초안 크기 상한 부족
- tools.py:58 `title: str | None` 상한 없음, tools.py:25 `tag` 상한 없음. title 100,000자로 detect_duplicate 호출 시 ok=true (임베딩에 그대로 전달).
- API 경로는 200자로 막히므로 Agent 웹 경로는 안전. MCP stdio 클라이언트 경로만 해당.

### 낮음 — 같은 실패 이유가 중복 기록
- 모델이 없을 때 check_draft·thread_summary 에서 "tool 선택 LLM 실패: <이유>" 가 두 번 들어간다 (select_tool 이 non-continuing 으로 두 번 돌기 때문, graph.py:152-175).
- 화면 failures 줄이 길어지고 같은 문장이 반복된다.

### 낮음 — 명시 post_id 와 본문 글 번호가 다를 때
- `{"request":"#3 글 댓글 요약해줘","post_id":1}` → #1 을 요약. 사용자가 글에 쓴 번호(3)와 다르다. 필드 우선이 의도라면 문서화 필요, 아니면 400 이 맞다.

### 낮음 — 문서와 설정의 모델 이름
- README.md:22 기본 모델 `gemini-3.1-flash-lite` (app/llm.py:9 와 일치). 실행 기록(README.md:69, day3-5.md:46)은 `gemini-3.5-flash-lite` 사용 — GEMINI_MODEL 을 따로 설정했다는 설명이 없다.

## 5. 문서 대조 (docs/flow/day3-5.md · README.md)

| 문서 주장 | 판정 | 근거 |
|---|---|---|
| 문턱 0.67 | 일치 | ask.py:6, __init__.py:23, .env.example |
| DUP 0.85/0.70 | 일치 | __init__.py:24-25 |
| chunk 500/100, k 5, context 4000 | 일치 | documents.py:25, ask.py:9,17 |
| DATABASE_PATH 기본 instance/board.db | 일치 | db.py:18-22 |
| 로그 경로 기본값 | 일치 | .env.example 주석 (값은 _AI_PATH_DEFAULTS, 직접 열지 않음) |
| 엔드포인트 7개 | 일치 | posts.py:31-81, ai_api.py:25,82 |
| post_id 1~2^63-1, 초안 200/5000/20×50 | 일치 (API) | ai_api.py:12-14, 109-110; tools.py:18 |
| 최대 6단계 · tool 별 3회 · 같은 인자 차단 | 일치 | graph.py:25, 133, 202-206 |
| 실제 실행 기록 (점수 0.836 등, Orca 브라우저, /posts/31, 로그 행) | 검증 안 됨 | 실제 Gemini 키와 시연 DB 필요, 재현 안 함 |
| scripts/mcp_demo.py stdio 시연 | 검증 안 됨 | 실행 시 저장소 data/logs 에 로그를 쓰므로 돌리지 않음 |

## 6. 고칠 것 목록

- 높음 : Agent tool 인자의 정수 범위를 checkpoint 저장 전에 거르기 (select_tool 에서 int64 밖 값이 있으면 그 호출을 실패로 바꾸거나, Pydantic 모델에 `le=2**63-1` 을 두고 LLM 원본 tool_calls 를 저장 전 정리). 회귀 테스트 : LLM 이 get_post 2^64 · limit 2^64 를 고르는 경우 200.
- 중간 : 요청 본문 글 번호 추출을 thread_summary 문맥에서만 쓰거나, 범위 밖이면 400 대신 무시. "#0" · "#3 TCP 글 찾아줘" 테스트 추가.
- 중간 : GetPostInput 에 `le=2**63-1` (invalid_input), _DraftInput.title · SearchPostsInput.tag 에 max_length.
- 낮음 : failures 중복 제거, 명시 post_id 와 본문 번호 불일치 정책 결정, README 에 시연 모델 설정 명시, new.js failures 표시 JS 테스트.

## 7. 검증하지 못한 범위

- 실제 Gemini 호출 (분류·tool 선택·구조화 출력·임베딩) — 금지 조건. Gemini 가 큰 정수를 int 로 주는지 모름.
- 브라우저 실제 시연, 문서의 점수·로그 기록 재현.
- scripts/mcp_demo.py stdio 실행 (저장소 쓰기 회피).
- 동시 요청·긴 실행 시간·Chroma 색인 재생성 흐름.
