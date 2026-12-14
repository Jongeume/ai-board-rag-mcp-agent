# 16주차 구현 문서 · AI 게시판 도우미

과제 원본 : `D:/ObsidianVaults/크래프톤정글/주차 학습/16주차/W16 과제요구사항.md` (11절 1주 진행 흐름 기준으로 Day 를 나눴다)

작은 게시판(Flask + SQLite + HTML/JS) 위에 RAG(Chroma + Gemini 임베딩) · MCP(FastMCP tool 5개) · Agent(LangGraph `StateGraph`)를 붙였다. 글쓰기 화면의 **AI로 점검** 이 통합 시나리오다. Agent 가 MCP tool 을 골라 부른다. 실행기는 유형별 필수 tool 몫의 단계를 예약하고, LLM 이 고른 호출이 남지 않으면 조건에 따라 규칙 호출을 만든다. 규칙만으로 가면 `detect_duplicate` → `suggest_tags` 순서이고 문턱을 넘은 미처리 관련 글이 있으면 뒤에 `get_post` 를 붙이며, LLM 이 고르면 호출과 순서가 달라질 수 있다. 초안 tool `detect_duplicate` · `suggest_tags` 는 RAG 의 임베딩과 Chroma 검색을 다시 쓴다 (RAG 질의응답 `rag_ask` 는 게시판 질문 유형에서 쓴다).

## Day 문서

| Day | 과제 11절 목표 | 문서 |
|---|---|---|
| 1 | 게시판 웹앱 기본 구현 | [day1-board.md](day1-board.md) |
| 2 | LLM API 연결과 RAG 준비 | [day2-llm-rag-prep.md](day2-llm-rag-prep.md) |
| 3 | RAG 질의응답 구현 | [day3-rag-qa.md](day3-rag-qa.md) |
| 4 | MCP tool 구현 | [day4-mcp-tools.md](day4-mcp-tools.md) |
| 5 | Agent 와 통합 시나리오 | [day5-agent.md](day5-agent.md) |

흐름 학습용 핵심 로직 코드 목록(파일 · 함수 · 줄 범위)은 [core-logic.md](core-logic.md) 에 있다.

Day 1~2 의 수동 확인표(통과 기준만 있고 결과 칸은 비어 있다)는 [docs/flow/day1-2.md](../flow/day1-2.md), Day 3~5 의 실제 시연 점수 · 로그 기록은 [docs/flow/day3-5.md](../flow/day3-5.md) 와 [README](../../README.md) 에 있다.

## 전체 구조

```mermaid
flowchart TB
    subgraph web["브라우저 (static/)"]
        L["/ 목록<br/>list.js"]
        P["/posts/&lt;id&gt; 상세<br/>post.js · AI 요약"]
        N["/new 작성<br/>new.js · AI로 점검"]
        AS["/assistant 도우미<br/>assistant.js"]
    end

    subgraph flask["Flask (app/)"]
        PB["posts.py<br/>/api/posts..."]
        AB["ai_api.py<br/>/api/rag/ask · /api/agent/run"]
        SUM["summary.py"]
        LLM["llm.py · generate"]
    end

    subgraph rag["RAG (app/rag/)"]
        DOC["documents.py<br/>문서 · chunk"]
        EMB["embeddings.py<br/>embed_texts"]
        ST["store.py<br/>build_index · search"]
        ASK["ask.py<br/>answer_question"]
    end

    subgraph mcp["MCP (app/mcp/)"]
        SRV["server.py · BoardMCP"]
        REG["registry.py · call_tool"]
        TL["tools.py · tool 5개"]
    end

    subgraph agent["Agent (app/agent/)"]
        RUN["run.py · run_request"]
        GR["graph.py · StateGraph"]
        INT["intent.py · route"]
        CMP["compose.py · compose_answer"]
    end

    DB[("SQLite<br/>instance/board.db")]
    CH[("Chroma<br/>data/chroma")]
    GEM["Gemini"]
    LOGS[("data/logs/*.jsonl")]

    L & P & N --> PB
    P --> PB --> SUM --> LLM --> GEM
    AS --> AB
    N --> AB
    PB --> DB
    AB -->|"rag/ask"| ASK
    AB -->|"agent/run"| RUN --> GR
    GR --> INT
    GR --> CMP
    GR -->|"메모리 MCP 세션"| SRV --> REG --> TL
    GR -->|"rag_ask"| ASK
    TL --> DB
    TL --> ST
    TL -->|"초안 tool 질문 임베딩"| EMB
    TL -->|"summarize_thread"| LLM
    GR -->|"채팅 모델 : 분류 · tool 선택 · 답변 작성"| GEM
    ASK --> EMB --> GEM
    ASK --> ST --> CH
    ASK --> LLM
    REG --> LOGS
    GR --> LOGS
    DOC --> ST
```

## 데이터 흐름

### 색인 (오프라인)

```mermaid
flowchart LR
    A["seed/posts.json"] -->|"scripts/seed.py"| B[("SQLite")]
    B -->|"list_posts_full"| C["post_to_document<br/>제목 · 태그 · 본문 · 댓글"]
    C --> D["chunk_text<br/>본문 · 댓글 조각 최대 500자 · 겹침 100자<br/>→ 조각마다 제목 · 태그 머리말 붙이기"]
    D -->|"scripts/build_index.py"| E["Gemini 임베딩<br/>RETRIEVAL_DOCUMENT, 768차원 요청"]
    E --> F[("Chroma 컬렉션 posts<br/>cosine")]
    D -->|"scripts/build_docs.py"| G["data/rag_docs.jsonl"]
```

### 질문 (온라인)

```mermaid
flowchart LR
    Q["질문"] --> E["Gemini 질문 임베딩"]
    E --> S["Chroma 에서 최대 4k 개 chunk 조회<br/>거리순으로 글마다 가장 가까운 chunk → 최대 k 개 글"]
    S --> T{"점수 ≥ RAG_MIN_SCORE (기본 0.67)<br/>context ≤ 4,000자"}
    T -->|"근거 있음"| G["Gemini 답변<br/>(프롬프트로 글 #ID 인용을 요청)"]
    T -->|"통과한 근거 없음"| N["근거가 부족합니다 + 빈 sources<br/>(답변 생성 호출 안 함)"]
    G --> R["answer + sources<br/>(context 에 넣은 글의 ID · 제목 · 점수)"]
```

### Agent 한 번 실행

```mermaid
flowchart LR
    R["요청 · 초안 · mode · post_id"] --> C["classify"]
    C --> T["select_tool"]
    T -->|"호출"| X["run_tools<br/>(MCP tool · rag_ask)"]
    X --> K["check_result"]
    K -->|"계속"| T
    K -->|"max_steps 도달 (API 6)"| O["compose"]
    T -->|"호출 없음"| O
    O --> A["answer + result + tools_used + failures + steps"]
    C & T & X & K & O -.-> LOG["agent_runs.jsonl"]
    X -.->|"MCP 레지스트리까지 간 호출만"| TLOG["tool_calls.jsonl"]
    O -.->|"대체 search_posts 가 레지스트리에 닿은 경우 (agent 로그에는 run_tools · check_result 줄)"| TLOG
```

## API

| 메서드와 경로 | 기능 | Day |
|---|---|---|
| `GET /api/posts` | 게시글 목록 | 1 |
| `GET /api/posts/<id>` | 글과 댓글 상세 | 1 |
| `POST /api/posts` | 게시글 작성 | 1 |
| `POST /api/posts/<id>/comments` | 댓글 작성 | 1 |
| `POST /api/posts/<id>/summary` | 글과 댓글 요약 | 2 |
| `POST /api/rag/ask` | 게시판 근거로 답변 | 3 |
| `POST /api/agent/run` | 자연어 요청 또는 초안 점검 (`mode: "check"`) | 5 |

## 실행 방법

저장소 루트에서 Python 3.13. `.env.example` 을 `.env` 로 복사하고 `GEMINI_API_KEY` 를 넣는다.

```powershell
python -m venv .venv
.venv/Scripts/python -m pip install -r requirements.txt
.venv/Scripts/python scripts/seed.py
.venv/Scripts/python scripts/build_index.py
.venv/Scripts/python run.py
```

- 주소 : `http://127.0.0.1:5000`
- 보조 스크립트

| 스크립트 | 하는 일 |
|---|---|
| `scripts/seed.py [--reset] [--today YYYY-MM-DD] [--db 경로]` | seed 글 30개 넣기 (`--reset` 은 직접 쓴 글도 지움) |
| `scripts/llm_smoke.py` | Gemini 연결 확인 |
| `scripts/build_docs.py` | chunk 를 `data/rag_docs.jsonl` 로 내보내기 |
| `scripts/build_index.py` | Chroma 색인 다시 만들기 (글 · 댓글을 추가한 뒤에도) |
| `scripts/mcp_demo.py` | stdio MCP 클라이언트로 tool 목록과 호출 결과 출력 |
| `scripts/agent_graph.py` | Agent 그래프를 mermaid 로 출력 |

- 환경 변수 (비우면 괄호 안 기본값) : `GEMINI_MODEL`(`gemini-3.1-flash-lite`) · `GEMINI_EMBED_MODEL`(`gemini-embedding-001`) · `DATABASE_PATH`(`instance/board.db`) · `RAG_INDEX_PATH`(`data/chroma`) · `RAG_MIN_SCORE`(0.67) · `DUP_HIGH`(0.85) · `DUP_MEDIUM`(0.70) · `TOOL_LOG_PATH`(`data/logs/tool_calls.jsonl`) · `AGENT_LOG_PATH`(`data/logs/agent_runs.jsonl`)
- 테스트 (Gemini 는 `tests/fakes.py` 의 가짜로 대신한다)

```powershell
.venv/Scripts/python -m pytest -q
node --test tests/test_new_check.js
```

## 알려진 한계

### 설계상 한계

- 색인은 스냅샷이다. 글 · 댓글을 추가하면 `scripts/build_index.py` 로 컬렉션 전체를 다시 만든다 (바뀐 글만 다시 색인하는 기능은 없다).
- RAG 문턱은 seed 30개와 몇 가지 질문의 실측으로 0.55 에서 0.67 로 올렸다 (`23ddcc7`). 중복 문턱 0.85 · 0.70 은 설계에서 정한 값을 시연에 그대로 썼다. 셋 다 더 다양한 질문으로 다시 평가하지 않았다.
- Gemini 의 응답 지연, 할당량 초과(429), 기타 호출 오류에 따라 결과가 달라진다. Agent 는 분류 · 답변 작성 LLM 이 실패하면 규칙과 대체 문장을 쓰고, tool 선택에서 남은 호출이 없으면 필수 tool 몫의 규칙 호출을 시도한다. 선택 오류와 호출 실패는 `failures` 에, `select_tool` 의 정상적인 규칙 보충은 실행 로그의 `supplemented_tools` 에 남는다 (`compose` 의 대체 `search_posts` 는 `steps` 와 `run_tools` · `check_result` 로그에 남는다). 이때 분류 · 제목 품질은 떨어질 수 있다. AI 요약(`/api/posts/<id>/summary`)과 `/api/rag/ask` 는 대체 경로 없이 `LLMError`(키 없음 · 빈 응답 포함)를 503 으로 돌려준다.
- 과제 8절 tool 중 `create_post_draft` 와 9절 요청 유형 중 운영자 보조 · 주간 리포트는 구현하지 않았다 (tool 5개, 요청 유형 4개 + `check_draft`). 과제 최소 조건(tool 3개, 유형 4개)을 넘는 선택 항목이라 마감 안에 넣지 않았다.
- 규칙 분류(`classify_rules`)는 키워드 기반이라 LLM 분류가 실패한 경우 오분류가 남을 수 있다.
- 필수 tool 은 단계를 미리 예약하는 방식으로 챙긴다. 그래서 LLM 이 고른 호출 중 일부가 단계 예약 때문에 실행되지 않거나 실행 단계에서 차단될 수 있고, 필수 tool 을 규칙으로 다시 부르느라 6단계를 다 쓰면 결과가 완전해도 "최대 반복" 문구가 붙을 수 있다. 예산은 남은 단계 · 보충할 필수 tool 수 · 관련 글 조회 몫으로 계산하므로, 예를 들어 초안 점검의 첫 선택은 3단계(필수 tool 2 + 조회 1)를 예약해 `max_steps` 가 3 이하면 올바른 LLM 호출도 잘린다 (API 는 6 고정).
- `post_id` 필드와 요청 본문의 글 번호가 다르면 필드를 따른다 (`{"request":"#3 글 댓글 요약해줘","post_id":1}` 이면 대상 글 번호는 1 이고, 댓글 요약 호출이 성공하면 #1 을 요약한다). 화면이 명시적으로 준 값을 우선하는 의도된 정책이다.
- 64비트 밖 정수 · 순환 참조 검사, JSON 검사, 체크포인트 검사 중 하나에서 탈락한 LLM 호출은 실행 전에 제거되어 `failures` 에만 남고 `steps` · `ToolMessage` 에는 없다. 호출을 메시지에서 뺐으므로 짝 맞는 `ToolMessage` 를 둘 수 없고 (Gemini 는 호출 · 응답 짝을 요구), 탈락한 인자를 상태(`steps`)에 넣으면 저장 · 비교 단계에서 다시 실패할 수 있기 때문이다.

### 2026-12-14 최종 수정에서 고친 것

초기 검증(critic-1~4), 후속 검증(critic-5~7), 문서 대조에서 나온 지적을 아래 커밋으로 고쳤다. 계획 : `docs/superpowers/plans/2026-12-14-final-fix.md` (Task 1~7).

| 고친 지적 | 커밋 |
|---|---|
| LLM 이 다른 tool 만 고르면 필수 tool 없이 끝나고, `duplicate: null` 인데 `recommendation: "new_post"` 를 주던 문제 | `ed5e7b6` · `0a36c6c` · `8640a23` · `05947b1` |
| 본문의 `#0` · `#큰수` 가 400 이던 문제, "12번 게시글" · "제12번 글" · 전각 숫자 미인식 | `aed1870` (`#숫자` 토큰을 검색 핵심어에서 빼는 것은 `0a36c6c`) |
| dict 키 · set · frozenset 안 큰 정수, 직렬화 불가 객체, 순환 참조로 나던 500. 큰 정수 하나로 thought signature 까지 버리던 문제. 호출을 걸러내면 위치 기반 서명 블록이 다른 호출에 붙을 수 있던 문제 | `bd197e6` · `0a36c6c` |
| 메시지 전체 검사 회귀 테스트의 빈틈 (example · 추가 필드 · 깊은 중첩) | `bd197e6` |
| 글쓰기 화면 "실패한 단계" 표시의 JS 테스트 없음 | `dbb4c33` |
| 같은 id 의 LLM 메시지가 앞 메시지를 덮어써 500 이 나던 문제 | `05947b1` |

독립 검증 기록 : `.ai/runs/final-verify/critic-5.md` ~ `critic-8.md` (구현은 Codex, 검증은 opus-critic). 실제 키 브라우저 시연 : `.ai/runs/final-verify/browser-demo.md` 의 "dbb4c33 뒤" · "0a36c6c 뒤" · "05947b1 (최종 코드) 뒤" 절.

### 남은 한계 (고치지 않음)

| 한계 | 위치 | 이유 |
|---|---|---|
| 옛 형식 위치 기반 서명 블록은 `content` 가 리스트이고 `tool_calls` 에서 빠진 호출이 있을 때 빼지만 (`invalid_tool_calls` 만 비운 경우는 남는다), 실제 Gemini 응답에 이 형식이 오는지는 확인하지 않았다 | `app/agent/graph.py` `_checkpoint_selection` | 가짜 모델로 확인했으며 실제 Gemini 응답으로는 재현하지 않았다 |
| 저장할 수 없는 필드를 버린 메시지 · 서명이 빠진 기록을 실제 Gemini 가 받아 주는지 확인하지 않았다 | `app/agent/graph.py` `_checkpoint_selection` | 실제 Gemini 응답으로 재현한 기록이 없다 (가짜 모델로만 확인) |
| 관련 글 상세 조회(과제 10절 4단계)는 보장이 아니다. 마지막 단계에서 `detect_duplicate` 가 다시 불려 중복 후보가 바뀌거나, 후보가 2개 이상일 때 둘째 후보의 조회가 `get_post` 상한의 마지막 몫을 쓰면 첫 관련 글의 `comment_count` 가 null 일 수 있다 (앞의 경우는 critic-8 무작위 퍼즈 3-3절, 뒤의 경우는 critic-8 4절 N1' 2번에서 재현) | `app/agent/graph.py` `_related_ids` · `execute_calls` | 중복 판단 · 관련 글 목록 · 제목 · 태그는 나온다. 첫 관련 글의 댓글 수가 빠지고, 상세 조회가 상한에 걸리면 차단 이유와 최대 반복 문구도 "실패한 단계" 에 표시될 수 있다. 마감 안에 다시 설계하지 않았다 (critic-8 N1') |
| `detect_duplicate` 가 끝내 실패하면 관련 글 조회 몫 예약과 `get_post` 차단이 헛돈다. 선택 단계에서는 예약 때문에 LLM 호출이 잘릴 수 있고 (잘린 호출은 `steps` · `failures` 에 남지 않는다), 실행 단계에서 상세 조회 몫 때문에 `get_post` 를 차단하면 그 이유가 `failures` 에 남는다 | `app/agent/graph.py` `select_tool` · `execute_calls` | 조회할 관련 글이 없는 경로라 마감 안에 다시 설계하지 않았다 (critic-8 N2') |
| 단계 예약 때문에 막은 호출(`… 몫을 남기기 위해 호출 차단`)과 최대 반복 문구는 결과가 완전해도 "실패한 단계" 로 보인다 | `app/agent/graph.py` `execute_calls` · `record_results` | 내부 가드레일 기록이라 실패와 구분하지 않았다 (critic-8 N3') |
| LLM 이 고른 `rag_ask` 가 실패하면 조건에 따라 규칙으로 한 번 다시 시도하느라 한 단계를 먼저 쓴다 (규칙 시도가 실패하면 다시 시도하지 않는다). 작은 `max_steps` 에서는 단계가 남지 않아 `compose` 의 `search_posts` 후보 대체가 빠질 수 있다. 대체 검색은 `rag_ask` · `search_posts` 가 모두 성공하지 않았고 단계와 검색 핵심어가 남아 있을 때만 시도한다 | `app/agent/graph.py` `compose` | API 는 `max_steps` 6 고정이다 |
| 실행기와 기록기는 최종 선택 메시지에 남은 `additional_kwargs.source` 를 읽고, 키가 없으면 `llm` 을 쓴다 (체크포인트 저장 중 키가 빠지거나 규칙 메시지로 바뀔 수 있다). LLM 응답 메타데이터의 `source` 키가 그대로 남으면 그 값이 `steps.source` 에 기록되고, `llm` 이 아니면 실행 단계의 두 예약 차단(규칙 재시도 몫 · 관련 글 조회 몫)을 건너뛰며, `rules` 이면 규칙 호출처럼 다뤄질 수 있다 (가짜 모델로만 재현) | `app/agent/graph.py` `run_tools` · `record_results` | 실제 Gemini 응답에 이 키가 오는 근거가 없고, 마감 직전 문서 대조(Codex 12회차)에서 발견해 코드는 고치지 않았다 |
| 분류 LLM 이 0 이나 음수 글 번호를 돌려주는 경우는 검사하지 않는다 (큰 쪽만 검사, `RouteDecision` 의 `ge=1` 이 막는다) | `app/agent/intent.py` `route` | 구조화 출력 검증에서 먼저 걸린다 |

검증하지 못한 범위 : 실제 Gemini 의 병렬 tool 호출 개수 · 메시지 id · 큰 정수 응답 여부, classify · compose 의 구조화 출력 경로의 메시지 메타데이터.

## 설계 · 계획 문서

- `docs/superpowers/specs/2026-12-11-board-day1-2-design.md` · `docs/superpowers/plans/2026-12-11-board-day1-2.md` (Day 1~2)
- `docs/superpowers/specs/2026-12-12-rag-mcp-agent-design.md` · `docs/superpowers/plans/2026-12-12-rag-mcp-agent.md` (Day 3~5, 0.2절 "현업안" 결정)
