# Day 4 · MCP tool

[전체 구현 문서](overview.md) · 이전 : [Day 3](day3-rag-qa.md) · 다음 : [Day 5](day5-agent.md)

## 목표

과제 11절 Day 4 : MCP tool 구현.
완료 기준은 "검색 · 상세 조회 · 태그 추천 등 tool 3개가 동작한다" 이다. 과제 8절은 tool 입력값 검증 · 오류 응답 · 호출 로그를 반드시 요구한다.

## 구현한 것

- tool 5개 (`app/mcp/tools.py` 의 `TOOL_DEFINITIONS`)

| tool | 입력 모델 | 하는 일 | 결과 |
|---|---|---|---|
| `search_posts` | `SearchPostsInput` : `keyword`(100자) · `tag`(50자) · `since` · `until`(YYYY-MM-DD) · `limit`(1~20, 기본 10). 넷 중 하나 이상 필수 | 제목 · 본문의 키워드(대소문자 무시), 태그 일치, 작성일 범위로 거르고 최신순 | `id` · `title` · `author` · `tags` · `created_at` 목록 |
| `get_post` | `GetPostInput` : `post_id` (1 ~ 2^63-1) | `repo.get_post` | 글 + 태그 + 댓글. 없으면 `not_found` |
| `summarize_thread` | `GetPostInput` | `get_post` 뒤 Day 2 의 `build_summary_prompt` 로 LLM 요약 | `post_id` · `title` · `summary` |
| `suggest_tags` | `SuggestTagsInput` : `title`(200자) · `body`(5,000자) · `limit`(1~10, 기본 5) | 현재 DB 에 있는 태그만 후보. 초안에 태그 글자가 있으면(둘 다 `casefold` 뒤 부분 문자열 비교) 1점, 유사 글 검색(`k=5`) 결과의 태그 중 DB 태그에 `max(0, 그 글 점수)` 를 더함 | `{"tags": [...]}` 점수순, 같으면 이름순 |
| `detect_duplicate` | `DetectDuplicateInput` : `title`(200자) · `body`(5,000자) · `k`(1~10, 기본 5) | 초안을 질문 임베딩으로 검색, 1위 점수로 수준 판단 | `level`(high · medium · low) · `top_score` · `candidates`(post_id · title · score) |

- 모든 입력 모델은 `strict=True` · `extra="forbid"` 다. 문자열 ID · 모르는 필드는 `invalid_input` 이 된다.
- 레지스트리 `call_tool(name, args, ctx, caller)` (`app/mcp/registry.py`) : 검증 → 실행 → 성공 · 실패 응답 조립 → JSONL 호출 로그
- FastMCP 서버 `build_server` (`app/mcp/server.py`) : 공식 `mcp` SDK 의 `FastMCP` 를 상속한 `BoardMCP`. tool 호출을 모두 레지스트리로 보낸다.
- 연결 두 가지
	- stdio : `scripts/mcp_server.py` (서버) · `scripts/mcp_demo.py` (클라이언트 시연)
	- 프로세스 내부 메모리 : `open_session` (`app/mcp/client.py`). Day 5 의 Agent 가 쓴다.

## 관련 파일

| 파일 | 역할 |
|---|---|
| `app/mcp/tools.py` | 입력 모델 · tool 함수 · `TOOL_DEFINITIONS` · 상한 상수(`MAX_POST_ID` 등) · `PostNotFoundError` |
| `app/mcp/registry.py` | `ToolContext` · `ToolSpec` · `context_from_app` · `context_from_env` · `list_tools` · `call_tool` · `_execute` · `_write_log` |
| `app/mcp/server.py` | `BoardMCP` · `build_server` (tool 5개 등록, 설명은 레지스트리에서 가져옴) |
| `app/mcp/client.py` | `open_session` : `create_connected_server_and_client_session` 으로 메모리 연결 |
| `scripts/mcp_server.py` | `build_server(context_from_env()).run("stdio")` |
| `scripts/mcp_demo.py` | stdio 로 서버를 띄워 tool 목록 · `search_posts(RAG)` · `get_post(1)` · `get_post("x")` 를 출력 |

## 로직 흐름

### 호출 경로

```mermaid
flowchart LR
    subgraph clients["클라이언트"]
        D["scripts/mcp_demo.py<br/>(stdio)"]
        AG["Day 5 Agent<br/>open_session (메모리)"]
        T["테스트<br/>call_tool 직접"]
    end
    D --> S["BoardMCP.call_tool"]
    AG --> S
    S --> R["registry.call_tool"]
    T --> R
    R --> TL["tools.py 의 tool 함수"]
    TL --> DB["SQLite"]
    TL --> CH["Chroma 색인"]
    TL --> G["Gemini (요약 · 임베딩)"]
    R --> LOG["TOOL_LOG_PATH (JSONL)"]
```

- `BoardMCP.call_tool` 은 FastMCP 의 기본 인자 변환을 거치지 않고, 받은 원래 인자를 레지스트리의 엄격한 검증으로 보낸다.
- 결과는 `{"ok": ...}` JSON 을 `TextContent` 하나에 담고, 실패면 `isError=True` 로 표시한다.

### `registry.call_tool` 의 분기

```mermaid
flowchart TD
    A["call_tool(name, args, ctx, caller)"] --> B{"등록된 tool 인가"}
    B -->|"아니오"| E1["unknown_tool"]
    B -->|"예"| C{"args 가 객체인가"}
    C -->|"아니오"| E2["invalid_input : args: 객체여야 합니다"]
    C -->|"예"| D["pydantic model_validate"]
    D -->|"ValidationError"| E3["invalid_input : 필드: 이유; ..."]
    D -->|"통과"| F["handler(inputs, ctx)"]
    F -->|"PostNotFoundError"| E4["not_found"]
    F -->|"LLMError · 색인 없음 · 색인 불일치"| E5["upstream_error"]
    F -->|"그 밖 예외"| E6["internal_error : 서버 오류가 발생했습니다"]
    F -->|"성공"| OK["{ok: true, result}"]
    E1 & E2 & E3 & E4 & E5 & E6 & OK --> L["_write_log : ts · caller · tool · args(200자) · ok · error_code · duration_ms"]
    L --> RET["응답 반환 (로그 쓰기 실패는 응답에 영향 없음)"]
```

- 실패 응답 형식은 `{"ok": false, "error": {"code": ..., "message": ...}}` 하나다.
- 로그의 `caller` 는 연결마다 다르다 : stdio 서버 `mcp`, Agent `agent`, 테스트 기본값 `test`.

### `detect_duplicate` · `suggest_tags`

```mermaid
flowchart TD
    A["초안 text = 제목 + 빈 줄 + 본문 (제목 없으면 본문)"] --> B["ctx.embed([text], 'query')"]
    B --> C["store.search (Day 3 와 같은 검색)"]
    C --> D{"tool"}
    D -->|"detect_duplicate"| E0{"검색 결과가 있나"}
    E0 -->|"없음"| L0["low, top_score 0.0, 후보 없음"]
    E0 -->|"있음"| E{"1위 점수 >= DUP_HIGH (0.85)"}
    E -->|"예"| H["high"]
    E -->|"아니오"| E2{"1위 점수 >= DUP_MEDIUM (0.70)"}
    E2 -->|"예"| M["medium"]
    E2 -->|"아니오"| L["low"]
    D -->|"suggest_tags"| T1["현재 DB 의 모든 태그 점수 = 초안에 태그 글자가 있으면 1, 없으면 0"]
    T1 --> T2["검색된 글의 태그 중 DB 태그에 + max(0, 그 글 점수)"]
    T2 --> T3["0점 초과만 점수순 · 이름순, limit 개"]
```

- 문턱은 `ToolContext` 의 `dup_high` · `dup_medium` 이고, 앱 설정 `DUP_HIGH` · `DUP_MEDIUM` 에서 온다. 숫자가 아니거나 무한대면 기본값을 쓴다.

## 실행 · 확인 방법

`scripts/seed.py` 로 DB 를 준비한 뒤 실행한다. 데모의 세 호출(`search_posts` · `get_post` · 잘못된 `get_post`)은 SQLite 만 쓰거나 입력 검증에서 끝나므로 Chroma 색인은 필요 없다 (`suggest_tags` · `detect_duplicate` 를 부를 때는 색인이 필요하다). 시연 스크립트는 `TOOL_LOG_PATH`(기본 `data/logs/tool_calls.jsonl`)에 로그를 쓴다.

```powershell
.venv/Scripts/python scripts/mcp_demo.py
```

- 기대 출력 : `도구 목록` 아래 tool 5개, `search_posts {"keyword": "RAG"}` 결과, `get_post {"post_id": 1}` 의 글과 댓글, `get_post {"post_id": "x"}` 의 `invalid_input`.
- 호출 로그 : `data/logs/tool_calls.jsonl` 의 마지막 줄들에서 `caller` · `tool` · `ok` · `error_code` 를 본다.
- 관련 테스트

```powershell
.venv/Scripts/python -m pytest -q tests/test_mcp_tools.py tests/test_mcp_server.py
```

## 관련 커밋

| 커밋 | 내용 |
|---|---|
| `176846f` | Task 0 `mcp` SDK 버전 고정과 SDK 사용법 확인 결과 반영 (지금 `requirements.txt` 의 버전은 `cf21603` 에서 바뀐 `mcp==1.30.0`) |
| `80fa4a9` | MCP tool 레지스트리 (pydantic 입력 검증 · 오류 응답 · 호출 로그)와 `search_posts` · `get_post` |
| `2a2deb6` | `summarize_thread` · `suggest_tags` · `detect_duplicate` tool |
| `67c968a` | FastMCP 서버 (레지스트리 검증 경유) · 메모리 클라이언트 · stdio 데모 |
| `5e92386` | Agent 호출 가드레일과 초안 점검 검증 보강 (tools · server 의 초안 본문 상한 5,000 을 `DRAFT_BODY_MAX_LENGTH` 상수로 묶음) |
| `a351318` | MCP 입력 상한 : `post_id` 2^63-1, `title` · `tag` 길이 (Agent 쪽 수정과 같은 커밋) |

설계 · 계획 : `docs/superpowers/specs/2026-12-12-rag-mcp-agent-design.md` 4절 · `docs/superpowers/plans/2026-12-12-rag-mcp-agent.md`
