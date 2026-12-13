# 16주차 구현 문서 · AI 게시판 도우미

과제 원본 : `D:/ObsidianVaults/크래프톤정글/주차 학습/16주차/W16 과제요구사항.md` (11절 1주 진행 흐름 기준으로 Day 를 나눴다)

작은 게시판(Flask + SQLite + HTML/JS) 위에 RAG(Chroma + Gemini 임베딩) · MCP(FastMCP tool 5개) · Agent(LangGraph `StateGraph`)를 붙였다. 글쓰기 화면의 **AI로 점검** 이 통합 시나리오다. Agent 가 MCP tool 을 골라 부른다. 규칙 보충만으로 가면 `detect_duplicate` → 관련 글 `get_post` → `suggest_tags` 순서이고, LLM 이 고르면 호출과 순서가 달라질 수 있다. 초안 tool `detect_duplicate` · `suggest_tags` 는 RAG 의 임베딩과 Chroma 검색을 다시 쓴다 (RAG 질의응답 `rag_ask` 는 게시판 질문 유형에서 쓴다).

## Day 문서

| Day | 과제 11절 목표 | 문서 |
|---|---|---|
| 1 | 게시판 웹앱 기본 구현 | [day1-board.md](day1-board.md) |
| 2 | LLM API 연결과 RAG 준비 | [day2-llm-rag-prep.md](day2-llm-rag-prep.md) |
| 3 | RAG 질의응답 구현 | [day3-rag-qa.md](day3-rag-qa.md) |
| 4 | MCP tool 구현 | [day4-mcp-tools.md](day4-mcp-tools.md) |
| 5 | Agent 와 통합 시나리오 | [day5-agent.md](day5-agent.md) |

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
    C --> D["chunk_text<br/>500자 · 겹침 100자"]
    D -->|"scripts/build_index.py"| E["Gemini 임베딩<br/>RETRIEVAL_DOCUMENT, 768차원 요청"]
    E --> F[("Chroma 컬렉션 posts<br/>cosine")]
    D -->|"scripts/build_docs.py"| G["data/rag_docs.jsonl"]
```

### 질문 (온라인)

```mermaid
flowchart LR
    Q["질문"] --> E["Gemini 질문 임베딩"]
    E --> S["Chroma top-k<br/>글마다 최고 chunk"]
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
    K -->|"6단계"| O["compose"]
    T -->|"호출 없음"| O
    O --> A["answer + result + tools_used + failures + steps"]
    C & T & X & K & O -.-> LOG["agent_runs.jsonl"]
    X -.->|"MCP 레지스트리까지 간 호출만"| TLOG["tool_calls.jsonl"]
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
- Gemini 응답 속도 · 할당량(429 · 503)에 따라 결과가 달라진다. Agent 는 분류 · 답변 작성 LLM 이 실패하면 규칙과 대체 문장을 쓰고, tool 선택이 비거나 실패하면 한 번 규칙으로 보충하며, 실패 이유를 `failures` 에 남긴다. 이때 분류 · 제목 품질은 떨어질 수 있다. AI 요약(`/api/posts/<id>/summary`)과 `/api/rag/ask` 는 대체 경로 없이 `LLMError`(키 없음 · 빈 응답 포함)를 503 으로 돌려준다.
- 과제 8절 tool 중 `create_post_draft` 와 9절 요청 유형 중 운영자 보조 · 주간 리포트는 구현하지 않았다 (tool 5개, 요청 유형 4개 + `check_draft`).
- Agent 의 유형별 필수 tool(`REQUIRED`)은 LLM 프롬프트와 규칙 보충에만 쓰인다. LLM 이 다른 tool 만 계속 고르면 필수 tool 을 부르지 않고 6단계 상한으로 끝날 수 있다 (문서 대조 검증에서 가짜 모델로 초안 점검이 `search_posts` 만 6번 시도하고 200 으로 끝나는 것이 재현됨). 이때 API 결과는 `duplicate: null` 인데도 `recommendation: "new_post"` 를 돌려주고 (문서 대조 4회차에서 재현), 글쓰기 화면은 "중복 점검을 하지 못했습니다" 와 함께 "제안 : 새 글로 올려도 됩니다" 를 표시한다. `answer` 에는 답변 작성 LLM 의 안내문이 들어갈 수 있다.
- 규칙 분류(`classify_rules`)는 키워드 기반이라 LLM 분류가 실패한 경우 오분류가 남을 수 있다.

### 독립 검증에서 남은 낮음 지적 (`.ai/runs/final-verify/`)

마지막 검증(`critic-4.md`, 커밋 `163e478`)의 판정은 PASS-조건부다. 아래는 critic-1~4 의 낮음 지적 가운데 고치지 않고 남은 것이며, 지금 코드에서 그대로인 것만 적었다. 이미 고친 지적(정상 응답 메타데이터 손실, content · `usage_metadata` 큰 정수 500, `#0` 뒤 번호 놓침, `select_tool` 의 같은 실패 문구 중복 기록, README 시연 모델)은 넣지 않았다.

| 지적 | 위치 | 출처 |
|---|---|---|
| `_out_of_int64` 가 dict 키 · set · frozenset 안은 보지 않는다. 그 안에 64비트 밖 정수가 있으면 `/api/agent/run` 이 500 이다. Gemini 응답(JSON)에서는 나오기 어려운 형태다 | `app/agent/graph.py` `_out_of_int64` | critic-4 |
| `_out_of_int64` 가 보는 곳(메시지 `model_dump` 의 dict 값 · list · tuple)에 큰 정수 하나만 있어도 메타데이터 전체(Gemini thought signature 포함)를 버린다. 다음 호출에서 서명이 빠지는데, 실제 Gemini 가 받아 주는지는 확인하지 않았다 | `app/agent/graph.py` `select_tool` 의 `selection = AIMessage(content="", tool_calls=kept)` | critic-4 |
| (참고) 직렬화할 수 없는 객체 · 순환 참조가 `additional_kwargs` 에 있으면 체크포인트 저장에서 500. 검사 중 예외가 나면 메타데이터를 지닌 메시지가 그대로 나간다 | `app/agent/graph.py` `select_tool` · `InMemorySaver` | critic-4 |
| 64비트 밖 인자 때문에 걸러낸 호출은 `ToolMessage` 가 없어 LLM 이 모르고, `steps` 에도 남지 않는다 (`failures` 에만 남음) | `app/agent/graph.py` `select_tool` | critic-2 |
| 요청 본문의 `#큰수`(예 : `#18446744073709551616 TCP 관련 글 찾아줘`)는 일반 질문이어도 400 이다. `#0 #큰수` 처럼 `#0` 뒤에 범위 밖 번호가 와도 400 이다 (`mode` 와 `post_id` 필드가 없거나 null 일 때). 코드 주석의 정책이며, 사용자 승인은 확인되지 않았다 | `app/agent/intent.py` `extract_post_id` · `app/ai_api.py` `agent_run` | critic-2 · critic-3 |
| `post_id` 필드와 요청 본문의 글 번호가 다르면 필드를 따른다 (`{"request":"#3 글 댓글 요약해줘","post_id":1}` → #1 요약). `post_id` 가 null 이면 본문에서 추출한다 | `app/ai_api.py` `agent_run` | critic-1 |
| "12번 게시글", "제12번 글", 전각 "#３" 같은 표기는 정규식으로 글 번호가 잡히지 않는다. 400 은 아니다. 댓글 요약인데 대상 번호를 끝내 얻지 못하면 `search_posts` 로 후보를 찾는다 (LLM 분류가 성공하면 모델이 번호를 따로 돌려줄 수는 있다) | `app/agent/intent.py` `_POST_NUMBER` | critic-2 |
| 옛 형식 서명 사이드카는 tool 호출 위치로 매칭되므로, 호출 ID 기반 서명이 없고 옛 위치 기반 서명만 있을 때, 앞쪽 호출을 걸러내면 남은 호출에 앞 호출의 서명이 붙는다 (고정 버전 4.6.0 에서 합성 메시지로 재현됨, 문서 대조 검증 때). 실제 Gemini 응답에 이 형식이 오는지는 확인하지 않았다 | `langchain_google_genai` 와 `select_tool` 의 호출 걸러내기 | critic-3 |
| 메시지 전체 검사의 회귀 테스트는 `content` · `additional_kwargs` · `response_metadata` · `usage_metadata` 의 한 단계 안 큰 정수를 본다 (`response_metadata` 안 더 깊은 중첩도 테스트하지 않는다). `example` · 정의 밖 추가 필드 · `usage_metadata` 중첩 케이스가 없어, 검사를 필드 목록 방식으로 되돌려도 테스트가 잡지 못할 수 있다 | `tests/test_agent_graph.py` `test_selection_with_huge_int_outside_tool_args_does_not_crash` | critic-4 |
| 글쓰기 화면의 "실패한 단계" 표시(`ai-check-failures`)는 JS 테스트가 확인하지 않는다. `tests/test_new_check.js` 는 제안 적용, 재점검 중 · 요청 실패 시 제안 비우기와 버튼 잠금, 오류 문구, 추천 태그가 없을 때 버튼 상태를 본다 | `static/js/new.js` `showCheck` · `tests/test_new_check.js` | critic-1 |

검증하지 못한 범위 (검증 보고에 적힌 것) : 실제 Gemini 의 큰 정수 응답 여부, 서명이 빠진 기록을 실제 API 가 받는지, classify · compose 의 구조화 출력 경로의 메시지 메타데이터.

## 설계 · 계획 문서

- `docs/superpowers/specs/2026-12-11-board-day1-2-design.md` · `docs/superpowers/plans/2026-12-11-board-day1-2.md` (Day 1~2)
- `docs/superpowers/specs/2026-12-12-rag-mcp-agent-design.md` · `docs/superpowers/plans/2026-12-12-rag-mcp-agent.md` (Day 3~5, 0.2절 "현업안" 결정)
