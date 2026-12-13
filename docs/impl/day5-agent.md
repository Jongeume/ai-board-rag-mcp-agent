# Day 5 · Agent 와 통합 시나리오

[전체 구현 문서](overview.md) · 이전 : [Day 4](day4-mcp-tools.md)

## 목표

과제 11절 Day 5 : Agent 와 통합 시나리오.
완료 기준은 "브라우저에서 Agent 가 tool 을 써서 최종 제안을 만든다" 이다. 과제 9절(Agent 필수 항목 · 요청 유형 4가지 이상)과 10절("AI로 점검" 통합 시나리오)이 여기에 들어간다.

## 구현한 것

- `POST /api/agent/run` (`app/ai_api.py` 의 `agent_run`) : 입력 검사 뒤 `run_request` 호출
- LangGraph `StateGraph` Agent (`app/agent/graph.py` 의 `build_graph` · `run_graph`). 노드 5개 : `classify` → `select_tool` → `run_tools` → `check_result` → `compose`
- 요청 분류 (`app/agent/intent.py` 의 `route`) : `mode: "check"` 이고 초안 본문이 있으면 바로 `check_draft`, 그 밖에는 LLM 구조화 출력(`RouteDecision`)이 먼저, 실패하면 키워드 규칙(`classify_rules`)
- 요청 유형 5개와 `REQUIRED` 의 필수 tool. 필수 tool 은 LLM 프롬프트에 알려 주고, 실행기도 직접 챙긴다 : 아직 성공하지 않았고 규칙으로도 시도하지 않은 필수 tool(`pending`) 수만큼 단계를 예약하고(`_budget_calls`), LLM 이 고른 호출이 남지 않으면 남은 단계 안에서 규칙 호출(`_rule_calls`)을 만든다. 필수 tool 마다 규칙 시도는 한 번이다. 규칙 호출을 만들 수 없는 경우(글 번호 없는 댓글 요약인데 요청에 검색 핵심어가 없을 때)와 규칙 시도도 실패한 경우에는 필수 tool 결과 없이 끝난다. 실행기가 유형별로 허용 tool 을 제한하지는 않는다 (LLM 은 다른 tool 도 고를 수 있다)

| 유형 | 뜻 | 필수 tool |
|---|---|---|
| `rag_qa` | 게시판 질문 답변 | `rag_ask` |
| `duplicate_check` | 중복 글 확인 | `detect_duplicate` |
| `writing_help` | 글쓰기 보조 (제목 · 태그) | `suggest_tags` |
| `thread_summary` | 댓글 요약 | `get_post` · `summarize_thread` (글 번호가 없으면 `search_posts`) |
| `check_draft` | 글쓰기 화면 "AI로 점검" (`mode: "check"`) | `detect_duplicate` · `suggest_tags`. `detect_duplicate` 성공 결과가 아직 없거나, 관련 글(점수 ≥ `min_score`, 앞 2개) 중 조회 성공도 규칙 시도도 없는 글이 있으면 `get_post` 한 단계를 예약한다. 규칙 호출을 만들 때 미처리 관련 글 번호가 있으면 그 글의 `get_post` 를 붙인다 |

- tool : Day 4 의 MCP tool 5개를 `langchain-mcp-adapters` 의 `load_mcp_tools` 로 붙이고, Agent 전용 로컬 tool `rag_ask` (Day 3 의 `answer_question` 호출)를 더한다.
- 가드레일
	- 최대 단계 `max_steps = 6` (실행기에 넘어간 호출 수 기준, 반복 · 상한으로 차단된 호출도 포함)
	- 같은 tool + 같은 인자 반복 차단 (`seen_calls`)
	- tool 별 실행 상한 `TOOL_LIMIT = 3` (`call_counts`). 예약 차단은 해당 tool 이 상한의 마지막 한 회를 쓰려 할 때(`call_counts[name] == 2`) 검사한다. 앞에서 차단된 호출은 `call_counts` 를 늘리지 않는다. 아직 보충할 필수 tool 이면 그 마지막 LLM 호출을 막는다 (규칙 재시도 몫). 관련 글 조회 몫이 예약돼 있으면 마지막 몫의 LLM `get_post` 는 묶음 시작 시점의 미처리 관련 글에 대한 것만 허용한다 (그래서 둘째 후보가 마지막 몫을 쓰면 첫째 후보의 규칙 조회가 상한에 막힐 수 있다). 이 두 예약 차단은 선택 메시지의 `source` 가 `llm`(키가 없을 때의 기본값)일 때만 적용한다
	- 필수 tool 단계 예약 `_budget_calls` + 규칙 호출 `_rule_calls` (위 참고)
	- 댓글 요약은 대상 글 번호와 tool 인자 · 결과의 글 번호가 같은지 확인 (`target_mismatch`)
	- LLM 이 고른 tool 인자에 64비트 밖 정수 · 순환 참조가 있거나 JSON · 체크포인트로 저장할 수 없으면 실행 전에 빼고 실패로 기록 (`_out_of_int64` · `_can_checkpoint`)
	- LLM 응답 메시지 전체가 체크포인트로 저장되지 않으면, 호출만 담은 빈 메시지에 `id` · `additional_kwargs`(안 되면 키 하나씩) · `response_metadata` · `usage_metadata` · `content` 를 하나씩 붙여 저장되는 것만 남긴다 (`_checkpoint_selection`). 그래서 Gemini thought signature 키는 그 자체가 저장 가능하면 남는다. 이 과정에서 예외가 나면 호출만 담은 최소 메시지를 저장한다
	- LangGraph 반복 상한 `recursion_limit = 4 * max_steps + 10`, 넘으면 그때까지의 상태로 마무리
- 최종 답변 (`app/agent/compose.py` 의 `compose_answer`) : 유형별 `result` 를 코드로 만들고, 모든 답변 끝에 `사용한 tool:` 줄과 (있으면) `실패한 단계:` 줄을 붙인다.
- 실행 로그 : `AGENT_LOG_PATH` (기본 `data/logs/agent_runs.jsonl`) 에 노드가 실행될 때마다 한 줄을 쓰려고 한다(파일 쓰기 오류면 그 줄은 빠진다) (`classify` · `select_tool` · `run_tools` · `check_result` · `compose`, compose 의 검색 보충도 `run_tools` · `check_result` 줄을 남김), 마지막에 `kind: "final"` 한 줄. tool 호출 로그(`TOOL_LOG_PATH`)는 MCP 레지스트리까지 간 호출만 남는다 (`rag_ask` 와 Agent 에서 미리 차단된 호출은 남지 않음)
- 화면
	- 글쓰기 화면 **AI로 점검** · **제목 적용** · **태그 적용** (`static/new.html` · `static/js/new.js`)
	- AI 도우미 화면 **Agent 에게 맡기기** : 대상 글 번호 · 초안 칸, 요청 유형 · 사용 tool · 실패 · 단계 표시 (`static/assistant.html` · `static/js/assistant.js`)

## 관련 파일

| 파일 | 역할 |
|---|---|
| `app/ai_api.py` | `agent_run` · `_read_draft` (초안 제목 200자 · 본문 5,000자 · 태그 20개 · 태그당 50자) |
| `app/agent/run.py` | `run_request` : 채팅 모델 만들기 → `asyncio.run(run_graph(...))` → API 결과 dict |
| `app/agent/chat_model.py` | `make_chat_model` : `ChatGoogleGenerativeAI` (같은 `GEMINI_MODEL`, 재시도 0, 30초) |
| `app/agent/state.py` | `AgentState` (TypedDict), `Intent` · `RouteIntent` · `Draft` |
| `app/agent/intent.py` | `RouteDecision` · `extract_post_id` · `classify_rules` · `extract_keyword` · `route` |
| `app/agent/graph.py` | `REQUIRED` · `TOOL_LIMIT` · `_required` · `_rule_attempts` · `_related_ids` · `_pending_related_ids` · `_budget_calls` · `_rule_calls` · `_out_of_int64` · `_can_checkpoint` · `_checkpoint_selection` · `_tool_response` · `build_graph` · `run_graph` · `_log` · `_log_final` |
| `app/agent/compose.py` | `ComposeOut` · `needs_search_fallback` · `fallback_title` · `compose_answer` · `append_footer` |
| `app/mcp/client.py` | `open_session` (Agent 는 `caller="agent"`) |
| `scripts/agent_graph.py` | 그래프 구조를 mermaid 로 출력 |
| `static/js/new.js` | `readDraft` · `showCheck` · AI로 점검 · 제목/태그 적용 |
| `static/js/assistant.js` | `agentBody` · `showPostLinks` · Agent 에게 맡기기 |

## 로직 흐름

### API 입구 (`agent_run`)

```mermaid
flowchart TD
    A["POST /api/agent/run"] --> A0{"JSON 객체인가"}
    A0 -->|"아니오"| X0["400 JSON 본문이 필요합니다"]
    A0 -->|"예"| B{"request 가 공백 아닌 문자열이고 원본 길이 1000자 이하인가"}
    B -->|"아니오"| X1["400"]
    B -->|"예"| C{"draft 형식 · 길이가 맞나 (_read_draft)"}
    C -->|"아니오"| X2["400"]
    C -->|"예"| D{"mode 가 없음 · null 또는 check 인가"}
    D -->|"아니오"| X3["400 mode는 check만 쓸 수 있습니다"]
    D -->|"check"| E{"draft.body 가 공백 아닌 문자열인가"}
    E -->|"없음"| X4["400 점검할 초안 본문이 필요합니다"]
    D -->|"누락 또는 null"| G
    E -->|"있음"| G{"post_id 필드가 없거나 null, 또는 1 ~ 2^63-1 정수인가"}
    G -->|"아니오"| X5["400 post_id는 1부터 9223372036854775807까지의 정수여야 합니다"]
    G -->|"예"| F{"post_id 와 mode 가 모두 누락 또는 null 인가"}
    F -->|"예"| F2["extract_post_id : 요청 본문에서 범위 안 글 번호 추출 (없으면 null)"]
    F -->|"아니오"| H
    F2 --> H["run_request(data[request] 원본, draft, mode, post_id, context_from_app(current_app))"]
```

- `post_id` 필드에 값(null 이 아님)을 보내면 그 값만 검사하고 요청 본문의 글 번호는 보지 않는다. `mode: "check"` 일 때도 본문에서 추출하지 않는다.
- `extract_post_id` 는 `#N`, `N번 글`, `N번 게시글`, `제N번 글` 을 찾는다. 숫자는 전각 등 유니코드 숫자도 받는다. 1 ~ 2^63-1 밖의 번호(`#0`, `#18446744073709551616` 같은 큰 수)는 글 번호가 아닌 표기로 보고 건너뛰어 다음 후보를 본다. 그래서 본문 번호 때문에 400 이 나지 않는다. 유효한 번호가 없으면 `post_id=None` 으로 Agent 에 넘기고, 요청 유형과 대상 번호는 그 뒤 분류(LLM 이 번호를 돌려줄 수도 있다)가 정한다.
- `extract_keyword` 는 `#숫자` 토큰을 검색 핵심어 후보에서 뺀다.

### 그래프 전체

```mermaid
flowchart TD
    S(["START"]) --> C["classify<br/>route : check + 초안 본문이면 check_draft, 그 밖에는 LLM 분류 · 실패하면 규칙"]
    C --> T["select_tool<br/>LLM tool calling + 필수 tool 단계 예약, 없으면 규칙 호출"]
    T -->|"tool 호출 있음"| R["run_tools<br/>반복 · 상한 · 대상 글 검사 후 MCP tool 또는 로컬 rag_ask 호출"]
    T -->|"tool 호출 없음"| P["compose<br/>유형별 result · answer · 꼬리말"]
    R --> K["check_result<br/>steps · failures · tools_used 기록"]
    K -->|"계속"| T
    K -->|"max_steps 도달"| P
    P --> E(["END"])
```

`run_graph` 는 매 실행마다 메모리 MCP 세션을 열고(`open_session(ctx, caller="agent")`), MCP tool 과 `rag_ask` 를 묶어 그래프를 만든다. 체크포인터는 `InMemorySaver` 다.

### classify (`route`)

```mermaid
flowchart TD
    A["route(state, model)"] --> B{"mode == check 이고 초안 본문이 있나"}
    B -->|"예"| M["check_draft, route_source = mode"]
    B -->|"아니오"| C{"채팅 모델이 있나"}
    C -->|"예"| D["with_structured_output(RouteDecision)<br/>유형 4개 중 하나 + 글 번호"]
    D -->|"성공"| L["route_source = llm"]
    D -->|"예외 (0 · 음수 번호는 RouteDecision 검증에서) · API 가 정한 post_id 가 없는데 LLM 번호가 2^63-1 초과"| R
    C -->|"아니오"| R["classify_rules, route_source = rules<br/>failures 에 '요청 분류 LLM 실패, 규칙으로 분류: 이유'"]
```

규칙 분류 순서 (`classify_rules`) :

1. `댓글` · `요약` · `흐름` → `thread_summary` (글 번호가 없으면 요청에서 추출)
2. `중복` · `올려도` · `새 글로` → `duplicate_check`
3. `찾아` · `알려` · `설명` · `있나` · `어떤 글` → `rag_qa`
4. `제목`/`태그` 와 `추천`/`다듬`/`지어`/`고쳐` 가 함께 있으면 → `writing_help`
5. 그 밖 → `rag_qa`

### select_tool

```mermaid
flowchart TD
    A["select_tool"] --> P0["pending = 필수 tool 중 성공도 규칙 시도도 안 한 것<br/>detail_ids = check_draft 관련 글 중 조회 성공도 규칙 시도도 없는 글 (detect_duplicate 성공 결과 전이면 None)"]
    P0 --> B{"check_draft 이고 직전 단계가 규칙의 detect_duplicate 인가 (continuing)"}
    B -->|"예"| BUD
    B -->|"아니오"| C["LLM.bind_tools(tools)<br/>프롬프트 : 유형 · 필수 tool · 대상 글 · 관련 글 번호 · 초안"]
    C -->|"모델 없음 · 예외"| F1["failures : tool 선택 LLM 실패"]
    C --> D["invalid_tool_calls → failures"]
    D --> E["호출 거르기<br/>규칙 재시도도 실패한 필수 tool → skipped_tools (로그)<br/>64비트 밖 정수 · 순환 참조 · JSON · 체크포인트 저장 불가 인자 → failures"]
    E --> BUD
    F1 --> BUD["_budget_calls : LLM 호출에 쓸 단계 = max(0, 남은 단계 − len(pending) − detail_reserve)<br/>detail_reserve = detail_ids 가 None 이거나 비어 있지 않으면 1, 아니면 0<br/>고르는 우선순위 : 아직 시도 안 한 pending 필수 tool 의 첫 호출 → 그 밖의 필수 tool 호출 → 나머지<br/>고른 호출은 원래 순서로 실행"]
    BUD --> CK["_checkpoint_selection : 남긴 호출만 담아 저장 가능한지 보고, 안 되면 필드별로 붙여 보기<br/>(content 가 리스트이고 tool_calls 에서 빠진 호출이 있으면 위치 기반 서명 블록도 뺀다)"]
    CK -->|"통째로 저장 불가"| CK3["저장 가능한 필드만 남김<br/>failures : tool 선택 LLM 실패: 저장할 수 없는 값이 있어 버린 필드: …"]
    CK -->|"예외"| CK2["호출만 담은 최소 메시지 + failures"]
    CK3 --> G
    CK -->|"저장 가능"| G{"남은 호출이 없고, (pending 이 있거나 check_draft 인가)"}
    CK2 --> G
    G -->|"예"| RULE["_rule_calls : check_draft 이고 detect_duplicate 가 pending 이면 그 하나만<br/>그 밖에는 pending 필수 tool + 미처리 관련 글 get_post<br/>search_posts 인데 핵심어가 없으면 호출 대신 failures : 검색에 사용할 핵심어가 없습니다<br/>→ 남은 단계 수만큼 자르기"]
    RULE --> RL{"자른 뒤 규칙 호출이 남았나"}
    RL -->|"예"| RS["새 메시지 source = rules, 로그 supplemented_tools"]
    RL -->|"아니오"| H
    RS --> H
    G -->|"아니오"| H["메시지 id 가 이미 있으면 새 id, 이미 있는 실패 문구는 빼기"]
```

- 단계 예약 : 남은 단계에서 `pending` 수(필수 tool 마다 규칙 재시도 한 번 몫)와 `detail_reserve`(0 또는 1)를 뺀 만큼만 LLM 호출을 실행한다 (0 아래로는 내려가지 않는다). LLM 이 다른 tool 을 여러 개 몰아 넣거나 같은 tool 만 반복해도, 필수 tool 과 (선택 시점에 미처리 관련 글이 있거나 중복 결과가 아직 없으면) 관련 글 조회를 규칙으로 시도할 단계가 남는다. 예약은 선택 시점의 후보 상태 기준이라, 마지막 단계에서 `detect_duplicate` 가 다시 불려 후보가 바뀌면 새 후보를 조회할 단계가 없을 수 있다. 예산에서 잘린 LLM 호출은 실행하지 않으며 `steps` · `failures` 에도 남지 않는다.
- 규칙 호출은 LLM 이 고른 호출이 남지 않았고 `pending` 이 있거나 `check_draft` 일 때 만든다 (LLM 이 tool 없이 끝내려 하거나, 모델 없음 · 예외, 단계 예약으로 모두 잘림). 미처리 관련 글 번호가 있을 때만 상세 `get_post` 를 뒤에 붙이고, 만든 호출은 남은 단계만큼만 실행한다. 필수 tool 마다 규칙 시도는 한 번이라(`_rule_attempts`), 규칙 재시도도 실패하면 더 부르지 않는다.
- `continuing` : `check_draft` 이고 직전 `steps` 항목이 `source="rules"` 인 `detect_duplicate` 이면 LLM 을 건너뛰고 바로 규칙 호출을 만든다.
- `_rule_calls` 가 만드는 호출
	- `check_draft` 에서 `detect_duplicate` 가 `pending` 이면 : `detect_duplicate` 하나만. 관련 글 번호는 그 결과가 있어야 알 수 있기 때문이다.
	- 그 밖 : `pending` 필수 tool 을 먼저, 그다음 조회 성공도 규칙 시도도 없는 관련 글의 `get_post` (예산이 모자라면 필수 tool 이 먼저 남는다)
	- 인자 : `search_posts` 는 `extract_keyword` 의 가장 긴 핵심어, `rag_ask` 는 요청 전체, `get_post` · `summarize_thread` 는 대상 글 번호, 초안 tool 은 초안 본문(없으면 요청)과 제목
- 규칙 보충은 실패가 아니므로 `failures` 에 넣지 않는다. `select_tool` 로그 줄의 `supplemented_tools`(규칙으로 만든 호출 이름)와 `steps` 의 `source: "rules"` 로 확인한다. `skipped_tools` 에는 규칙 시도까지 실패해 이후 LLM 선택에서 걸러낸 필수 tool 이 남는다.

### run_tools (`execute_calls`)

```mermaid
flowchart TD
    A["호출 하나"] --> B{"같은 tool + 같은 인자를 이미 시도했나<br/>(필수 tool 의 첫 규칙 재시도는 예외)"}
    B -->|"예"| X1["오류 ToolMessage : blocked 같은 호출 반복 차단: 이름"]
    B -->|"아니오"| C{"이 tool 의 call_counts 가 3 이상인가"}
    C -->|"예"| X2["오류 ToolMessage : blocked tool 별 상한(3회) 차단: 이름"]
    C -->|"아니오"| C2{"source == llm 인 호출(LLM 선택)이 상한의 마지막 1회(3번째)를 쓰려 하는데<br/>그 tool 이 pending 필수 tool 이거나,<br/>관련 글 조회 몫이 예약돼 있고 요청 글이 미처리 관련 글이 아닌 get_post 인가"}
    C2 -->|"예, pending 필수 tool"| X4["오류 ToolMessage : blocked 규칙 재시도 몫을 남기기 위해 호출 차단: 이름"]
    C2 -->|"예, get_post"| X5["오류 ToolMessage : blocked 관련 글 상세 조회 몫을 남기기 위해 호출 차단: get_post"]
    C2 -->|"아니오"| CNT["seen_calls 에 기록, call_counts + 1"]
    CNT --> D{"thread_summary 이고 대상 글 번호가 있고 get_post · summarize_thread 인가"}
    D -->|"예, 인자 post_id 가 int 가 아니거나 ≠ 대상"| X3["오류 ToolMessage : target_mismatch"]
    D -->|"아니오 · 인자 일치"| E["_tool_response : 등록된 tool(MCP tool · rag_ask) 호출<br/>미등록 이름이면 호출 없이 unknown_tool 오류"]
    E --> F{"대상 검사 대상이고 tool 이 성공했나"}
    F -->|"아니오 (검사 대상 아님 · tool 실패)"| OK["ToolMessage (tool 응답 그대로 : 성공 또는 오류)"]
    F -->|"예"| F2{"결과 글 번호가 int 이고 = 대상인가"}
    F2 -->|"아니오"| X3
    F2 -->|"예"| OK
    X1 & X2 & X4 & X5 & X3 --> PD
    OK --> PD["성공했거나 이번이 필수 tool 의 첫 규칙 시도면 이번 묶음의 pending 에서 제거 → ToolMessage 추가 → 다음 호출"]
```

- tool 응답은 `ok is True` 와 `result`, 또는 `ok is False` 와 문자열 `error.message` 여야 한다. 아니면 `internal_error` 로 바꾼다. 예외는 `LLMError` · `IndexMissingError` · `IndexMismatchError` 만 `upstream_error`, 그 밖은 `internal_error` 다.
- 실행된 호출 수만큼 `step_count` 가 오른다. 차단된 호출도 단계로 센다.
- 반복 기록(`seen_calls`)과 tool 별 횟수(`call_counts`)는 대상 글 검사 **전에** 올린다. 그래서 `target_mismatch` 로 tool 을 실제로 부르지 않은 호출도 3회 상한을 쓰고, 같은 호출을 다시 내면 반복 차단에 걸린다.
- 결과 글 번호 비교는 대상 글이 있는 댓글 요약에서, tool 이 성공했을 때만 한다.
- 필수 tool 의 규칙 재시도는 LLM 이 같은 인자로 이미 실패한 호출이어도 반복 차단에 걸리지 않는다 (재시도는 필수 tool 마다 한 번뿐이라 무한 반복이 없다).
- 한 묶음 안에서 필수 tool 이 성공하거나 첫 규칙 시도를 마치면 그 묶음의 `pending` 에서 빠진다. 그래서 같은 묶음의 뒤 호출에는 그 tool 몫 차단이 적용되지 않는다.

### check_result (`record_results`)

- 호출마다 `steps` 에 `n` · `tool` · `args` · `ok` · `summary`("성공" 또는 오류 문구) · `source` 를 남긴다. `source` 는 선택 메시지의 `additional_kwargs.source` 값이다 (키가 없으면 `llm`, 규칙 호출 메시지에는 실행기가 `rules` 를 넣는다).
- 실패한 호출은 `failures` 에 `tool: 이유`, 성공한 tool 은 `tools_used` 에 한 번씩 넣는다.
- `step_count >= max_steps` 면 compose 로 간다. 이때 기존 실패 · 이번 호출의 실패 · 성공하지 못한 필수 tool 중 하나라도 있으면 `최대 반복(N회)에 도달해 멈췄습니다` 를 남긴다 (API 는 N = 6) (모든 필수 tool 이 성공하고 실패가 없으면 남기지 않는다).

### compose (`compose_answer`)

```mermaid
flowchart TD
    A["compose"] --> B{"rag_qa 인데 rag_ask · search_posts 둘 다 성공 못 했고 단계가 남았나"}
    B -->|"예"| C0{"extract_keyword 핵심어가 있나"}
    C0 -->|"없음"| C1["failures : 검색에 사용할 핵심어가 없습니다"]
    C0 -->|"있음"| C["규칙 search_posts 를 execute_calls 로 (후보라도 싣기)<br/>같은 인자 반복 · 3회 상한이면 차단돼도 한 단계로 센다"]
    C --> C2["record_results 로 steps · failures(차단 이유 포함) · tools_used 기록 → 상태에 합치기"]
    C1 --> D
    B -->|"아니오"| D
    C2 --> D{"intent"}
    D -->|"rag_qa"| Q["rag_ask 결과(answer · sources · insufficient)<br/>없으면 result.candidates + 답변 '근거 기반 답변을 만들지 못했습니다.' (후보가 있으면 목록 추가)"]
    D -->|"thread_summary, 글 번호 있음"| S["post · summary (각각 성공 결과 또는 null)<br/>summary 가 없으면 답변 '요약을 만들지 못했습니다.'"]
    D -->|"thread_summary, 글 번호 없음"| S2["result.candidates (search_posts 후보)<br/>답변 '게시글 번호가 필요합니다. 번호를 알려 주세요.' (후보가 있으면 목록 추가)<br/>failures 에 '게시글 번호가 필요합니다'"]
    D -->|"duplicate_check"| U["duplicate · related_posts · recommendation · target_post_id"]
    D -->|"writing_help"| W["improved_title · suggested_tags"]
    D -->|"check_draft"| CD["중복 결과 + improved_title + suggested_tags"]
    U & W & CD --> L{"LLM 작성 (ComposeOut) 성공?"}
    L -->|"성공"| L1["생성한 안내문 사용<br/>(writing_help · check_draft 는 생성 제목도)"]
    L -->|"모델 없음 · 작성 실패"| L2["규칙 안내문 + 실패 기록<br/>(writing_help · check_draft 는 대체 제목, duplicate_check 는 안내문만)"]
    Q & S & S2 & L1 & L2 --> F["append_footer : 사용한 tool · 실패한 단계"]
    F --> G["_log compose · _log_final"]
```

- 중복 판단 : `detect_duplicate` 수준이 `high` 이고 후보가 있으면 `recommendation = "comment"` 와 1위 글 번호, 아니면 `new_post`. 성공한 `detect_duplicate` 결과가 없으면 `duplicate` · `recommendation` · `target_post_id` 가 모두 null 이고, 글쓰기 화면은 "제안 : 중복 점검을 하지 못해 제안할 수 없습니다" 를 보인다.
- `related_posts` 는 점수 ≥ `min_score` 인 후보만 담고, `get_post` 로 조회한 글이면 `comment_count` 를 채운다.
- LLM 답변 작성(`_write_with_llm`)이 실패하면 `fallback_title`(초안 제목, 없으면 초안 본문 첫 줄 40자, 본문도 없으면 요청 첫 줄 40자)과 규칙 문장을 돌려주고 `답변 작성 LLM 실패: 이유` 를 남긴다. `duplicate_check` 는 안내문만 쓰고(제목 없음), `writing_help` · `check_draft` 는 대체 제목도 쓴다.

### 통합 시나리오 "AI로 점검"

```mermaid
sequenceDiagram
    participant U as 글쓰기 화면 (new.js)
    participant A as /api/agent/run
    participant G as Agent 그래프
    participant M as MCP tool · 로컬 rag_ask
    participant L as Gemini
    U->>A: {request: "이 초안을 점검해줘", mode: "check", draft}
    A->>G: run_request
    G->>G: classify → check_draft (mode)
    loop check_result 가 계속을 고르는 동안 (최대 6단계)
        alt 직전 단계가 규칙의 detect_duplicate (continuing)
            G->>G: 규칙 : 남은 필수 tool + 관련 글 get_post
        else 그 밖
            alt 채팅 모델 있음
                G->>L: select_tool (tool calling)
                L-->>G: 고른 호출
            else 모델 없음
                G->>G: failures : tool 선택 LLM 실패
            end
            G->>G: 필수 tool · 관련 글 조회 몫을 남기고 자르기, 남은 호출이 없으면 규칙 호출
        end
        alt 최종 선택에 호출이 있음
            loop run_tools : 호출마다 반복 · 상한 · 예약 · 대상 글 가드레일
                opt 가드레일 통과
                    alt 등록된 tool
                        G->>M: 실행 (MCP tool 5개 또는 로컬 rag_ask)
                    else 미등록 이름
                        G->>G: unknown_tool 오류 ToolMessage (tool 호출 없음)
                    end
                end
            end
            G->>G: check_result : 기록, max_steps 에 닿으면 루프 끝
        else 호출 없음
            G->>G: 루프 끝 (run_tools · check_result 건너뜀)
        end
    end
    Note over G: 루프가 끝나면 compose 로
    Note over G,M: 규칙만으로 가면 detect_duplicate → suggest_tags 순서이고, 문턱을 넘은 미처리 관련 글이 있으면 뒤에 get_post 를 붙인다.<br/>LLM 이 고르면 실행되는 호출과 순서가 달라진다 (시연 로그 : detect_duplicate · suggest_tags · get_post)
    alt 채팅 모델 있음
        G->>L: ComposeOut (개선 제목 · 안내문). 실패하면 대체 제목 · 규칙 문장 + failures
    else 모델 없음
        G->>G: 대체 제목 · 규칙 문장 + failures
    end
    G-->>A: result · answer · tools_used · failures · steps
    A-->>U: JSON
    U->>U: 중복 가능성 · 관련 글 · 제안 · 개선 제목 · 추천 태그 · 사용 tool · 실패한 단계 표시
    U->>U: 제목 적용 · 태그 적용 → 저장 (POST /api/posts)
```

과제 10절 출력 항목과 화면 요소 :

| 과제 항목 | `result` 키 | 화면 요소 (`new.html`) |
|---|---|---|
| 중복 가능성 판단 | `duplicate.level` · `duplicate.top_score` | `ai-check-duplicate` |
| 관련 게시글 목록 | `related_posts` | `ai-check-related` (링크 · 점수 · 댓글 수) |
| 새 글 또는 기존 글 댓글 제안 | `recommendation` · `target_post_id` | `ai-check-recommendation` |
| 개선된 제목 | `improved_title` | `ai-check-title` + 제목 적용 |
| 추천 태그 | `suggested_tags` | `ai-check-tags` + 태그 적용 |
| 사용한 tool 목록 | 응답의 `tools_used` | `ai-check-tools` |

다시 점검을 누르면 이전 제안과 적용 버튼을 먼저 비우고 잠근다. `tests/test_new_check.js` 가 제안 적용, 재점검 중 · 실패 시 버튼 잠금, 추천 태그가 없을 때 버튼 상태, 중복 점검을 못 했을 때(null) 제안 문구, "실패한 단계" 표시(`ai-check-failures`)를 확인한다.

## 실행 · 확인 방법

`.env` 에 `GEMINI_API_KEY`, `scripts/seed.py` · `scripts/build_index.py` 를 먼저 실행한다.

```powershell
.venv/Scripts/python run.py
```

그래프 구조만 볼 때는 다른 터미널에서 실행한다 (`run.py` 는 서버가 끝날 때까지 돌아가는 포그라운드 프로세스다).

```powershell
.venv/Scripts/python scripts/agent_graph.py
```

- `/new` 에 과제 10절 예시 본문을 넣고 **AI로 점검** → 결과 패널 → **제목 적용** · **태그 적용** → **저장**.
- `/assistant` 에서 질문을 넣고 **Agent 에게 맡기기**. 예 : "#1 댓글 흐름 정리해줘" (댓글 요약), "제목과 태그를 추천해줘" + 초안 칸 (글쓰기 보조).
- 실행 로그 : `data/logs/agent_runs.jsonl` 에서 같은 `run_id` 줄들을 보고, 마지막 `kind: "final"` 의 `intent` · `route_source` · `tools_used` · `failures` · `step_count` 를 확인한다.
- 실제 브라우저 시연 기록은 [docs/flow/day3-5.md](../flow/day3-5.md) 와 README 의 "통합 시나리오" 에 있다.
- 관련 테스트 (가짜 채팅 모델 `tests/fakes.py` 로 돈다)

```powershell
.venv/Scripts/python -m pytest -q tests/test_agent_intent.py tests/test_agent_graph.py tests/test_agent_compose.py tests/test_agent_api.py
node --test tests/test_new_check.js
```

## 관련 커밋

| 커밋 | 내용 |
|---|---|
| `e66ab84` | Agent 상태와 요청 분류 (LLM 라우터 · 키워드 대체) |
| `9759b63` | LangGraph Agent 그래프 (tool 선택 · 반복 차단 · tool 별 상한 · 실패 기록 · 실행 로그) |
| `2ff92f2` | Agent 최종 답변 작성 (유형별 결과 · 대체 답변)과 `run_request` 진입점 |
| `38108c2` | `/api/agent/run` 과 글쓰기 화면 AI로 점검 |
| `5e92386` | Agent 호출 가드레일과 초안 점검 검증 보강 |
| `691f093` | Agent 자연어 요청의 명시 글 번호 검증 |
| `a351318` | LLM tool 인자의 64비트 밖 정수 500 차단과 MCP 입력 상한 |
| `e6228e0` | tool 선택 메시지 메타데이터 보존과 "#0" 뒤 글 번호 인식 |
| `163e478` | tool 선택 메시지 전체에서 64비트 밖 정수 검사 |
| `ed5e7b6` | 빠진 필수 tool 을 규칙으로 불러 채우기, 중복 점검 실패 시 제안 null |
| `aed1870` | 본문에서 `#0` · 범위 밖 번호를 건너뛰고(400 아님), 지원하는 번호 표기 늘리기 |
| `bd197e6` | tool 선택 메시지를 체크포인트 직렬화기로 검사하고 저장 가능한 메타데이터 지키기 |
| `dbb4c33` | 글쓰기 화면 실패한 단계 표시 JS 테스트 |
| `0a36c6c` | 실패한 필수 tool 규칙 재시도, 관련 글 조회 몫, 보충 문구를 실패에서 빼기 |
| `8640a23` | 필수 tool 규칙 재시도 몫을 항상 남기기, 최대 반복 문구 조건 |
| `05947b1` | 관련 글 조회 몫을 후보 글 기준으로, 같은 id 의 LLM 메시지 덮어쓰기 막기 |
| `c57411a` · `2c87c9b` | Day 3~5 AI 처리 흐름과 실제 시연 기록, README 정리 |

설계 · 계획 : `docs/superpowers/specs/2026-12-12-rag-mcp-agent-design.md` 5절 · `docs/superpowers/plans/2026-12-12-rag-mcp-agent.md`
