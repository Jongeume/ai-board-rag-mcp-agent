# 핵심 로직 코드 목록 (학습용)

W16 학습 코치에게 넘기는 목록이다. 흐름을 이해하는 데 필요한 코드만 골랐고, 화면 · 설정 · 예외 처리 같은 주변 코드는 뺐다.
줄 번호는 커밋 `05947b1` 기준이다. 탑다운 순서로 읽는다 : ① 전체 흐름 → ② 큰 덩어리(분류 · tool 선택과 실행 · 검색과 답변 · 점검 결과 조립) → ③ 세부.

## ① 전체 흐름 — 요청이 들어와서 답이 나갈 때까지

```mermaid
flowchart LR
    API["agent_run<br/>입력 검사 · 글 번호"] --> RUN["run_request"]
    RUN --> RG["run_graph<br/>MCP 세션 + 그래프"]
    RG --> C["classify"] --> S["select_tool"]
    S -->|"호출 있음"| T["run_tools"] --> K["check_result"]
    K -->|"계속"| S
    K -->|"max_steps 도달 (기본 6)"| P["compose"]
    S -->|"호출 없음"| P
```

| 순서 | 파일 | 함수 | 줄 | 역할 |
|---|---|---|---|---|
| 1 | `app/ai_api.py` | `agent_run` | 82-112 | `/api/agent/run` 입구. 입력 검사 뒤 `post_id` 와 `mode` 가 모두 누락 또는 null 이면 본문에서 글 번호를 뽑아 `run_request` 로 넘긴다 |
| 2 | `app/agent/run.py` | `run_request` | 7-20 | 채팅 모델을 만들고(실패하면 모델 없이) 그래프를 한 번 돌려 API 결과 dict 로 바꾼다 |
| 3 | `app/agent/graph.py` | `run_graph` | 461-490 | 메모리 MCP 세션을 열어 tool 5개 + 로컬 `rag_ask` 를 싣고 그래프를 실행한다. 반복 상한을 넘으면 그때까지 상태로 마무리 |
| 4 | `app/agent/graph.py` | `build_graph` | 230-458 | 노드 함수들을 정의하고, 끝부분(440-458)에서 5개 노드와 두 조건 간선(호출 유무 · `max_steps` 도달)으로 Agent 루프를 조립한다 |
| 5 | `app/agent/graph.py` | `REQUIRED` · `TOOL_LIMIT` | 28-35 | 요청 유형별 필수 tool 표와 tool 별 실행 상한(3) |

## ② 큰 덩어리

### 요청 분류

| 파일 | 함수 | 줄 | 역할 |
|---|---|---|---|
| `app/agent/graph.py` | `build_graph` 안 `classify` | 233-239 | 그래프 첫 노드. `route` 결과를 상태에 넣고 로그를 남긴다 |
| `app/agent/intent.py` | `route` | 81-118 | `mode=check` 이고 공백이 아닌 초안 본문이 있으면 바로 `check_draft`, 아니면 LLM 구조화 출력(`RouteDecision`)으로 분류하고 실패하면 규칙 분류로 떨어진다 |
| `app/agent/intent.py` | `classify_rules` | 46-65 | 키워드 규칙 분류 (댓글 요약 → 중복 확인 → 질문 답변 → 글쓰기 보조 순) |

### LLM 의 tool 선택과 실행 (가드레일 포함)

| 파일 | 함수 | 줄 | 역할 |
|---|---|---|---|
| `app/agent/graph.py` | `build_graph` 안 `select_tool` | 241-334 | LLM 에게 tool 을 고르게 하고(273), 위험한 호출을 거르고(278-), 필수 tool 몫 단계를 남겨 자르고(304-), 남은 호출이 없고 보충할 필수 tool 이 있거나 `check_draft` 이면 규칙 호출을 만든다(316-) |
| `app/agent/graph.py` | `build_graph` 안 `execute_calls` | 336-382 | 호출마다 가드레일을 거쳐 실행 : 같은 호출 반복 차단(349) · tool 별 상한 · 규칙 재시도 몫 보호 · 댓글 요약 대상 글 검사 → `_tool_response`(365) |
| `app/agent/graph.py` | `build_graph` 안 `record_results` | 388-409 | 실행 결과를 `steps` · `tools_used` · `failures` 에 기록하고, 상한에 닿았는데 실패 · 미완료 필수 tool 이 있으면 최대 반복 문구를 남긴다 |
| `app/agent/graph.py` | `_tool_response` | 212-227 | tool 하나를 실제로 부르고 응답을 `{"ok": ...}` 형식으로 맞춘다 (`LLMError` · 색인 없음 · 색인 불일치 → `upstream_error`, 그 밖 예외 → `internal_error`) |

### 검색과 답변 생성 (RAG)

| 파일 | 함수 | 줄 | 역할 |
|---|---|---|---|
| `app/ai_api.py` | `rag_ask` | 25-48 | `/api/rag/ask` 입구 (AI 도우미 화면의 질의응답). Agent 는 `run_graph` 안 로컬 tool `rag_ask` 로 같은 `answer_question` 을 직접 부른다 |
| `app/rag/ask.py` | `answer_question` | 12-54 | 질문 임베딩 → top-k 검색 → 문턱 통과 글만 context(최대 4,000자) → Gemini 답변 + 출처. 근거가 없으면 "근거가 부족합니다" |
| `app/rag/store.py` | `search` | 94-136 | Chroma 에서 이웃 chunk 를 찾아 글마다 가장 가까운 chunk 하나만 남기고 점수(1 − 거리)를 붙인다 |

### "AI로 점검" 의 중복 판단 · 제안 조립

| 파일 | 함수 | 줄 | 역할 |
|---|---|---|---|
| `app/mcp/tools.py` | `detect_duplicate` | 140-154 | 초안으로 검색해 1위 점수로 중복 수준(기본 문턱 high ≥ 0.85, medium ≥ 0.70, 그 밖 low)과 후보를 낸다 |
| `app/mcp/tools.py` | `suggest_tags` | 124-137 | 초안에 들어 있는 기존 태그 + 비슷한 글의 태그에 점수를 더해 추천 태그를 고른다 |
| `app/agent/compose.py` | `compose_answer` | 113-166 | tool 결과에서 유형별 `result` 를 코드로 조립하고 답변 끝에 사용한 tool · 실패한 단계 줄을 붙인다. `check_draft` 는 중복 결과 + 개선 제목 + 추천 태그 (141-) |
| `app/agent/compose.py` | `_duplicate_parts` | 51-65 | 중복 결과 → `duplicate` · `related_posts`(댓글 수 포함) · `recommendation`(comment / new_post / 점검 실패면 null) · `target_post_id` |

## ③ 세부

### 분류 · 글 번호 · 핵심어

| 파일 | 함수 | 줄 | 역할 |
|---|---|---|---|
| `app/agent/intent.py` | `extract_post_id` | 35-43 | `#N` · `N번 글` · `N번 게시글` · `제N번 글` 에서 1 ~ 2^63-1 안의 첫 번호를 고른다 (범위 밖은 건너뜀, 없으면 None) |
| `app/agent/intent.py` | `extract_keyword` | 68-78 | 규칙 검색용 핵심어 : 불용어 · `#숫자` 를 빼고 토큰 끝 조사 한 글자를 떼어, 가장 긴 후보를 최대 100자로 |

### 필수 tool 보장과 규칙 호출

| 파일 | 함수 | 줄 | 역할 |
|---|---|---|---|
| `app/agent/graph.py` | `_required` | 58-61 | 유형별 필수 tool (글 번호 없는 댓글 요약은 `search_posts`) |
| `app/agent/graph.py` | `_rule_attempts` | 64-65 | 이미 규칙으로 시도한 tool 들 (필수 tool 마다 규칙 시도는 한 번) |
| `app/agent/graph.py` | `_related_ids` | 68-77 | 초안 점검의 관련 글 번호 (성공한 `detect_duplicate` 결과에서 점수 ≥ 문턱, 앞 2개. 결과 전이면 None) |
| `app/agent/graph.py` | `_pending_related_ids` | 80-87 | 관련 글 중 조회 성공도 규칙 시도도 없는 글 |
| `app/agent/graph.py` | `_budget_calls` | 90-99 | LLM 호출에 쓸 단계 = max(0, 남은 단계 − 성공도 규칙 시도도 없는 필수 tool 수 − 관련 글 조회 몫 0/1). 필수 tool 첫 시도를 먼저 남긴다 |
| `app/agent/graph.py` | `_rule_calls` | 102-130 | 규칙 호출 만들기. 초안 점검은 `detect_duplicate` 먼저, 그다음 남은 필수 tool → 관련 글 `get_post` |

### 저장 안전 장치 (LLM 응답을 상태에 넣기 전)

| 파일 | 함수 | 줄 | 역할 |
|---|---|---|---|
| `app/agent/graph.py` | `_out_of_int64` | 133-155 | tool 인자 안의 64비트 밖 정수 · 순환 참조 찾기 (dict 키 · set 포함) |
| `app/agent/graph.py` | `_can_checkpoint` | 158-163 | 체크포인트 직렬화기로 저장 가능 여부를 본다 (어떤 예외든 저장 불가) |
| `app/agent/graph.py` | `_checkpoint_selection` | 166-201 | 메시지가 통째로 저장되지 않으면 필드(와 `additional_kwargs` 키)를 하나씩 붙여 저장되는 것만 남긴다. 서명 키도 저장 가능할 때 남는다 |

### tool 실행 · 검색 · 답변의 바닥

| 파일 | 함수 | 줄 | 역할 |
|---|---|---|---|
| `app/mcp/client.py` | `open_session` | 11-15 | Agent 가 쓰는 메모리 MCP 클라이언트 세션 |
| `app/mcp/registry.py` | `call_tool` | 130-145 | MCP tool 공통 입구 : `_execute` 호출 → 예외를 오류 코드로 변환 → 호출 로그 |
| `app/mcp/registry.py` | `_execute` | 91-107 | 이름으로 tool 을 찾고 입력을 pydantic 으로 검증한 뒤 실행 |
| `app/mcp/tools.py` | `_search_draft` | 119-121 | 초안 tool 이 RAG 검색을 다시 쓰는 곳 |
| `app/mcp/tools.py` | `search_posts` | 82-102 | 키워드 · 태그 · 기간 검색 |
| `app/mcp/tools.py` | `summarize_thread` | 113-116 | 글 + 댓글 요약 (안에서 `get_post` 를 부른 뒤 Gemini 생성) |
| `app/mcp/tools.py` | `get_post` | 105-110 | 글 + 댓글 조회 |
| `app/agent/graph.py` | `build_graph` 안 `compose` | 416-438 | 필요하면 규칙 `search_posts` 를 한 번 실행 · 기록한 뒤 `compose_answer` 를 부른다 |
| `app/agent/compose.py` | `needs_search_fallback` | 32-37 | 질문 답변에서 `rag_ask` · `search_posts` 가 모두 성공하지 않았는지 본다 (실제 대체 검색에는 남은 단계와 핵심어도 필요) |
| `app/agent/compose.py` | `_tool_results` | 17-29 | ToolMessage 에서 성공한 tool 의 최신 결과와 조회한 글을 모은다 |
| `app/agent/compose.py` | `_write_with_llm` | 92-110 | 개선 제목 · 안내문을 LLM 구조화 출력으로 쓰고, 실패하면 대체 제목 · 규칙 문장을 돌려준다 (`duplicate_check` 는 안내문만 쓴다) |

### 색인 (오프라인, RAG 준비)

| 파일 | 함수 | 줄 | 역할 |
|---|---|---|---|
| `app/rag/store.py` | `build_index` | 40-91 | 글 목록으로 chunk 를 만들고 임베딩해 Chroma 컬렉션(cosine)을 새로 만든다 |
| `app/rag/documents.py` | `build_chunks` | 58-68 | 글마다 문서를 만들고 잘라 chunk 목록으로 |
| `app/rag/documents.py` | `post_to_document` | 1-22 | 글(제목 · 태그 · 본문 · 댓글)을 검색 문서로 |
| `app/rag/documents.py` | `chunk_text` | 25-55 | 본문 · 댓글 조각을 최대 500자 · 겹침 100자로 자른다 (제목 · 태그 머리말은 자른 뒤 붙인다) |
| `app/rag/embeddings.py` | `embed_texts` | 27-52 | Gemini 임베딩 (배치 · 정규화 · 문서/질문 종류) |
