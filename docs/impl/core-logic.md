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
    K -->|"6단계"| P["compose"]
    S -->|"호출 없음"| P
```

| 순서 | 파일 | 함수 | 줄 | 역할 |
|---|---|---|---|---|
| 1 | `app/ai_api.py` | `agent_run` | 82-112 | `/api/agent/run` 입구. 입력 검사 뒤 `post_id` 필드가 없으면 본문에서 글 번호를 뽑아 `run_request` 로 넘긴다 |
| 2 | `app/agent/run.py` | `run_request` | 7-20 | 채팅 모델을 만들고(실패하면 모델 없이) 그래프를 한 번 돌려 API 결과 dict 로 바꾼다 |
| 3 | `app/agent/graph.py` | `run_graph` | 461-490 | 메모리 MCP 세션을 열어 tool 5개 + 로컬 `rag_ask` 를 싣고 그래프를 실행한다. 반복 상한을 넘으면 그때까지 상태로 마무리 |
| 4 | `app/agent/graph.py` | `build_graph` 의 노드 · 간선 조립 | 440-458 | 5개 노드와 두 조건 간선(호출 유무 · `max_steps` 도달)으로 Agent 루프를 만든다 |
| 5 | `app/agent/graph.py` | `REQUIRED` · `TOOL_LIMIT` | 28-35 | 요청 유형별 필수 tool 표와 tool 별 실행 상한(3) |

## ② 큰 덩어리

### 요청 분류

| 파일 | 함수 | 줄 | 역할 |
|---|---|---|---|
| `app/agent/graph.py` | `build_graph` 안 `classify` | 233-239 | 그래프 첫 노드. `route` 결과를 상태에 넣고 로그를 남긴다 |
| `app/agent/intent.py` | `route` | 81-118 | `mode=check` 면 바로 `check_draft`, 아니면 LLM 구조화 출력(`RouteDecision`)으로 분류하고 실패하면 규칙 분류로 떨어진다 |
| `app/agent/intent.py` | `classify_rules` | 46-65 | 키워드 규칙 분류 (댓글 요약 → 중복 확인 → 질문 답변 → 글쓰기 보조 순) |

### LLM 의 tool 선택과 실행 (가드레일 포함)

| 파일 | 함수 | 줄 | 역할 |
|---|---|---|---|
| `app/agent/graph.py` | `build_graph` 안 `select_tool` | 241-334 | LLM 에게 tool 을 고르게 하고(273), 위험한 호출을 거르고(278-), 필수 tool 몫 단계를 남겨 자르고(304-), 남은 호출이 없으면 규칙 호출로 대신한다(316-) |
| `app/agent/graph.py` | `build_graph` 안 `execute_calls` | 336-382 | 호출마다 가드레일을 거쳐 실행 : 같은 호출 반복 차단(349) · tool 별 상한 · 규칙 재시도 몫 보호 · 댓글 요약 대상 글 검사 → `_tool_response`(365) |
| `app/agent/graph.py` | `build_graph` 안 `record_results` | 388-409 | 실행 결과를 `steps` · `tools_used` · `failures` 에 기록하고, 상한에 닿았는데 실패 · 미완료 필수 tool 이 있으면 최대 반복 문구를 남긴다 |
| `app/agent/graph.py` | `_tool_response` | 212-227 | tool 하나를 실제로 부르고 응답을 `{"ok": ...}` 형식으로 맞춘다 (LLM · 색인 예외 → `upstream_error`) |

### 검색과 답변 생성 (RAG)

| 파일 | 함수 | 줄 | 역할 |
|---|---|---|---|
| `app/rag/ask.py` | `answer_question` | 12-54 | 질문 임베딩 → top-k 검색 → 문턱 통과 글만 context(4,000자) → Gemini 답변 + 출처. 근거가 없으면 "근거가 부족합니다" |
| `app/rag/store.py` | `search` | 94-136 | Chroma 에서 이웃 chunk 를 찾아 글마다 가장 가까운 chunk 하나만 남기고 점수(1 − 거리)를 붙인다 |
| `app/ai_api.py` | `rag_ask` | 25-48 | `/api/rag/ask` 입구 (AI 도우미 화면의 질의응답) |

### "AI로 점검" 의 중복 판단 · 제안 조립

| 파일 | 함수 | 줄 | 역할 |
|---|---|---|---|
| `app/mcp/tools.py` | `detect_duplicate` | 140-154 | 초안으로 검색해 1위 점수로 중복 수준(high ≥ 0.85, medium ≥ 0.70, low)과 후보를 낸다 |
| `app/mcp/tools.py` | `suggest_tags` | 124-137 | 초안에 들어 있는 기존 태그 + 비슷한 글의 태그에 점수를 더해 추천 태그를 고른다 |
| `app/agent/compose.py` | `compose_answer` | 113-166 | tool 결과에서 유형별 `result` 를 코드로 조립하고 답변 끝에 사용한 tool · 실패한 단계 줄을 붙인다. `check_draft` 는 중복 결과 + 개선 제목 + 추천 태그 (141-) |
| `app/agent/compose.py` | `_duplicate_parts` | 51-65 | 중복 결과 → `duplicate` · `related_posts`(댓글 수 포함) · `recommendation`(comment / new_post / 점검 실패면 null) · `target_post_id` |

## ③ 세부

### 분류 · 글 번호 · 핵심어

| 파일 | 함수 | 줄 | 역할 |
|---|---|---|---|
| `app/agent/intent.py` | `extract_post_id` | 35-43 | `#N` · `N번 글` · `제N번 글` 에서 1 ~ 2^63-1 안의 번호만 고른다 (범위 밖은 건너뜀) |
| `app/agent/intent.py` | `extract_keyword` | 68-78 | 규칙 검색용 핵심어 : 불용어 · 조사 · `#숫자` 를 빼고 가장 긴 단어 |

### 필수 tool 보장과 규칙 호출

| 파일 | 함수 | 줄 | 역할 |
|---|---|---|---|
| `app/agent/graph.py` | `_required` | 58-61 | 유형별 필수 tool (글 번호 없는 댓글 요약은 `search_posts`) |
| `app/agent/graph.py` | `_rule_attempts` | 64-65 | 이미 규칙으로 시도한 tool 들 (필수 tool 마다 규칙 시도는 한 번) |
| `app/agent/graph.py` | `_related_ids` · `_pending_related_ids` | 68-87 | 초안 점검의 관련 글 번호(점수 ≥ 문턱, 앞 2개)와 그중 아직 조회하지 않은 글 |
| `app/agent/graph.py` | `_budget_calls` | 90-99 | LLM 호출에 쓸 단계 = 남은 단계 − 미완료 필수 tool 수 − 관련 글 조회 몫. 필수 tool 첫 시도를 먼저 남긴다 |
| `app/agent/graph.py` | `_rule_calls` | 102-130 | 규칙 호출 만들기. 초안 점검은 `detect_duplicate` 먼저, 그다음 남은 필수 tool → 관련 글 `get_post` |

### 저장 안전 장치 (LLM 응답을 상태에 넣기 전)

| 파일 | 함수 | 줄 | 역할 |
|---|---|---|---|
| `app/agent/graph.py` | `_out_of_int64` | 133-155 | tool 인자 안의 64비트 밖 정수 · 순환 참조 찾기 (dict 키 · set 포함) |
| `app/agent/graph.py` | `_can_checkpoint` · `_checkpoint_selection` | 158-201 | 체크포인트 직렬화기로 저장 가능 여부를 보고, 안 되는 필드만 버려 Gemini thought signature 를 지킨다 |

### tool 실행 · 검색 · 답변의 바닥

| 파일 | 함수 | 줄 | 역할 |
|---|---|---|---|
| `app/mcp/client.py` | `open_session` | 11-15 | Agent 가 쓰는 메모리 MCP 클라이언트 세션 |
| `app/mcp/registry.py` | `_execute` · `call_tool` | 91-107 · 130-145 | MCP tool 공통 입구 : 입력 검증(pydantic) → 실행 → 오류 코드 변환 → 호출 로그 |
| `app/mcp/tools.py` | `_search_draft` | 119-121 | 초안 tool 이 RAG 검색을 다시 쓰는 곳 |
| `app/mcp/tools.py` | `search_posts` · `get_post` · `summarize_thread` | 82-116 | 키워드 · 태그 · 기간 검색, 글 + 댓글 조회, 글 + 댓글 요약 |
| `app/agent/compose.py` | `_tool_results` | 17-29 | ToolMessage 에서 성공한 tool 의 최신 결과와 조회한 글을 모은다 |
| `app/agent/compose.py` | `_write_with_llm` | 92-110 | 개선 제목 · 안내문을 LLM 구조화 출력으로 쓰고, 실패하면 대체 제목 · 규칙 문장 |
| `app/agent/compose.py` | `needs_search_fallback` · `build_graph` 안 `compose` | 32-37 · 416-438 | 질문 답변에서 `rag_ask` · `search_posts` 가 모두 실패하면 규칙 `search_posts` 후보라도 싣는다 |

### 색인 (오프라인, RAG 준비)

| 파일 | 함수 | 줄 | 역할 |
|---|---|---|---|
| `app/rag/documents.py` | `post_to_document` · `chunk_text` · `build_chunks` | 1-68 | 글(제목 · 태그 · 본문 · 댓글)을 문서로 만들고 500자 · 겹침 100자로 자른다 |
| `app/rag/embeddings.py` | `embed_texts` | 27-52 | Gemini 임베딩 (배치 · 정규화 · 문서/질문 종류) |
| `app/rag/store.py` | `build_index` | 40-91 | chunk 임베딩을 Chroma 컬렉션(cosine)에 새로 만든다 |
