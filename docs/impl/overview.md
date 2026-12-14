# 16주차 구현 문서 · AI 게시판 도우미

과제 원본 : `D:/ObsidianVaults/크래프톤정글/주차 학습/16주차/W16 과제요구사항.md` (11절 1주 진행 흐름 기준으로 Day 를 나눴다)

작은 게시판(Flask + HTML/JS) 위에 RAG(Gemini 임베딩 + **pgvector**) · MCP(FastMCP tool 5개) · Agent(LangGraph `StateGraph`)를 붙였다. 게시판 데이터와 검색 색인은 **PostgreSQL 하나**에 있다. 글 · 댓글을 저장하면 같은 트랜잭션에서 **색인 작업**이 등록되고, 별도 워커(`scripts/worker.py`)가 그 글만 다시 임베딩한다.

Agent 는 **목표 검사 루프**다. 요청 유형마다 채워야 할 "출력 칸" 이 있고, tool 결과를 볼 때마다 빈 칸 · 최근 실패 · 남은 반복을 LLM 에게 알린다. 무엇을 부를지는 LLM 이 고르고, 반복 8회 안에 못 채운 칸은 "확인하지 못함" 으로 보고한다. LLM 이 실패해 tool 시도가 0회일 때만 유형별 기본 tool 을 `fallback` 으로 한 번 부른다. 글쓰기 화면의 **AI로 점검** 이 통합 시나리오다.

## 문서

| 문서 | 내용 |
|---|---|
| [v2.md](v2.md) | 1차 → 2차에서 바뀐 것, 이유(D1~D8 · 주인 결정), 흐름 그림 |
| [core-logic.md](core-logic.md) | 학습용 핵심 로직 목록 (파일:줄 + 한 줄 설명, 2차 코드 기준) |
| [README](../../README.md) | 로컬 실행 순서 · 환경 변수 · CI |
| [day1-board.md](day1-board.md) ~ [day5-agent.md](day5-agent.md) | Day 1~5 (1차) 구현 기록. 저장소 · Agent 루프 설명은 1차 기준이다 |

Day 1~2 의 수동 확인표는 [docs/flow/day1-2.md](../flow/day1-2.md), Day 3~5 의 1차 시연 점수 · 로그는 [docs/flow/day3-5.md](../flow/day3-5.md) 에 있다.

## 전체 구조

```mermaid
flowchart TB
    subgraph web["브라우저 (static/)"]
        L["/ 목록"]
        P["/posts/&lt;id&gt; 상세 · AI 요약"]
        N["/new 작성 · AI로 점검"]
        AS["/assistant 도우미"]
    end

    subgraph flask["Flask (app/)"]
        PB["posts.py · repo.py<br/>글 · 댓글 저장 + 색인 작업 등록"]
        AB["ai_api.py<br/>/api/rag/ask · /api/agent/run"]
        SUM["summary.py · llm.py"]
    end

    subgraph rag["RAG (app/rag/)"]
        ASK["ask.py · answer_question"]
        ST["store.py · search (pgvector SQL)"]
        JOB["jobs.py · enqueue · index_counts"]
    end

    subgraph worker["워커 (scripts/worker.py)"]
        WK["worker.py · Worker<br/>임대 → 임베딩 → 반영"]
        RT["retry.py · 일시/영구 · 백오프"]
    end

    subgraph mcp["MCP (app/mcp/)"]
        SRV["server.py · BoardMCP"]
        REG["registry.py · call_tool"]
        TL["tools.py · tool 5개"]
    end

    subgraph agent["Agent (app/agent/)"]
        GR["graph.py · 목표 검사 루프"]
        SL["slots.py · 출력 칸"]
        CMP["compose.py"]
    end

    DB[("PostgreSQL + pgvector<br/>posts · comments · tags · chunks · index_jobs")]
    GEM["Gemini"]
    LOGS[("data/logs/*.jsonl")]

    L & P & N --> PB
    P --> SUM --> GEM
    N & AS --> AB
    PB --> JOB --> DB
    AB -->|"rag/ask"| ASK
    AB -->|"agent/run"| GR
    GR --> SL
    GR --> CMP
    GR -->|"메모리 MCP 세션"| SRV --> REG --> TL
    GR -->|"rag_ask"| ASK
    TL --> DB
    TL --> ST
    ASK --> ST --> DB
    ASK & TL --> GEM
    WK --> DB
    WK -->|"임베딩"| GEM
    WK --> RT
    GR -->|"분류 · tool 선택 · 답변 작성"| GEM
    REG & GR --> LOGS
```

## 데이터 흐름

### 색인 (작업 대기열)

```mermaid
flowchart LR
    A["글 · 댓글 저장<br/>(웹 요청)"] -->|"한 트랜잭션"| B[("posts.updated_at 갱신<br/>+ index_jobs pending")]
    S["scripts/build_index.py"] -->|"모든 글 등록"| B
    B -->|"1초 폴링 · FOR UPDATE SKIP LOCKED<br/>running · locked_until +5분"| W["워커가 임대"]
    W --> D["글 · 댓글 읽기 (updated_at 기억)<br/>→ chunk (500자 · 겹침 100)<br/>→ Gemini 임베딩 768차원"]
    D -->|"성공 · 임대 유효"| R[("chunks 교체 + indexed_at = 기억한 updated_at<br/>+ done (한 트랜잭션)")]
    D -->|"일시 오류"| Q["pending · next_run_at<br/>2·4·8·16·32초 + 지터 (서버 지연 ≤300초)"]
    D -->|"영구 오류 · 시도 6번"| F["failed + last_error"]
    Q --> W
```

- 색인 대기 글 = `indexed_at IS NULL OR updated_at > indexed_at`. 그중 살아 있는 작업 없이 `failed` 작업이 있는 글은 "색인 실패", 나머지는 "색인 중" (`detect_duplicate` 의 `pending_index_count` · `failed_index_count`).

### 질문 (온라인)

```mermaid
flowchart LR
    Q["질문"] --> E["Gemini 질문 임베딩"]
    E --> S["pgvector : 거리순 chunk 4k 개 (HNSW)<br/>→ 글마다 가장 가까운 chunk 하나<br/>점수 = 1 - 코사인 거리 → 최대 k 개 글"]
    S --> T{"점수 ≥ RAG_MIN_SCORE (0.67)<br/>context ≤ 4,000자"}
    T -->|"근거 있음"| G["Gemini 답변 (글 #ID 인용)"]
    T -->|"통과한 근거 없음"| N["근거가 부족합니다 + 빈 sources<br/>(답변 생성 호출 안 함)"]
    G --> R["answer + sources"]
```

### Agent 한 번 실행

```mermaid
flowchart LR
    R["요청 · 초안 · mode · post_id"] --> C["classify"]
    C --> T["select_tool<br/>(출력 칸 목록을 주고 LLM 이 선택)"]
    T -->|"호출"| X["run_tools<br/>같은 호출 차단 · tool 별 3회"]
    T -->|"빈 칸 있는데 끝내려 함 (1회)"| T
    T -->|"LLM 실패 · 시도 0회"| F["fallback"]
    X --> K["check_result<br/>빈 칸 · 실패 · 남은 반복 알림"]
    K -->|"빈 칸 · 반복 < 8"| T
    K -->|"다 채움 · 반복 8회"| O["compose"]
    T -->|"끝"| O
    F --> O
    O --> A["answer(꼬리말 : 사용한 tool · 실패한 단계)<br/>+ result + tools_used + failures + steps"]
    C & T & X & K & F & O -.-> LOG["agent_runs.jsonl"]
    X & F -.-> TLOG["tool_calls.jsonl"]
```

| 유형 | 출력 칸 (성공한 tool 결과로만 판정) |
|---|---|
| check_draft | 중복 판단(`detect_duplicate`) · 관련 글 상세(문턱 이상 앞 2개의 `get_post`, 0개면 채워짐) · 추천 태그(`suggest_tags`) |
| duplicate_check | 중복 판단 |
| writing_help | 추천 태그 |
| thread_summary | 번호 있음 : 그 글의 `get_post` + `summarize_thread` / 번호 없음 : `search_posts` |
| rag_qa | `rag_ask` 성공, 아니면 `search_posts` 성공 |

## API

| 메서드와 경로 | 기능 | Day |
|---|---|---|
| `GET /api/posts` | 게시글 목록 | 1 |
| `GET /api/posts/<id>` | 글과 댓글 상세 | 1 |
| `POST /api/posts` | 게시글 작성 (+ 색인 작업 등록) | 1 · 2차 |
| `POST /api/posts/<id>/comments` | 댓글 작성 (+ 색인 작업 등록) | 1 · 2차 |
| `POST /api/posts/<id>/summary` | 글과 댓글 요약 | 2 |
| `POST /api/rag/ask` | 게시판 근거로 답변 | 3 |
| `POST /api/agent/run` | 자연어 요청 또는 초안 점검 (`mode: "check"`) | 5 · 2차 |

- `/api` 요청 처리 중 `psycopg.OperationalError` 가 나면 503 `{"error": "데이터베이스에 연결할 수 없습니다. PostgreSQL 이 켜져 있는지 확인하세요"}`, 그 밖의 예외는 500. `/api/agent/run` 은 DB 오류가 MCP tool 의 `internal_error` 로 바뀌어 200 + `failures` 로 나온다. DB 가 꺼진 채로는 앱이 시작되지 않는다 (`create_app` 의 스키마 확인).

## 실행 방법

[README 의 "로컬 실행"](../../README.md#로컬-실행) 을 따른다 : Docker 로 pgvector → `.env` 의 `DATABASE_URL` · `GEMINI_API_KEY` → 스키마 → `scripts/seed.py` → `scripts/build_index.py` → `scripts/worker.py` (별도 터미널) → `run.py` → 테스트 (단위 / 통합).

| 스크립트 | 하는 일 |
|---|---|
| `scripts/seed.py [--reset] [--today YYYY-MM-DD] [--db URL]` | seed 글 30개 넣기 (`--reset` 은 테이블을 다시 만든다) |
| `scripts/build_index.py [--db URL]` | 모든 글의 색인 작업 등록 (임베딩 모델이 바뀌었으면 알림) |
| `scripts/worker.py [--once \| --drain] [--db URL]` | 색인 워커 (기본 1초 폴링) |
| `scripts/agent_smoke.py --out DIR` | 실제 Gemini 로 Agent 3 요청 (CI `smoke` 워크플로가 쓴다) |
| `scripts/llm_smoke.py` · `scripts/mcp_demo.py` · `scripts/agent_graph.py` · `scripts/build_docs.py` | Gemini 연결 확인 · MCP 클라이언트 데모 · 그래프 mermaid 출력 · chunk 내보내기 |

## 알려진 한계

### 1차 한계의 2차 상태

1차 문서(커밋 `05947b1` 의 이 절)의 한계를 2차 코드 기준으로 다시 봤다.

| 1차 한계 | 상태 | 근거 |
|---|---|---|
| 색인은 스냅샷이라 글 · 댓글을 추가하면 `build_index.py` 로 전체를 다시 만든다 | 해결(2차) | D7 작업 대기열 — 저장 트랜잭션에서 등록, 워커가 그 글만 |
| 필수 tool 단계 예약 때문에 LLM 호출이 잘리거나, 결과가 완전해도 "최대 반복" 문구가 붙음 | 해결(2차) | D1 · D5 — 단계 예약 · 규칙 보충 제거, 출력 칸 판정. "최대 반복" 은 빈 칸이 남았을 때만 (`graph.py:379-380`) |
| 관련 글 상세 조회(과제 10절 4단계)가 보장이 아님 (상한의 마지막 몫 · 후보 변경) | 해결(2차) | "관련 글 상세 #id" 가 출력 칸. 못 채우면 "확인하지 못함" 으로 보고 |
| `detect_duplicate` 실패 시 관련 글 조회 몫 예약 · `get_post` 차단이 헛돎 | 해결(2차) | 예약 자체가 없어짐 |
| 예약 차단 · 최대 반복 문구가 결과가 완전해도 "실패한 단계" 로 보임 | 해결(2차) | 예약 차단 없음. 최대 반복 문구는 빈 칸이 있을 때만 |
| LLM 의 `rag_ask` 실패 시 규칙 재시도 · compose 대체 `search_posts` 가 작은 `max_steps` 에서 빠짐 | 해결(2차) | 둘 다 제거. rag_qa 칸은 `rag_ask` 또는 `search_posts` 로 LLM 이 채운다 |
| `additional_kwargs.source` 를 읽어 출처를 정함 (메타데이터 키에 휘둘림) | 해결(2차) | 출처는 실행기가 상태(`steps[].source`)에 직접 기록 (`llm` · `fallback`) |
| 체크포인트 저장 실패 · 저장할 수 없는 필드를 버린 메시지를 Gemini 가 받는지 | 해결(2차) | D5 체크포인터 제거. 이상한 인자는 tool 입력 pydantic 검증(글 번호 1 ~ 2^63-1)과 `_valid_calls` 로 |
| Gemini 지연 · 429 로 결과가 달라짐. AI 요약 · `/api/rag/ask` 는 대체 없이 503 | 남음 (일부 바뀜) | Agent 는 분류 → 규칙, 선택 실패 + 시도 0회 → `fallback`, compose → 대체 문장. 실제 스모크에서 503 · 504 가 빈 칸을 남김 (아래 표) |
| RAG 문턱 0.67 · 중복 문턱 0.85/0.70 을 더 다양한 질문으로 재평가하지 않음 | 남음 | 2차는 Chroma 와 같은 점수(1 − 코사인 거리)라 값을 그대로 씀 |
| `create_post_draft` tool · 운영자 보조 · 주간 리포트 미구현 | 남음 | 과제 최소 조건(tool 3개, 유형 4개)을 넘는 선택 항목 |
| 규칙 분류(`classify_rules`)는 키워드 기반이라 LLM 분류 실패 시 오분류 | 남음 | — |
| `post_id` 필드와 본문 번호가 다르면 필드를 따름 | 남음 (의도) | 화면이 명시한 값을 우선 |
| 걸러진 LLM 호출은 `failures` 에만 남고 `steps` · `ToolMessage` 에 없음 | 남음 | 호출 · 응답 짝(Gemini 요구) 때문 |
| 위치 기반 서명 블록 제거가 실제 Gemini 응답에서 맞는지 확인 안 됨 | 남음 | `graph.py:202-206`. 스모크 6 실행에서 걸러진 호출이 없어 이 경로는 실제로 지나가지 않음 |
| 분류 LLM 의 0 · 음수 글 번호는 따로 검사 안 함 | 남음 | `RouteDecision` 의 `ge=1` 이 먼저 막는다 |

### 2차 남은 한계

검증 기록의 남은 낮은 지적 · 실제 스모크 관찰이다. 높음 · 중간은 각 브랜치에서 고쳤거나 주인이 결정했다.

| 한계 | 위치 | 출처 · 이유 |
|---|---|---|
| Gemini 과부하(503 · 504) 때 Agent 의 LLM 호출(분류 · 선택 · 요약)은 재시도 · 백오프가 없다. 실제 스모크 6 실행 중 3 실행이 빈 칸으로 끝났다 (모두 503 · 504) | `app/agent/graph.py` `select_tool` · `app/llm.py` | `.ai/runs/v2-finish/smoke.md`. 워커만 재시도한다 (D7) |
| 일시 오류로 실패한 호출을 LLM 이 같은 인자로 다시 부르면 같은 호출 차단에 걸려 그 칸이 "더 시도할 수 없음" 이 된다 (스모크 `summarize_thread`) | `graph.py:247-248` · `273-287` | 설계 1.3 대로. 과부하가 풀리면 채울 수 있었던 칸 |
| 칸과 무관한 같은 실패 호출을 LLM 이 반복하면 반복 8회를 다 쓴다 | `graph.py` `check_result` | agent-goal-loop 검증 2차 낮음 2 (Gemini 할당량 · 지연 낭비) |
| 칸이 막힌 이유 문구가 "tool 별 상한" 만 말하고 같은 호출 차단 · 칸 이름은 빠질 수 있다 | `graph.py:362-363` | 같은 기록 낮음 3 |
| 한 번 같은 호출 차단을 받은 tool 은 다른 인자로 시도할 수 있어도 "막힌 tool" 로 센다 | `graph.py:273-287` | 같은 기록 낮음 4 (설계 해석) |
| 모델 예외 뒤 다시 알림은 사용자 턴(`HumanMessage`)이 연달아 들어간다. 실제 Gemini 가 늘 받아 주는지 확인 안 됨 (스모크 시도 2 에서는 다음 호출이 503 이라 판단 불가) | `graph.py:220-222` | 같은 기록 낮음 6 |
| `GraphRecursionError` 경로는 "확인하지 못함" 줄 없이 끝난다 (정상 경로 최대 노드 수 < 상한이라 닿기 어려움) | `graph.py:460-465` | 같은 기록 낮음 7 |
| 대체 경로 호출에는 같은 호출 차단 · tool 별 상한이 구조적으로 걸릴 수 없다 (시도 0회일 때만, 이름이 서로 다름). 입력 검증만 테스트로 입증 | `graph.py:314-350` | fallback-2 검증 낮음 4 |
| 대체 경로 · Agent 그래프 테스트 대부분은 DB 고정물(`ctx`)을 써서 여전히 integration 이다. dev PR 에서는 `full-checks` 라벨을 붙여야 돈다 | `tests/test_agent_graph.py` | fallback-2 검증 중간 1. 2차 마무리에서 DB 없는 테스트만 quick-checks 로 옮김 |
| `_arg_depth` 는 같은 객체를 여러 번 가리키는 인자(DAG)에서 경로 수만큼 돈다. 순환 참조도 "32단 초과" 로 보고된다 | `graph.py:75-90` | pgvector 검증 3차 L1 · L2. 실제 tool 인자는 JSON 파싱 트리라 공유 참조가 없다고 봄 (추정) |
| 한 글의 chunk 가 후보 `4k` 개를 다 차지하면 문턱을 넘는 다른 글이 빠진다 (본문 약 8,000자 이상) | `app/rag/store.py:16-40` | pgvector 검증 1차 M2. Chroma 때와 같은 동작, 계획이 받아들인 한계 |
| `store.build_index` (테스트 · 전체 재생성용) 는 읽기와 스냅숏 사이 몇 ms 틈이 있고, `indexed_at` 을 조건 없이 덮어쓴다 | `app/rag/store.py:64-75` · `101-114` | pgvector 검증 2차 L1 · index-queue 검증 2차. 운영 경로는 워커(`_apply`)라 영향 없음 |
| 테이블이 없을 때(`UndefinedTable`)는 여전히 500, MCP 는 `internal_error`. DB 꺼짐(`OperationalError`)만 503 | `app/__init__.py:85-93` · `app/mcp/registry.py` | pgvector 검증 1차 L1 을 2차 마무리에서 일부만 고침 |
| `--db` 에 URL 이 아닌 문자열을 주면 연결 오류 첫 줄에 그 문자열(비밀번호 포함 가능)이 찍힌다 | `scripts/seed.py` · `build_index.py` · `build_docs.py` | pgvector 검증 1차 L2 (잘못 입력했을 때만) |
| 테스트가 중간에 죽으면 임시 스키마 `t_xxx` 가 남는다 | `tests/conftest.py` `empty_pg_url` | pgvector 검증 1차 L4 |
| `created_at` 은 `TIMESTAMP(0)`, `updated_at` · `indexed_at` · `index_jobs.*` 는 `TIMESTAMPTZ` 로 섞여 있다 | `app/db.py:69-133` | pgvector 검증 1차 L5 |
| 스키마 변경을 기존 DB 에 반영하는 방법(마이그레이션)이 없다 (`seed --reset` 필요) | `app/db.py:146-149` `ensure_schema` | pgvector 검증 1차 L6 |
| 반복 실패로 `failed` 가 된 작업에 묶인 댓글은 다음 쓰기(댓글 · `build_index.py`) 전까지 다시 처리되지 않는다 | `app/rag/worker.py` `_record_failure` | index-queue 검증 2차 (설계 C 의 failed 와 같은 결과, 화면에 "색인 실패 N개") |
| 댓글 `updated_at` 역행 방지(`GREATEST`)를 겹치는 두 트랜잭션으로 재현하는 테스트는 없다 (미래 시각으로 흉내) | `app/repo.py:83-86` | index-queue 검증 2차 |
| 예전 `failed` 뒤 `done` 으로 색인됐는데 살아 있는 작업 없이 낡은 글은 "실패" 로 셀 수 있다 (정상 경로로는 생기지 않음, 추론) | `app/rag/jobs.py:29-46` | index-queue fix-1 검증 3차 |
| `/api` 의 503 은 `psycopg.OperationalError` 전체가 대상이라 `SerializationFailure` · `QueryCanceled` · `DeadlockDetected` 같은 DB 오류에도 "PostgreSQL 이 켜져 있는지 확인" 이라고 안내한다 | `app/__init__.py:89-90` | v2-finish 검증 낮음 2 (대상을 연결 실패로 좁힐지는 주인 판단) |
| 빈 검색어로 `search_posts` 를 건너뛸 때의 로그 줄을 단언하는 테스트가 없다 | `app/agent/graph.py:337` | v2-finish 검증 낮음 3 |
| smoke 워크플로의 `GEMINI_API_KEY` 가 job 단위 env 라 `pip install` · seed 단계에도 보인다 (출력 경로는 없음). 스모크는 빈 칸이 있어도 요청 예외가 없으면 성공 | `.github/workflows/smoke.yml` | v2-finish 검증 2.2-4 · 2.2-6 |
| `agent_smoke.py` 의 반복 수 읽기는 깨진 JSONL 줄에서 스크립트 전체가 멈춘다 | `scripts/agent_smoke.py` `_final_iterations` | v2-finish 검증 낮음 6 |
| "다시 저장하면 색인 중으로" 의 "다시 저장" 은 글 수정 기능이 없어 댓글 또는 `build_index.py` 재실행이다 | 설계 1.3 | index-queue fix-1 검증 3차 (주인 확인 기록 없음) |

검증하지 못한 범위 : 브라우저 시연(2차, 주인 결정 대기), 부하 · 다중 호스트 시계, 실제 Gemini 의 병렬 tool 호출 수 · 위치 기반 서명 블록, 통합 테스트 반복 실행(간헐 실패).

## 설계 · 계획 문서

- `docs/superpowers/specs/2026-12-11-board-day1-2-design.md` · `docs/superpowers/plans/2026-12-11-board-day1-2.md` (Day 1~2)
- `docs/superpowers/specs/2026-12-12-rag-mcp-agent-design.md` · `docs/superpowers/plans/2026-12-12-rag-mcp-agent.md` · `2026-12-14-final-fix.md` (1차)
- `docs/superpowers/specs/2026-12-14-v2-design.md` · `docs/superpowers/plans/2026-12-14-agent-goal-loop.md` · `2026-12-14-pgvector.md` · `2026-12-15-index-queue.md` · `2026-12-15-v2-finish.md` (2차)
