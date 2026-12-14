# 핵심 로직 코드 목록 (학습용, 2차)

흐름을 이해하는 데 필요한 코드만 골랐다. 화면 · 설정 · 입력 검사 같은 주변 코드는 뺐다.
줄 번호는 **2차 마무리 마지막 코드 커밋 `325bde0`** 기준이다 (그 뒤 커밋은 문서만 바꾼다). 바뀐 이유는 [v2.md](v2.md), 전체 구조는 [overview.md](overview.md).

읽는 순서 (탑다운) : ① 전체 흐름 → ② Agent 루프 → ③ 출력 칸 판정 → ④ 대체 경로 → ⑤ 검색(pgvector) → ⑥ 작업 등록 → ⑦ 워커.

## ① 전체 흐름 — `/api/agent/run` 요청이 답이 될 때까지

```mermaid
flowchart LR
    API["agent_run"] --> RUN["run_request"] --> RG["run_graph<br/>MCP 세션 + 그래프"]
    RG --> C["classify"] --> S["select_tool"]
    S -->|"호출"| T["run_tools"] --> K["check_result"]
    K -->|"빈 칸 · 반복 남음"| S
    S -->|"인자 오류만"| K
    S -->|"다시 알림 1회"| S
    S -->|"LLM 실패 · 시도 0회"| F["fallback"] --> P
    K -->|"다 채움 · 반복 8회"| P["compose"]
    S -->|"끝"| P
```

| 파일:줄 | 이름 | 한 줄 설명 |
|---|---|---|
| `app/ai_api.py:83-112` | `agent_run` | API 입구. 입력 검사 뒤 글 번호를 정해 `run_request` 로 넘긴다 |
| `app/agent/run.py:7-20` | `run_request` | 채팅 모델을 만들고(실패하면 그 이유를 `model_error` 로) 그래프를 한 번 돌려 API 결과 dict 로 바꾼다. 반복 상한 기본 8 |
| `app/agent/graph.py:435-466` | `run_graph` | 메모리 MCP 세션을 열어 tool 5개 + 로컬 `rag_ask` 를 싣고 `astream` 으로 실행해 마지막 상태를 받는다 (체크포인터 없음, D5) |
| `app/agent/graph.py:440-443` | `run_graph` 안 `rag_ask` | Agent 전용 tool. RAG `answer_question` 을 그대로 부른다 |
| `app/agent/graph.py:410-432` | `build_graph` 끝 | 노드 6개(`classify · select_tool · run_tools · check_result · fallback · compose`)와 조건 간선 두 개로 루프를 조립한다 |
| `app/__init__.py:85-93` | `handle_unexpected_error` | `/api` 의 예외 처리. `psycopg.OperationalError`(DB 꺼짐)는 503 + 안내, 나머지는 500 |

## ② Agent 루프 — 목표 검사 (D1 · D3 · D4)

| 파일:줄 | 이름 | 한 줄 설명 |
|---|---|---|
| `app/agent/graph.py:167-173` | `classify` | `route` 로 요청 유형을 정한다 (`mode=check` + 초안 → `check_draft`, 아니면 LLM 구조화 출력, 실패하면 규칙) |
| `app/agent/intent.py:81-118` | `route` | 위 분류의 본체. 결과에 `route_source`(`mode` · `llm` · `rules`)를 남긴다 |
| `app/agent/graph.py:175-230` | `select_tool` | LLM 에게 "채워야 할 출력 칸" 목록을 프롬프트로 주고 tool 을 고르게 한다(196). 위험한 인자는 거르고(198), tool 없이 끝내려는데 빈 칸이 있으면 한 번만 다시 알린다(220-222) |
| `app/agent/graph.py:93-113` | `_valid_calls` | 인자 중첩 32단 초과 · JSON 으로 저장할 수 없는 인자를 실행 전에 걸러 `failures` 로 |
| `app/agent/graph.py:232-306` | `execute_calls` | 호출마다 가드레일 : 같은 호출 차단(247-248) · tool 별 3회 상한(249-250) · 댓글 요약 대상 글 검사(254-264) → 실행. 실패가 칸을 막으면 "다른 tool 로 채울 수 있음 / 더 시도할 수 없음" 을 붙인다(273-287) |
| `app/agent/graph.py:146-161` | `_tool_response` | tool 하나를 MCP 로 부르고 응답을 `{"ok": ...}` 로 맞춘다 (LLM · 색인 오류 → `upstream_error`) |
| `app/agent/graph.py:308-312` | `run_tools` | LLM 이 고른 호출을 `source="llm"` 으로 실행하고 반복 수를 1 올린다 (반복 1회 = 선택 1번 + 실행) |
| `app/agent/graph.py:352-375` | `check_result` | 빈 칸을 계산한다. 채울 tool 이 모두 막힌 칸은 `unfillable` 로 빼고(357-365), 남은 빈 칸 · 최근 실패 · 남은 반복을 알림 메시지로 tool 결과 **뒤에** 넣는다(370-371) |
| `app/agent/graph.py:64-72` | `_slot_notice` | 그 알림 메시지(빈 칸 · 실패 이유 · 남은 반복)를 만든다 |
| `app/agent/graph.py:398-408` | `after_selection` · `after_check` | 다음 노드 결정. 빈 칸 있고 반복 < 8 이면 다시 `select_tool`, 아니면 `compose` |
| `app/agent/graph.py:377-396` | `compose` | 상한 도달이면 "최대 반복(8회)…" + 빈 칸마다 "확인하지 못함"(379-381). 코드로 보충하지 않는다 (D4) |
| `app/agent/compose.py:111-167` | `compose_answer` | tool 결과로 유형별 `result` 를 코드로 조립하고, 개선 제목 · 안내문만 LLM 이 쓴다. 끝에 꼬리말 |
| `app/agent/compose.py:75-87` | `_footer` · `append_footer` | "사용한 tool: …" 과 "실패한 단계: …" 줄. 대체 경로로 성공한 tool 은 `이름(fallback)` 으로 표시 |

## ③ 출력 칸 판정 — 무엇이 "다 됐다" 인가 (설계 1.2)

| 파일:줄 | 이름 | 한 줄 설명 |
|---|---|---|
| `app/agent/slots.py:43-63` | `slots_for` | 유형별 출력 칸 표. check_draft = 중복 판단 + 관련 글 상세 + 추천 태그, rag_qa = 답변 또는 후보(`rag_ask` 또는 `search_posts`), thread_summary = 글 · 요약(번호 있음) 또는 후보 글 |
| `app/agent/slots.py:27-40` | `_detail_slots` | 마지막 성공한 `detect_duplicate` 의 후보 중 문턱 이상 앞 2개마다 "관련 글 상세 #id" 칸. 0개면 칸 없음(= 채워짐) |
| `app/agent/slots.py:71-75` | `is_filled` | 칸의 tool 중 하나가 (번호가 있으면 그 번호로) **성공**했으면 채워진 것 |
| `app/agent/slots.py:78-80` | `empty_slots` | 아직 안 채워진 칸 목록 |
| `app/agent/slots.py:83-87` | `slot_for_call` | 이 호출이 채우려는 빈 칸 (실패 시 어느 칸을 막는지 알기 위해) |
| `app/agent/graph.py:56-57` | `_open_slots` | 빈 칸 중 `unfillable` 이 아닌 것 = 알림 대상 |

## ④ 대체 경로 — LLM 이 실패해 tool 시도가 0회일 때 (D5 예외, 주인 결정 12-14)

| 파일:줄 | 이름 | 한 줄 설명 |
|---|---|---|
| `app/agent/graph.py:401-402` | `after_selection` 의 조건 | 선택 실패 + `attempts == 0` 일 때만 `fallback` 으로. 인자 오류 · 차단도 시도로 센다 |
| `app/agent/graph.py:128-143` | `_fallback_tool` | 유형별 기본 tool 과 인자 : rag_qa → `rag_ask`, 번호 있는 댓글 요약 → `get_post`, 초안 → `detect_duplicate`/`suggest_tags`, 그 밖 → `search_posts` |
| `app/agent/graph.py:314-321` | `run_fallback_call` | 같은 `execute_calls` (같은 가드레일 · 입력 검증) 를 `source="fallback"` 으로 부르고 JSONL 에 `node=fallback` 줄 |
| `app/agent/graph.py:323-350` | `fallback` | 인자 없으면 로그 한 줄 + 실패 이유(325-328). rag_qa 는 `rag_ask` 가 실패하면 `search_posts` 까지, 검색어가 비면 부르지 않는다(334-339) |
| `app/agent/graph.py:385-392` | `compose` 안 | 첫 줄에 "기본 tool(…)로 대신했습니다 / 시도했지만 실패했습니다" 안내 |

## ⑤ 검색 — pgvector (D6)

| 파일:줄 | 이름 | 한 줄 설명 |
|---|---|---|
| `app/rag/store.py:16-40` | `_SEARCH_SQL` | ① 거리순 chunk 후보 `4k` 개(`embedding <=> q`, HNSW) ② 글마다 가장 가까운 chunk 하나(`DISTINCT ON (post_id)`), 점수 `1 - distance` ③ 제목 · 태그 붙여 점수순 k 개 |
| `app/rag/store.py:117-137` | `search` | 읽기 전용 스냅숏에서 색인 상태 검사(없음 → `IndexMissingError`, 모델 · 차원 불일치 → `IndexMismatchError`) 뒤 위 SQL. `hnsw.ef_search` 를 후보 수 이상으로 |
| `app/db.py:110-120` | `chunks` 테이블 · HNSW | `embedding vector(768)`, `UNIQUE (post_id, chunk_index)`, `vector_cosine_ops` 인덱스 |
| `app/rag/ask.py:10-52` | `answer_question` | 질문 임베딩 → `search` → 문턱(0.67) 통과 글만 context(최대 4,000자) → Gemini 답변 + 출처. 근거 없으면 LLM 을 부르지 않고 "근거가 부족합니다" |
| `app/mcp/tools.py:140-157` | `detect_duplicate` | 색인 대기 · 실패 글 수를 세고(141-143), 초안으로 검색해 1위 점수로 high(≥0.85) · medium(≥0.70) · low |

## ⑥ 작업 등록 — 저장과 같은 트랜잭션 (D7, 설계 2.2-1)

| 파일:줄 | 이름 | 한 줄 설명 |
|---|---|---|
| `app/repo.py:37-64` | `create_post` | 한 트랜잭션에서 글 · 태그 INSERT + `jobs.enqueue`(63). 등록이 실패하면 글도 롤백 |
| `app/repo.py:67-88` | `add_comment` | 댓글 INSERT + `posts.updated_at` 을 단조 증가로 갱신(83-86, `GREATEST(now(), updated_at + 1µs)`) + `jobs.enqueue` |
| `app/repo.py:21-30` | `_write_transaction` | 위 두 함수가 쓰는 트랜잭션 범위 (앞선 읽기의 암묵 트랜잭션까지 커밋) |
| `app/rag/jobs.py:4-8` | `enqueue` | `INSERT … ON CONFLICT (post_id) WHERE status = 'pending' DO NOTHING` — 같은 글 pending 은 하나 |
| `app/db.py:122-133` | `index_jobs` 테이블 | 상태 `pending · running · done · failed`, `attempts · next_run_at · locked_until · last_error`, 부분 유일 인덱스 `index_jobs_one_pending` |
| `app/rag/jobs.py:29-46` | `index_counts` | 색인 대기 글(`indexed_at IS NULL OR updated_at > indexed_at`) 중 살아 있는 작업 없이 `failed` 가 있는 글은 "실패", 나머지는 "색인 중" |
| `app/rag/jobs.py:11-16` | `enqueue_all` | `scripts/build_index.py` 가 쓰는 전체 등록 |

## ⑦ 워커 — 임대 · 반영 · 재시도 (설계 2.2-2 · 3)

| 파일:줄 | 이름 | 한 줄 설명 |
|---|---|---|
| `app/rag/worker.py:48-65` | `_claim` | **임대** : 짧은 트랜잭션에서 실행할 pending(또는 임대가 지난 running) 하나를 `FOR UPDATE SKIP LOCKED` 로 잠가 `running · locked_until = now + 300초 · attempts + 1` 로 바꾸고 커밋 |
| `app/rag/worker.py:67-75` | `_read_post` | 트랜잭션 밖 처리의 시작 : 한 스냅숏에서 글 · 댓글과 그때의 `updated_at` 을 읽는다 |
| `app/rag/worker.py:135-158` | `run_once` | 잡기 → 읽기 → chunk · 임베딩(트랜잭션 밖) → 반영. 예외면 분류해 재시도 또는 실패 기록 |
| `app/rag/worker.py:25-30` | `_Lease.lock` | 내 임대 시각(`locked_until`)이 그대로일 때만 행을 잠근다 — 늦게 돌아온 워커의 결과를 막는 표(fencing token) |
| `app/rag/worker.py:77-104` | `_apply` | **반영** : 한 트랜잭션에서 임대 확인 → `indexed_at` 을 기억한 `updated_at` 으로(더 새 색인이 있으면 건너뜀, 88-92) → 그 글 chunk 교체 → `done`. 끝에 글 행을 잠그고 다시 보아 그 사이 댓글이 있었으면 새 작업 등록(97-103) |
| `app/rag/worker.py:106-133` | `_record_failure` | 기다릴 시간이 없으면 `failed + last_error`. 있으면 `pending · next_run_at = now + wait` 로 재예약(잠들지 않음). 같은 글에 새 pending 이 있으면 이 작업은 "새 작업으로 넘김" 으로 끝낸다 |
| `app/rag/retry.py:32-48` | `classify_error` | 예외 사슬을 따라 일시(429 · 408 · 5xx · 타임아웃 · 연결 · `psycopg.Error`) / 영구(키 없음 · 잘못된 입력 · 그 밖) 를 가른다 |
| `app/rag/retry.py:61-79` | `server_retry_delay` | 서버가 준 `RetryInfo.retryDelay` 또는 `Retry-After` 를 읽는다 (최대 300초, 주인 결정 12-14) |
| `app/rag/retry.py:82-91` | `backoff_delay` · `next_step` | 재시도 n 번째 전 `2**n + 지터` 초, 재시도 5번(시도 6번)을 넘으면 `None` = 실패 |
| `app/rag/worker.py:160-179` | `drain` · `run_forever` | `--drain` 은 idle 까지, 기본은 1초 폴링. `run_forever` 는 DB 오류든 뜻밖의 예외든 한 줄 로그 뒤 계속 돈다 |
