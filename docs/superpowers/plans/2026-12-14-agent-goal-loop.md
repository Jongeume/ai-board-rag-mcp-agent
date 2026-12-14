# Agent 목표 검사 루프 구현 계획 (2026-12-14)

> **For agentic workers:** 이 계획은 `jungle-study:codex-harness` 로 Task 하나씩 Codex 가 테스트 먼저 구현한다. 커밋은 하네스(Claude 쪽)가 한다. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Agent 를 "필수 tool 단계 예약 + 규칙 보충" 방식에서 "출력 칸 목표 검사 루프"로 바꾼다 (설계 D1~D5).

**Architecture:** 요청 유형별 출력 칸을 `app/agent/slots.py` 가 성공한 tool 결과(`state["steps"]`)로 판정한다. `check_result` 가 빈 칸 · 최근 실패 · 남은 반복을 담은 알림 메시지를 tool 결과 뒤에 넣고, 무엇을 부를지는 LLM 이 다시 고른다. 상한은 반복 8회, 상한에 닿으면 코드 보충 없이 빈 칸을 "확인하지 못함"으로 보고한다.

**Tech Stack:** Python 3.13, LangGraph 1.3, langchain-core, langchain-mcp-adapters, Flask, pytest, node:test

**Spec:** `docs/superpowers/specs/2026-12-14-v2-design.md` (0장 D1~D5, 1장, 5장). 요구사항 원본 : 볼트 `주차 학습/16주차/W16 과제요구사항.md` 9 · 10절. 1차 설계 : `docs/superpowers/specs/2026-12-12-rag-mcp-agent-design.md`.

## Global Constraints

- 상한 = **반복 8회** (반복 1회 = LLM 선택 1번 + 그 호출들 실행). `build_graph` · `run_graph` · `run_request` 의 `max_steps` 인자 이름은 그대로 두고 의미를 "반복 횟수"로, 기본값을 `8` 로 바꾼다 (D3).
- 상한 도달 시 코드 보충 없음. 빈 칸은 "확인하지 못함"으로 보고 (D4).
- 유지하는 가드레일 (과제 9절) : 반복 상한 · 같은 호출 차단 · tool 별 3회 상한(`TOOL_LIMIT = 3`) · 실패 이유를 답변에 반영 · 사용 tool 목록 · 실행 로그(JSONL).
- 실제 Gemini · 네트워크를 테스트에서 부르지 않는다 (`tests/fakes.py` 의 가짜 모델). 패키지 설치 금지.
- `docs/impl/overview.md` · `docs/impl/core-logic.md` 는 이 브랜치에서 고치지 않는다.
- 저장소는 아직 Chroma 다. `detect_duplicate` 의 `pending_index_count` 는 출력 칸만 두고 `0` 을 돌려준다 (설계 2.2 의 색인 대기 계산은 `feat/index-queue` 몫 — 설계와 다른 점으로 보고).

### 설계 1.3 "없애는 것" — 하나도 남기지 않는다 (Task 3 통과 조건)

| 없앨 것 | 위치 (지금) |
|---|---|
| `_budget_calls` | `app/agent/graph.py` |
| `_rule_calls` | `app/agent/graph.py` |
| `_rule_attempts` | `app/agent/graph.py` |
| 관련 글 조회 몫 : `_related_ids` 의 예약 용도 · `_pending_related_ids` | `app/agent/graph.py` (`select_tool` 의 `detail_reserve`, `execute_calls` 의 `reserve_detail`) |
| 실행 단계 예약 차단 2종 : "규칙 재시도 몫을 남기기 위해 호출 차단" · "관련 글 상세 조회 몫을 남기기 위해 호출 차단" | `execute_calls` |
| compose 의 대체 `search_posts` | `graph.compose` 의 `needs_search_fallback` 분기 + `compose.needs_search_fallback` |
| `InMemorySaver` | `run_graph`, `build_graph(checkpointer=)` 인자 |
| `_out_of_int64` | `app/agent/graph.py` |
| `_can_checkpoint` · `_checkpoint_serializer` | `app/agent/graph.py` |
| `_checkpoint_selection` | `app/agent/graph.py` |
| `REQUIRED` 표와 `_required` (출력 칸으로 대체) | `app/agent/graph.py` |
| `additional_kwargs.source` (호출 출처) | `select_tool` · `run_tools` · `record_results` — 출처는 상태(`steps[].source`)에만, 값은 모두 `"llm"` |

확인 명령 : `grep -nE "_budget_calls|_rule_calls|_rule_attempts|_pending_related_ids|InMemorySaver|_out_of_int64|_can_checkpoint|_checkpoint_selection|_checkpoint_serializer|needs_search_fallback|REQUIRED|몫을 남기기|additional_kwargs.get\(\"source\"" app/` → 출력 없음.

## Review Focus

1. **LLM 이 tool 없이 바로 끝냄** (모델 없음 포함) → 다시 알림은 한 번만, 반복으로 세지 않고, 결과의 모든 칸이 "확인하지 못함"으로 정직하게 나와야 한다 (Task 3 `test_model_ends_without_tools_is_reminded_once`, `test_run_request_without_a_model_reports_unchecked_slots`).
2. **같은 실패 호출을 되풀이하는 LLM** → 같은 호출 차단 응답에 "이 칸은 더 시도할 수 없음"이 붙고 알림 목록에서 빠져, 8회를 헛돌지 않고 끝나야 한다 (Task 3 `test_blocked_call_marks_slot_unfillable`).
3. **check_draft 에서 관련 글과 무관한 `get_post` 로 3회 상한을 다 씀** → 관련 글 상세 칸이 채울 수 없는 칸으로 보고된다 (Task 3 `test_agent_run_check_reports_unfillable_detail_after_unrelated_lookups`).
4. **선택에 든 호출 일부가 인자 오류(invalid_tool_calls) · 전부 인자 오류** → 나머지만 실행하고, 전부 오류면 반복 1회로 세고 실패 이유를 알림에 실어 다시 고르게 한다 (Task 3 `test_all_invalid_selection_counts_as_iteration`).
5. **큰 정수 글 번호** (`2**63`) → 체크포인트 검사 없이 tool 입력 pydantic 검증에서 `invalid_input` 으로 `failures` 에 남고 500 이 아니다 (Task 3, 기존 `test_agent_run_rejects_llm_tool_args_outside_int64_without_500` 유지).

---

### Task 1: `pending_index_count` — MCP 출력 · 결과 · 화면

**Files:**
- Modify: `app/mcp/tools.py` (`detect_duplicate`)
- Modify: `app/agent/compose.py` (`_duplicate_parts` 와 check_draft · duplicate_check 결과)
- Modify: `static/js/new.js` (`showCheck`)
- Test: `tests/test_mcp_tools.py`, `tests/test_agent_compose.py`, `tests/test_new_check.js`

**Interfaces:**
- Produces: `detect_duplicate(...)` 결과 dict 에 `"pending_index_count": int` (지금은 항상 `0`). check_draft · duplicate_check 의 `result` 에 `"pending_index_count": int | None` (`detect_duplicate` 결과가 없으면 `None`).

- [ ] **Step 1: 실패하는 테스트**
  - `test_mcp_tools.py::test_detect_duplicate_reports_pending_index_count` : 결과(후보 있음 · 빈 색인 둘 다)에 `pending_index_count == 0`.
  - `test_agent_compose.py::test_check_draft_result_has_every_field` 를 고쳐 `result` 키에 `pending_index_count` 포함 (값 `0`). 중복 점검 실패 케이스(`test_failed_duplicate_check_has_no_recommendation`)는 `pending_index_count is None`.
  - `test_new_check.js` : `result.pending_index_count = 3` 이면 `ai-check-duplicate` 텍스트에 `"아직 색인 중인 글 3개"` 가 들어 있고, `0` · `null` 이면 들어 있지 않다.
- [ ] **Step 2: 실패 확인** — `.venv/Scripts/python -m pytest -q tests/test_mcp_tools.py tests/test_agent_compose.py` · `node --test tests/test_new_check.js` 가 새 단언에서 FAIL.
- [ ] **Step 3: 구현** — `detect_duplicate` 두 반환 경로에 `pending_index_count: 0` (주석 : Chroma 에서는 색인 대기를 세지 않는다, `feat/index-queue` 에서 계산). compose 는 결과에서 그대로 옮긴다. `new.js` 는 중복 문장 뒤에 ` · 아직 색인 중인 글 N개` 를 N>0 일 때만 붙인다.
- [ ] **Step 4: 통과 확인** — 같은 명령 PASS.

### Task 2: 출력 칸 판정 `app/agent/slots.py`

**Files:**
- Create: `app/agent/slots.py`
- Test: `tests/test_agent_slots.py`

**Interfaces:**
- Produces:
  - `Slot` = `TypedDict("Slot", {"key": str, "label": str, "tools": tuple[str, ...], "post_id": int | None, "hint": str})`
  - `slots_for(state: dict, min_score: float) -> list[Slot]` — 유형별 출력 칸 (설계 1.2 표).
  - `is_filled(slot: Slot, steps: list[dict]) -> bool` — `steps` 중 `ok` 이고 `tool in slot["tools"]` 이고 (`slot["post_id"]` 가 있으면 `step["args"].get("post_id") == slot["post_id"]`) 인 것이 있으면 참.
  - `empty_slots(state: dict, min_score: float) -> list[Slot]` — `slots_for` 중 채워지지 않은 것 (`state["unfillable"]` 에 든 key 도 포함해 돌려준다; 알림에서 빼는 일은 graph 몫).
  - `slot_for_call(state: dict, min_score: float, name: str, args: dict) -> Slot | None` — 이 호출이 채울 수 있는 **빈** 칸 (없으면 `None`).

칸 정의 (key · label · tools · post_id) — 설계 1.2 표를 그대로 옮긴다:

| 유형 | key | label | tools | post_id |
|---|---|---|---|---|
| check_draft | `duplicate` | 중복 판단 | (`detect_duplicate`,) | None |
| check_draft | `detail:<id>` (문턱 `min_score` 이상 후보 앞 2개 각각) | 관련 글 상세 #<id> | (`get_post`,) | id |
| check_draft | `detail` (`detect_duplicate` 성공 전에만) | 관련 글 상세 | (`detect_duplicate`,) | None |
| check_draft | `tags` | 추천 태그 | (`suggest_tags`,) | None |
| duplicate_check | `duplicate` | 중복 판단 | (`detect_duplicate`,) | None |
| writing_help | `tags` | 추천 태그 | (`suggest_tags`,) | None |
| thread_summary (`post_id` 있음) | `post` · `summary` | 글 · 요약 (글) / 글 · 요약 (요약) | (`get_post`,) / (`summarize_thread`,) | post_id |
| thread_summary (`post_id` 없음) | `candidates` | 후보 글 | (`search_posts`,) | None |
| rag_qa | `answer` | 답변 또는 후보 | (`rag_ask`, `search_posts`) | None |

- 관련 글 후보는 마지막 성공한 `detect_duplicate` step 의 결과에서 읽는다. 그래서 `steps` 의 각 항목에 성공 결과를 담는 `"result"` 키를 Task 3 이 추가한다 (`steps[i]["result"]` — 실패면 `None`). slots 는 이 키만 본다 (`messages` 를 파싱하지 않는다).
- 관련 글 0개면 `detail:*` 칸이 없다 (= 채워진 것). `detect_duplicate` 가 아직 성공 전이면 `detail` 칸 하나가 비어 있고 hint 는 "detect_duplicate 로 관련 글을 찾은 뒤 문턱 이상 관련 글(앞 2개)을 get_post 로 조회".
- `hint` 는 LLM 에게 보여 줄 한 줄 (예 : `get_post(post_id=3) 성공 필요`).

- [ ] **Step 1: 실패하는 테스트** (`tests/test_agent_slots.py`, 상태 dict 를 직접 만든다)
  - `test_check_draft_slots_before_duplicate` : steps 없음 → key `["duplicate", "detail", "tags"]` 모두 빈 칸.
  - `test_check_draft_detail_slots_follow_related_candidates` : `detect_duplicate` 성공 step 의 후보 점수 `[0.9, 0.8, 0.7]`, `min_score=0.75` → detail key `["detail:<1번째>", "detail:<2번째>"]`; `min_score=0.95` → detail 칸 없음.
  - `test_failed_step_does_not_fill` : `ok=False` 인 `suggest_tags` step 은 `tags` 를 채우지 않는다.
  - `test_thread_summary_slots_need_matching_post_id` : post_id=1 상태에서 `get_post(post_id=2)` 성공은 `post` 를 채우지 않는다.
  - `test_rag_qa_answer_filled_by_search_posts` : `rag_ask` 실패 + `search_posts` 성공 → 빈 칸 없음.
  - `test_slot_for_call` : check_draft, 후보 `[3, 5]` 일 때 `slot_for_call(..., "get_post", {"post_id": 3})["key"] == "detail:3"`, `{"post_id": 4}` → `None`; 이미 채운 칸의 호출 → `None`.
- [ ] **Step 2: 실패 확인** — `.venv/Scripts/python -m pytest -q tests/test_agent_slots.py` → `ModuleNotFoundError`.
- [ ] **Step 3: 구현** — 위 인터페이스. graph 는 아직 바꾸지 않는다.
- [ ] **Step 4: 통과 확인** — 같은 명령 PASS.

### Task 3: 그래프를 목표 검사 루프로

**Files:**
- Modify: `app/agent/graph.py`, `app/agent/state.py`, `app/agent/compose.py`, `app/agent/run.py`
- Modify: `README.md` (57행 Agent 문단 · 90행 규칙 보충 문장만)
- Test: `tests/test_agent_graph.py`, `tests/test_agent_api.py`, `tests/test_agent_compose.py`

**Interfaces:**
- Consumes: Task 2 의 `slots_for` · `is_filled` · `empty_slots` · `slot_for_call`, Task 1 의 `pending_index_count`.
- Produces:
  - `build_graph(tools, model, ctx, max_steps=8)` — `checkpointer` 인자 없음.
  - `run_graph(..., max_steps=8, *, model_error=...)`, `run_request(..., max_steps=8)`.
  - `AgentState` : `step_count` 를 없애고 `iterations: int`, `unfillable: dict[str, str]` (칸 key → 이유), `reminded: bool`, `selection: Literal["tools", "invalid", "end"]` 추가. `steps[i]` 에 `"result"` (성공 결과 또는 `None`) 추가, `source` 는 항상 `"llm"`.

흐름 (설계 1.1):

```
classify → select_tool ─ tool 호출 있음 ─→ run_tools → check_result
               │  └─ 호출 전부 인자 오류 ──────────────→ check_result
               ├─ tool 없음 · 알릴 빈 칸 있음 · 아직 안 알림 → select_tool (다시 알림, 반복 안 셈)
               └─ 그 밖 ─→ compose
check_result ─ 알릴 빈 칸 있음 · iterations < max_steps → select_tool
             └─ 빈 칸 없음 · 상한 도달 · 알릴 칸이 모두 채울 수 없음 → compose
```

규칙 (각각 테스트로 박는다):

1. **select_tool** : 프롬프트의 `필수 tool:` 줄을 `채워야 할 출력 칸:` + 빈 칸의 `label — hint` 줄들로 바꾼다. 응답의 `invalid_tool_calls` 와 JSON 으로 바꿀 수 없는 인자는 `failures` 에 남기고 뺀다. 남은 호출이 있으면 응답 메시지를 `tool_calls=남은 호출, invalid_tool_calls=[]` 로 바꿔 넣는다 — 호출을 뺐으면 `content` 리스트의 `type == "function_call_signature"` 블록만 뺀다 (지금 `_checkpoint_selection` 의 그 부분만 남김. `additional_kwargs` 의 thought signature 맵은 그대로). 메시지 id 가 이미 대화에 있으면 새 id.
2. **반복 세기** : `run_tools` 를 거친 선택과 "전부 인자 오류" 선택만 `iterations += 1`. 다시 알림은 세지 않는다.
3. **다시 알림** : LLM 이 tool 없이 끝내려 할 때, 알릴 빈 칸(빈 칸 − `unfillable`)이 있고 `reminded` 가 거짓이면 LLM 의 응답 메시지를 대화에 넣은 뒤 알림 메시지를 붙이고 `reminded=True` 로 select_tool 로 돌아간다. 이미 알렸으면 compose. 모델이 예외를 내면 응답 메시지는 넣지 않고 같은 규칙.
4. **빈 칸 알림 메시지** : `HumanMessage`, tool 결과 메시지들 **뒤에**. 첫 줄 `[빈 칸 알림]`, 다음 줄들 `- <label>: <hint>`, `최근 실패: <이번 반복의 실패들 또는 없음>`, `남은 반복: <max_steps - iterations>회`, 끝 줄 `필요한 tool 을 호출하세요. 더 할 수 없으면 tool 호출 없이 끝내세요.`
5. **채울 수 없는 칸** : `run_tools` 에서 호출마다 `slot_for_call` 로 대상 빈 칸을 찾는다. 그 호출이 같은 호출 차단 · tool 별 3회 상한 차단 · 영구 오류(`error.code == "not_found"`)면 응답 `error.message` 끝에 ` (이 칸(<label>)은 더 시도할 수 없음)` 을 붙이고 `unfillable[key] = 그 메시지` 로 기록한다. 이유는 그 step 의 실패로 `failures` 에 남는다. `slot_for_call` 이 여러 칸을 채울 수 있으면 첫 칸을 쓰고, check_draft 의 `duplicate` 가 채울 수 없는 칸이 되면 `detail` 도 같은 이유로 채울 수 없는 칸이다. *영구 오류의 범위는 Claude Code 해석 — 설계는 예를 들지 않음.*
6. **상한 도달** : `iterations >= max_steps` 이고 알릴 빈 칸이 남았으면 `failures` 에 `최대 반복(8회)에 도달해 멈췄습니다` (숫자는 `max_steps`).
7. **compose** : 대체 `search_posts` 없음. compose 시작 때 빈 칸마다 `failures` 에 `<label>: 확인하지 못함` 한 줄 (D4). `_log_final` 은 `step_count` 대신 `iterations` 와 `empty_slots` (빈 칸 label 목록) 를 남긴다 — 1.4 의 "빈 칸으로 끝난 실행" 수를 로그로 센다.
8. **마지막 상태** : `run_graph` 는 체크포인터 없이 `graph.astream(state, config, stream_mode="values")` 의 마지막 값을 들고 있다가, `GraphRecursionError` 면 그 값으로 지금처럼 실패 문구 · 꼬리말을 붙여 돌려준다.
9. **큰 정수 인자** : 별도 검사 없음. MCP tool 입력 pydantic 검증(`GetPostInput.post_id` 1 ~ 2^63-1)의 `invalid_input` 이 그대로 `failures` 로 간다.
10. **target 검사** (thread_summary 의 글 번호 불일치 `target_mismatch`) 는 그대로 둔다.

- [ ] **Step 1: 설계 5장의 단계 예약 테스트를 새 설계로 다시 쓴다 (먼저 실패해야 한다)**

  지우거나 다시 쓸 테스트 (이름 그대로 남기지 않는다):

  | 지금 테스트 | 처리 |
  |---|---|
  | `test_agent_api.py::test_agent_run_reserves_steps_for_required_tools` | → `test_agent_run_reminds_empty_slots_per_intent` : 유형 5가지 각각, 가짜 모델이 처음엔 tool 없이 끝내고, 알림 뒤 그 유형의 칸을 채우는 호출을 낸다 → 빈 칸 없음, `failures` 에 "확인하지 못함" 없음, 두 번째 선택 입력의 마지막 메시지가 `[빈 칸 알림]` 으로 시작 |
  | `test_agent_api.py::test_agent_run_check_reserves_related_detail_after_unrelated_lookups` | → `test_agent_run_check_reports_unfillable_detail_after_unrelated_lookups` : 무관한 `get_post` 3회 뒤 관련 글 `get_post` 는 상한 차단, 메시지에 "더 시도할 수 없음", `failures` 에 `관련 글 상세 #<id>: 확인하지 못함` |
  | `test_agent_compose.py::test_check_draft_reserves_retries_and_details_when_model_fills_budget` · `test_writing_help_reserves_retry_when_model_fills_budget` · `test_thread_summary_reserves_retries_when_model_fills_budget` | → `test_<유형>_model_filling_iterations_with_other_tools_ends_at_limit` : 모델이 매 반복 칸과 무관한 호출만 → `iterations == 8`, `failures` 에 `최대 반복(8회)에 도달해 멈췄습니다` 와 빈 칸별 `확인하지 못함`, 규칙(source rules) step 없음 |
  | `test_agent_graph.py::test_check_draft_prioritizes_tags_when_one_step_remains` | 삭제 (예약 개념 없음) |
  | `test_agent_graph.py::test_check_draft_keeps_both_required_tools_in_overlong_selection` | → `test_overlong_selection_runs_every_call` : 한 선택의 호출은 자르지 않는다 (tool 별 3회 상한 · 같은 호출 차단만) |
  | `test_agent_graph.py::test_failed_required_tool_keeps_retry_budget_when_model_keeps_calling_it` | → `test_tool_limit_marks_slot_unfillable` : 같은 tool 을 인자 바꿔 실패시키며 4회째 → 상한 차단 + "더 시도할 수 없음", 그 뒤 알림 없이 compose |
  | `test_agent_graph.py::test_failed_required_tool_is_retried_once_even_with_same_args` | → `test_blocked_call_marks_slot_unfillable` : 실패한 호출을 같은 인자로 다시 → 같은 호출 차단 + "더 시도할 수 없음", 8회 헛돌지 않음 |
  | `test_agent_graph.py::test_rules_supplement_writing_help` · `test_unsuccessful_rules_supplement_is_attempted_once` | → `test_model_ends_without_tools_is_reminded_once` (parametrize "끝" · `RuntimeError`) : 알림 1번, `iterations == 0`, `tags: 확인하지 못함` |
  | `test_agent_graph.py::test_check_draft_supplements_related_posts_and_tags` · `test_check_draft_supplements_required_candidate_after_model_tools` | → `test_check_draft_notice_lists_related_details` (parametrize `min_score` 0.0 · 0.55) : `detect_duplicate` 성공 뒤 알림에 문턱 이상 후보 앞 2개의 `관련 글 상세 #<id>` 줄, 모델이 그 `get_post` 를 부르면 끝, 모든 step `source == "llm"` |
  | `test_agent_graph.py::test_repeat_calls_are_blocked_and_count_toward_six_steps` | → `..._count_toward_iteration_limit` : 반복 상한 8 |
  | `test_agent_graph.py::test_step_limit_reports_missing_required_tool_even_without_tool_errors` · `test_step_limit_does_not_report_failure_when_all_required_tools_succeed` | → 반복 상한 기준으로 같은 뜻 유지 (`max_steps` 는 반복 수) |
  | `test_agent_graph.py::test_compose_fallback_shares_attempt_limits` · `test_compose_fallback_respects_max_steps` | → `test_rag_qa_has_no_code_search_fallback` : `rag_ask` 실패 후 모델이 끝내면 `search_posts` 는 실행되지 않고 `답변 또는 후보: 확인하지 못함` |
  | `test_agent_compose.py::test_rag_qa_failure_falls_back_to_search_candidates` | → 모델이 알림을 받고 `search_posts` 를 고르면 후보가 결과에 실린다 |
  | `test_agent_compose.py::test_thread_summary_rejects_wrong_args_and_recovers_with_rules` | → `..._recovers_after_notice` (모델이 알림 뒤 올바른 번호로) |
  | `test_agent_compose.py::test_run_request_without_a_model_finishes_with_rules` | → `test_run_request_without_a_model_reports_unchecked_slots` : tool 실행 0, 문서화된 키 모두 있음, 빈 칸별 `확인하지 못함` |
  | `test_agent_graph.py::test_selection_preserves_serializable_fields_and_thought_signature` · `test_agent_api.py::test_agent_run_reports_unserializable_selection_fields` · `test_agent_run_keeps_other_calls_after_checkpoint_value_error` | 체크포인터가 없으므로 → `test_selection_keeps_thought_signature_and_metadata` 하나로 : 선택 메시지의 `additional_kwargs` · `response_metadata` · `content` 가 손대지 않고 다음 LLM 입력에 들어간다 |
  | `test_agent_graph.py::test_graph_shape_and_mermaid` | 노드는 그대로, 간선에 `("select_tool", "select_tool", True)` · `("select_tool", "check_result", True)` 추가, 조건 이름은 `"tool 호출 있음"`, `"인자 오류만"`, `"다시 알림"`, `"끝"`, `"빈 칸 있음"`, `"완료 또는 상한"` |
  | `test_agent_graph.py::test_recursion_error_returns_last_state` | 체크포인터 없이 같은 단언 |

  새로 추가:
  - `test_all_invalid_selection_counts_as_iteration` : `invalid_tool_calls` 만 있는 응답 → `iterations == 1`, 다음 선택 입력의 알림 `최근 실패:` 줄에 그 이유.
  - `test_notice_follows_tool_messages` : 알림 메시지 바로 앞 메시지들이 그 반복의 `ToolMessage` 들이다.
  - `test_agent_log_has_one_line_per_node_and_final` 에 final 의 `iterations` · `empty_slots` 단언 추가.

  유지 (값만 새 설계에 맞게 — 9절 가드레일 · 10절 출력 칸): `test_per_tool_limit_and_tools_used_order`, `test_failed_mcp_tool_result_is_passed_to_the_next_selection`, `test_get_post_runs_over_mcp`, `test_selection_keeps_llm_message_metadata`, `test_selection_drops_positional_signatures_when_first_call_is_filtered`, `test_selection_with_huge_int_outside_tool_args_does_not_crash`, `test_check_draft_result_has_every_field`, `test_agent_run_check_example`, `test_agent_run_rejects_llm_tool_args_outside_int64_without_500`, `test_agent_run_rejects_unserializable_llm_tool_args`, `test_agent_run_does_not_repeat_same_failure` 와 나머지 API 입력 검사 테스트. `step_count` 단언은 `iterations` 로.

- [ ] **Step 2: 실패 확인** — `.venv/Scripts/python -m pytest -q tests/test_agent_graph.py tests/test_agent_api.py tests/test_agent_compose.py` → 새로 쓴 테스트들이 FAIL.
- [ ] **Step 3: 구현** — 위 규칙 1~10. "없애는 것" 표를 모두 지운다. `compose.needs_search_fallback` 삭제. README 57행은 "최대 반복 8회, 출력 칸이 빌 때 LLM 에게 알리고 LLM 이 다시 고른다, 채우지 못한 칸은 확인하지 못함으로 보고" 로, 90행의 규칙 보충 문장은 빈 칸 알림 기준으로 고친다.
- [ ] **Step 4: 통과 확인** — 같은 명령 PASS, 그리고 Global Constraints 의 `grep` 확인 명령 출력 없음.

### Task 4: 실제 키 스모크 스크립트

**Files:**
- Create: `scripts/agent_smoke.py`
- Test: `tests/test_agent_smoke.py`

**Interfaces:**
- Consumes: `app.agent.run.run_request`, `app.mcp.registry.context_from_env`.
- Produces: `python scripts/agent_smoke.py --out <dir>` — 세 요청을 차례로 돌린다:
  1. check_draft : `mode="check"`, draft body = 과제 10절 예시 입력 (`프로세스와 스레드 차이를 공부했는데 문맥 교환 비용이 아직 헷갈립니다.\n이 질문을 게시판에 올려도 될까요?`), request 도 같은 문장.
  2. rag_qa : `프로세스와 스레드 차이를 설명한 글을 찾아줘`.
  3. thread_summary : `#1 글 댓글 흐름을 정리해줘` (`post_id=1`).
  - 실행 전 `AGENT_LOG_PATH=<out>/agent_runs.jsonl`, `TOOL_LOG_PATH=<out>/tool_calls.jsonl` 로 둔다.
  - 요청마다 `<out>/summary.jsonl` 에 한 줄 : `{"case", "run_id", "intent", "tools_used", "steps": [{"tool","ok","summary"}], "failures", "empty_slots", "error"}` (`error` 는 예외 이름 · 메시지, 없으면 `null`). `empty_slots` 는 `failures` 중 `: 확인하지 못함` 으로 끝나는 줄의 label.
  - 표준 출력엔 case · intent · tools_used · 빈 칸 수만. **API 키 값은 어디에도 출력 · 기록하지 않는다.** 키가 없으면 종료 코드 2 와 "GEMINI_API_KEY 가 없습니다" 한 줄.

- [ ] **Step 1: 실패하는 테스트** — `test_agent_smoke.py` : `run_request` 를 monkeypatch 한 가짜로 `main(["--out", tmp])` → `summary.jsonl` 3줄, case 이름 `["check_draft", "rag_qa", "thread_summary"]`, 환경변수 `GEMINI_API_KEY="sk-test-secret"` 일 때 stdout 과 `tmp` 안 모든 파일에 `"sk-test-secret"` 이 없다; 키가 없으면 종료 2.
- [ ] **Step 2: 실패 확인** — `.venv/Scripts/python -m pytest -q tests/test_agent_smoke.py` FAIL.
- [ ] **Step 3: 구현** — `main(argv: list[str] | None = None) -> int`. `load_dotenv()` 로 `.env` 를 읽는다.
- [ ] **Step 4: 통과 확인** — 같은 명령 PASS.

## 실행 · 검증 · 스모크 (Claude Code)

- 하네스 : `.ai/project.json` 의 `branch` 를 `feat/agent-goal-loop` 로, `extraChecks` 에 `node --test tests/test_new_check.js` (커밋하지 않음). Task 마다 하네스가 빠른 묶음을 돌리고 통과분만 커밋.
- 독립 검증 : 구현(Codex)과 다른 맥락 — opus-critic. 넘기는 것은 설계 · 요구사항 위치와 실행 방법만. 기록 `.ai/runs/agent-goal-loop/`.
- 스모크 : `data/` 에 seed · 색인을 만든 뒤 `scripts/agent_smoke.py --out .ai/runs/agent-goal-loop/smoke`. 함수 호출 · 응답 짝 · thought signature 오류가 없는지와 빈 칸으로 끝난 실행 수를 본다.

### Task 5: 독립 검증 후속 수정 (`.ai/runs/agent-goal-loop/verify-opus.md` H1 · M1 · M3 · L1)

**Files:**
- Modify: `app/agent/graph.py`, `README.md` (91행 근처 "필수 도구 몫의 단계를 남기고 규칙으로 직접 부르게 했다" 문장)
- Test: `tests/test_agent_graph.py`

규칙 (설계 1.2 · 1.3 그대로 — Task 3 규칙 5 를 고친다):

1. **H1** — 칸의 `tools` 가 여럿이면 (rag_qa `answer` = `rag_ask` · `search_posts`) 호출 하나가 차단 · 영구 오류여도 칸을 채울 수 없는 칸으로 두지 않는다. 그 칸의 **모든** tool 이 막혔을 때만 (같은 tool 이 tool 별 3회 상한에 닿았거나, 그 tool 의 호출이 차단 · 영구 오류를 받음) `unfillable` 에 넣는다. 응답 메시지의 "더 시도할 수 없음" 꼬리도 그때만 붙인다. 나머지 tool 이 남았으면 꼬리 대신 ` (이 칸(<label>)은 <남은 tool 들> 로 채울 수 있음)` 을 붙인다.
2. **M1** — `check_result` 에서, 알릴 빈 칸 중 채울 tool 이 **모두** tool 별 3회 상한(`call_counts`)에 닿은 칸은 알림 전에 `unfillable[key] = "tool 별 상한(3회)에 닿아 더 시도할 수 없음: <tools>"` 로 두고 그 문장을 `failures` 에 한 줄 남긴다 (알림이 막힌 tool 을 계속 요구하지 않게).
3. **L1** — 상태에 새로 들어가는 `failures` 는 이미 있는 문장과 같으면 넣지 않는다 (`run_tools` · `check_result` · `compose` 모두. select_tool 은 이미 그렇게 한다).
4. **M3** — README 의 낡은 문장을 빈 칸 알림 기준으로 고친다.

- [ ] **Step 1: 실패하는 테스트** (`tests/test_agent_graph.py`)
  - `test_rag_qa_blocked_rag_ask_still_allows_search_posts` : 색인 없음(또는 `rag_ask` 실패), 모델 선택 `rag_ask(q)` → 같은 `rag_ask(q)` (같은 호출 차단) → `search_posts({"keyword": "TCP"})` → "끝". `search_posts` 가 실행되어 `tools_used` 에 있고, `unfillable` 에 `answer` 없음, `failures` 에 `답변 또는 후보: 확인하지 못함` 없음.
  - `test_slot_with_all_tools_at_limit_is_not_requested_again` : check_draft, 모델이 `get_post` 를 관련 글이 아닌 번호로 3회 쓴 뒤 `detect_duplicate` · `suggest_tags` 를 부르고 끝냄 → 그 뒤 알림 메시지들에 `관련 글 상세` 줄이 없고, `failures` 에 `tool 별 상한(3회)에 닿아 더 시도할 수 없음` 이 든 줄이 있다.
  - `test_repeated_same_failure_is_reported_once` : rag_qa, `get_post({"post_id": 999})` 를 10번 → `failures` 에서 같은 문장이 한 번씩만.
- [ ] **Step 2: 실패 확인** — `.venv/Scripts/python -m pytest -q tests/test_agent_graph.py` 의 새 테스트 FAIL.
- [ ] **Step 3: 구현** — 위 규칙 1~4.
- [ ] **Step 4: 통과 확인** — 같은 명령 PASS, 기존 테스트도 PASS.

### Task 6: 선택 실패 시 기본 tool 1회 (주인 결정 12-14, 과제 9절 "최소 1회 호출")

결정문 원문 : `.ai/runs/agent-goal-loop/fallback/decision.md`. 기본 tool 매핑은 설계 1.2 출력 칸과 모두 맞는다 (thread_summary 번호 있음은 칸이 둘인데 `get_post` 가 "글" 칸을 채운다).

**Files:**
- Modify: `app/agent/graph.py`, `app/agent/state.py`
- Test: `tests/test_agent_graph.py` (그래프 모양 테스트 포함), `tests/test_agent_compose.py` (`test_run_request_without_a_model_reports_unchecked_slots` 기대값)

**Interfaces:**
- 상태 : `selection_failed: bool` — 가장 최근 `select_tool` 의 모델 호출이 예외(모델 없음 포함)로 끝났으면 참, 모델이 응답했으면 거짓.
- 새 노드 `fallback` : `select_tool` 의 `"끝"` 경로에서 조건이 맞으면 `fallback` → `compose`, 아니면 `compose`. 조건 이름 `"기본 tool"`.
- `steps[].source` 는 `"llm"` 또는 `"fallback"`.

규칙:
1. **조건** : `selection_failed` 가 참이고 `state["steps"]` 가 비었을 때만 (성공 · 실패 · 차단 포함 tool 호출 0회). LLM 이 스스로 끝낸 경우(모델 응답이 있고 tool 없음) · 반복 상한 도달(`check_result` → compose 경로) · 인자 오류만 낸 경우에는 보충하지 않는다 (D4 유지).
2. **기본 tool · 인자** (설계 1.2 출력 칸 기준)
   - rag_qa → `rag_ask {"question": request}`
   - thread_summary (post_id 있음) → `get_post {"post_id": post_id}`
   - check_draft · duplicate_check → `detect_duplicate {"body": 초안 본문(없거나 공백이면 request), "title": 초안 제목(있을 때만)}`
   - writing_help → `suggest_tags` (같은 인자)
   - 그 밖 (thread_summary 번호 없음 등) → `search_posts {"keyword": intent.extract_keyword(request) 또는 request.strip()[:100]}`. 둘 다 비면 호출하지 않고 `failures` 에 `기본 tool 을 부를 인자가 없습니다` .
3. **같은 실행 경로** : `run_tools` 의 호출 처리(같은 호출 차단 · tool 별 3회 상한 · target 검사 · 채울 수 없는 칸 꼬리 · steps · tools_used · failures)를 함수 하나로 빼서 `run_tools` 와 `fallback` 이 함께 쓴다. MCP 입력 검증도 그대로 거친다. `fallback` 은 `AIMessage(content="", tool_calls=[호출])` 과 그 `ToolMessage` 를 대화에 넣는다. 반복 수(`iterations`)는 늘리지 않는다.
4. **드러내기** : step `source == "fallback"`, 성공하면 `tools_used` 에 이름. 실행 로그에 `node == "fallback"` 줄(`tool`, `ok`)을 남긴다. compose 는 fallback step 이 있으면 `answer` 맨 앞에 `모델을 쓸 수 없어 기본 tool(<이름>)로 대신했습니다.` 한 줄을 넣는다.

- [ ] **Step 1: 실패하는 테스트**
  - `test_fallback_runs_default_tool_when_model_is_missing` (parametrize 5유형 + thread_summary 번호 없음) : 모델 없음(`model=None`) → steps 가 정확히 1개, `source == "fallback"`, tool 이 위 매핑, `tools_used` 에 있음(성공 시), `answer` 가 `모델을 쓸 수 없어 기본 tool(` 로 시작, 실행 로그에 `node == "fallback"` 한 줄.
  - `test_fallback_runs_once_after_two_model_errors` : 가짜 모델이 선택에서 `RuntimeError` 를 두 번 (첫 선택 · 다시 알림 뒤) → fallback 1회, `iterations == 0`.
  - `test_no_fallback_when_model_ends_by_itself` : 가짜 모델이 "끝" 두 번 → steps 비어 있음.
  - `test_no_fallback_at_iteration_limit` : `max_steps=2`, 모델이 칸과 무관한 호출만 → fallback step 없음, `최대 반복(2회)에 도달해 멈췄습니다`.
  - `test_no_fallback_after_any_tool_call` : 모델이 실패하는 호출 1회 뒤 예외 두 번 → fallback 없음.
  - `test_fallback_goes_through_input_validation` : check_draft 초안 본문이 5000자를 넘는 경우 등 MCP 검증 실패 → step `ok == False`, `invalid_input` 이유가 `failures` 에.
  - 그래프 모양 테스트 : 노드에 `fallback`, 간선 `("select_tool", "fallback", True)` · `("fallback", "compose", False)`, 조건 이름 `"기본 tool"` 추가.
- [ ] **Step 2: 실패 확인** — `.venv/Scripts/python -m pytest -q tests/test_agent_graph.py tests/test_agent_compose.py` 새 테스트 FAIL.
- [ ] **Step 3: 구현** — 위 규칙 1~4.
- [ ] **Step 4: 통과 확인** — 같은 명령 PASS, `.venv/Scripts/ruff check .` 통과.

### Task 7: 대체 경로 검증 지적 처리 (결정 `.ai/runs/agent-goal-loop/fallback-2/decision.md`)

Task 6 의 규칙 1 · 2 · 4 를 아래로 바꾼다. 나머지 Task 6 규칙은 그대로.

**Files:**
- Modify: `app/agent/graph.py`, `app/agent/state.py`, `README.md` (57행 Agent 문단)
- Test: `tests/test_agent_graph.py`

**Interfaces:**
- 상태 : `attempts: int` — 이 실행에서 tool 호출 **시도** 수. `execute_calls` 가 처리한 호출(성공 · 실패 · 같은 호출 차단 · 상한 차단 · MCP 입력 검증 실패) 수 + `select_tool` 에서 걸러낸 호출(`invalid_tool_calls` · JSON 으로 바꿀 수 없는 인자) 수.

규칙:
1. **조건 (Task 6 규칙 1 대체)** : 마지막 `select_tool` 의 모델 호출이 예외(모델 없음 포함)로 끝났고 (`selection_failed`) **`attempts == 0`** 일 때만 보충한다. 인자 오류만 낸 선택이 한 번이라도 있었으면 보충하지 않는다. "끝"으로 스스로 끝낸 뒤 다시 알림에서 예외가 난 경우는 `attempts == 0` 이면 보충한다. 반복 상한 도달 경로는 그대로 보충하지 않는다.
2. **rag_qa (Task 6 규칙 2 대체 부분)** : `rag_ask {"question": request}` 를 먼저 부르고, 그 step 이 실패하면 `search_posts {"keyword": extract_keyword(request) 또는 request.strip()[:100]}` 를 한 번 더 부른다 (둘 다 `source == "fallback"`). 다른 유형은 Task 6 매핑 그대로, 실패하면 그 실패 이유가 `failures` 와 답변 꼬리말에 그대로 남는다.
3. **로그 (Task 6 규칙 4 보강)** : `node == "fallback"` 줄은 부른 호출마다 하나씩, `tool` · `args`(JSON 문자열, 200자 자름 — `run_tools` 줄과 같은 방식) · `ok` 를 남긴다.
4. **안내** : fallback step 중 하나라도 성공하면 `모델을 쓸 수 없어 기본 tool(<성공한 이름>)로 대신했습니다.`, 모두 실패하면 `모델을 쓸 수 없어 기본 tool(<이름들, 쉼표>)을 시도했지만 실패했습니다.`
5. **README** : Agent 문단에 "LLM 선택이 실패해 tool 시도가 0회면 유형별 기본 tool 을 한 번 부른다(rag_qa 는 rag_ask 실패 시 search_posts 까지), 출처는 fallback 으로 표시" 를 넣는다.

- [ ] **Step 1: 실패하는 테스트** (`tests/test_agent_graph.py`)
  - `test_rag_qa_fallback_uses_search_posts_when_rag_ask_fails` : model=None, 색인 없음(또는 rag_ask 실패) → steps 가 `[("rag_ask", False, "fallback"), ("search_posts", True, "fallback")]`, `tools_used == ["search_posts"]`, `답변 또는 후보: 확인하지 못함` 이 failures 에 없음, 안내가 `기본 tool(search_posts)로 대신했습니다`.
  - `test_rag_qa_fallback_stops_after_rag_ask_success` : model=None, 색인 있음 → steps 가 rag_ask 하나.
  - `test_no_fallback_after_invalid_only_selection` : 가짜 모델이 `invalid_tool_calls` 만 있는 응답 → 예외 → 예외 → fallback step 없음.
  - `test_fallback_after_self_end_then_reminder_error` : 가짜 모델이 "끝" → (다시 알림 뒤) `RuntimeError` → fallback 1회.
  - `test_no_fallback_when_iteration_limit_is_zero` : `max_steps=0`, model=None → steps 비어 있음, failures 에 `최대 반복(0회)에 도달해 멈췄습니다` (상한 규칙만으로 막히는지 확인 — 기존 `test_no_fallback_at_iteration_limit` 도 유지하되 fallback 노드 로그 줄이 없음을 단언에 추가).
  - `test_fallback_log_records_args` : model=None, writing_help → `node == "fallback"` 줄의 `args` 에 초안 본문이 들어 있다.
  - `test_fallback_reports_failure_honestly` : model=None, check_draft, 색인 없음 → `failures` 에 `detect_duplicate:` 실패 이유, 답변 첫 줄이 `…을 시도했지만 실패했습니다.`
  - 기존 `test_no_fallback_after_any_tool_call` 등 Task 6 테스트는 새 정의에 맞게 유지.
- [ ] **Step 2: 실패 확인** — `.venv/Scripts/python -m pytest -q tests/test_agent_graph.py` 새 테스트 FAIL.
- [ ] **Step 3: 구현** — 규칙 1~5.
- [ ] **Step 4: 통과 확인** — 같은 명령 PASS, `.venv/Scripts/ruff check .` 통과.
