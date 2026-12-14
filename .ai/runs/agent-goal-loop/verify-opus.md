# 독립 검증 — feat/agent-goal-loop (ce66b2e..HEAD, opus-critic, 2026-12-14)

## 판정 : 조건부 통과

- 설계 1.2 · 1.3 · D3 · D4 · D5 는 코드에 들어 있고, 내가 직접 돌린 전체 테스트가 모두 통과했다.
- 조건 : 아래 [높음] 1건(rag_qa 대안 tool 이 남았는데 칸을 막아 버림)을 고치거나, 설계 해석으로 받아들일지 사용자가 정해야 한다.
- 과제 9절 "tool 최소 1회 호출"은 이제 코드가 보장하지 않는다. LLM 에 달려 있다 (설계 D5 의 의도된 대가지만 사용자 확인 필요).

## 직접 실행한 명령

| 명령 | 기대 | 실제 |
|---|---|---|
| `.venv/Scripts/python -m pytest -q` | 전부 통과 | 319 passed, 0 failed (78.10s) |
| `node --test tests/test_new_check.js` | 전부 통과 | tests 5, pass 5, fail 0 |
| "없애는 것" grep (계획 확인 명령 + `_related_ids`·`additional_kwargs`·`checkpointer`·`step_count`) on `app/` | 출력 없음 | `route_source: "rules"` 2줄만 (분류 출처라 범위 밖). 나머지 없음 |
| 저장소 밖 탐침 테스트 6개 (scratchpad `probe/test_probe.py`, FakeToolModel, 네트워크 없음) | — | 6 passed, 결과는 아래 "위험 · 반례" |
| `git show ce66b2e:<test>` 와 지금 테스트 이름 비교 | 계획 Step 1 표대로 | 표대로 (아래 5번) |

## 1. 요구사항 대조표

| 항목 | 판정 | 근거 |
|---|---|---|
| 1.2 유형별 출력 칸 (5유형, thread_summary 번호 유무, rag_qa 둘 중 하나) | 됨 | `app/agent/slots.py:43-63` |
| 1.2 관련 글 상세 = 문턱 이상 앞 2개 get_post, 0개면 채워짐, 성공 결과로만 판정 | 됨 | `slots.py:27-40`, `slots.py:71-75` (`step["ok"]`) |
| 1.3 빈 칸 알림을 tool 결과 뒤에 | 됨 | `graph.py:233-240` (run_tools 다음 노드), 테스트 `test_notice_follows_tool_messages` |
| 1.3 알림 내용 (빈 칸 · 최근 실패 · 남은 반복) | 됨 | `graph.py:53-61` |
| 1.3 tool 없이 끝내면 한 번만 다시 알림, 반복으로 안 셈 | 됨 | `graph.py:159-161`, `reminded` 플래그. 테스트 `test_model_ends_without_tools_is_reminded_once` (iterations == 0) |
| 1.3 채울 수 없는 칸 (같은 호출 차단 · 3회 상한 · 영구 오류) → 메시지에 표시 · 알림에서 뺌 · failures | 됨, 단 결함 있음 | `graph.py:210-216`, `graph.py:49-50`. 대안 tool 이 있는 칸도 막음 (결함 H1) |
| 1.3 유지 가드레일 : 반복 상한 · 같은 호출 차단 · tool 별 3회 · 실패 이유 반영 · 사용 tool 목록 · JSONL 로그 | 됨 | `graph.py:185-188`, `graph.py:244-246`, `compose.py:73-82`, `graph.py:28-46` |
| 1.3 없애는 것 전부 | 됨 | grep 출력 없음. `compose.needs_search_fallback` 삭제 (diff) |
| 1.3 큰 정수 인자 → pydantic `invalid_input` → failures, 500 아님 | 됨 | 별도 검사 없음 (`graph.py` 전체), 테스트 `test_agent_run_rejects_llm_tool_args_outside_int64_without_500` (2**63, 2**64, -(2**63)-1) |
| 1.3 호출 출처를 상태에 (`steps[].source = "llm"`) | 됨 | `graph.py:223` |
| 1.3 `pending_index_count` (MCP 출력 · 결과 · 화면) | 됨 (항상 0) | `app/mcp/tools.py:141-156`, `compose.py:55`, `static/js/new.js:47-49`. 계산은 범위 밖 (계획에 명시) |
| D3 반복 1회 = 선택 1번 + 그 호출들 | 됨 | `graph.py:229` (+1 per run_tools), `test_per_tool_limit_and_tools_used_order` (호출 7개 → iterations 1) |
| D3 전부 인자 오류도 1회 | 됨 | `graph.py:234`, `test_all_invalid_selection_counts_as_iteration` |
| D3 max_steps 기본 8 | 됨 | `graph.py:108`, `graph.py:285`, `run.py:7`, API 는 기본값 사용 `app/ai_api.py:112` |
| D4 상한 도달 시 코드 보충 없음, 빈 칸 "확인하지 못함" | 됨 | `graph.py:242-251`, `test_*_model_filling_iterations_with_other_tools_ends_at_limit` 3개 |
| D5 단계 예약 · 규칙 보충 · compose 대체 검색 · 체크포인터 제거 | 됨 | grep, `run_graph` 는 `astream(stream_mode="values")` `graph.py:300-313` |
| 1.4 실제 Gemini 가 알림 메시지를 받아 주는지 | 확인 못함 | 스모크 스크립트만 있음 (`scripts/agent_smoke.py`), 실행 기록은 검증 범위 밖 |
| 9절 요청 유형 분류 | 됨 | 기존 `intent.py`, 바뀌지 않음 |
| 9절 RAG 또는 MCP tool 최소 1회 호출 | 애매함 | 이제 LLM 이 안 고르면 0회. 모델 없음 시 0회를 테스트가 정답으로 박음 `tests/test_agent_compose.py:320,330` |
| 9절 최대 반복 횟수 | 됨 | 위 D3 |
| 9절 같은 tool 무한 반복 방지 | 됨 | `graph.py:185-188`, `test_repeat_calls_are_blocked_and_count_toward_iteration_limit` |
| 9절 실패 이유를 최종 답변에 | 됨 | `compose.py:73-82` 꼬리말, 각 테스트의 `failures` 단언 |
| 9절 사용한 tool 목록 | 됨 | `compose.py:74` |
| 9절 실행 로그 저장 | 됨 | `test_agent_log_has_one_line_per_node_and_final` (final 에 iterations · empty_slots) |
| 10절 출력 6항목 (중복 · 관련 글 · 새 글/댓글 제안 · 개선 제목 · 태그 · tool 목록) | 됨 (가짜 모델 기준) | `compose.py:134-158`, `test_check_draft_result_has_every_field`, `test_agent_run_check_example` 유지. 실제 Gemini 로는 입증 안 됨 |
| 10절 3·4단계 (유사 글 검색 · MCP 로 상세 조회)가 실제로 일어남 | 애매함 | 이제 LLM 선택에만 의존. 코드는 알림만 한다 |

## 2. 위험 · 반례 (직접 실행해 확인)

1. [H1] rag_qa : `rag_ask` 가 실패한 뒤 LLM 이 같은 인자로 다시 부르면 "답변 또는 후보" 칸 전체가 채울 수 없는 칸이 되어 바로 compose 로 간다. `search_posts` 로 채울 기회가 없다.
	- 입력 : 색인 없음, 모델 선택 `rag_ask(q)` → `rag_ask(q)` → (`search_posts` 준비)
	- 실제 : 모델 호출 3회(분류 + 선택 2)로 끝, `unfillable={"answer": ...}`, `result={"candidates": []}`, failures 에 `답변 또는 후보: 확인하지 못함`. 세 번째 선택(`search_posts`)은 불리지 않음.
	- 원인 : `graph.py:210-213` 이 칸의 `tools` 가 여럿이어도 한 tool 차단으로 칸 전체를 막는다. 설계 1.2 의 "rag_ask 성공, 아니면 search_posts 성공" 과 어긋난다.
	- 테스트 공백 : `test_rag_qa_model_selects_search_candidates_after_notice` 는 LLM 이 차단 없이 바로 search_posts 로 바꾸는 경우만 본다.
2. [M1] 칸을 채울 tool 이 이미 3회 상한에 닿았는데, 알림은 그 tool 을 계속 요구한다.
	- 입력 : check_draft, 선택 1 = `get_post(2,3,4)`, 선택 2 = `detect_duplicate`+`suggest_tags`, 이후 "끝"
	- 실제 : 알림 2개가 `- 관련 글 상세 #1: get_post(post_id=1) 성공 필요` 를 되풀이 (불가능한 호출 요구). 최종 failures 는 `관련 글 상세 #1: 확인하지 못함` 뿐, "tool 별 상한" 이라는 이유는 안 남는다 (LLM 이 시도하지 않았으므로). 칸이 unfillable 이 되려면 LLM 이 일부러 막힌 호출을 한 번 더 해야 한다.
3. [M2] 9절 "최소 1회 tool 호출" 보장 상실 : 모델 없음 · 모델이 계속 예외면 tool 0회 (`P8` : steps `[]`). 시연 중 Gemini 429 가 연속 2번이면 "AI로 점검"이 중복 판단 · 관련 글 · 태그 모두 비어 나온다. 설계 D5 의 의도된 결과지만 과제 필수 항목과 충돌 가능.
4. [M3] README 91행이 지금 동작과 반대 : "실행기가 필수 도구 몫의 단계를 남기고 규칙으로 직접 부르게 했다" 가 그대로 남음 (`README.md:91`). 계획은 90행만 고치라고 했지만 결과적으로 README 가 사실과 다르다. (`docs/impl/*` 는 계획상 이 브랜치 범위 밖이라 결함으로 세지 않음.)
5. [L1] 칸과 무관한 같은 실패 호출 반복은 8회를 다 쓴다 : rag_qa 에서 `get_post(999)` 10번 → iterations 8, 모델 호출 9회, failures 에 `같은 호출 반복 차단` 이 7번 중복 (`P10`). 상한이 막아 주므로 무한은 아님. 답변 꼬리말이 길어진다.
6. [L2] 모델 예외 시 HumanMessage 두 개가 연달아 들어간다 (check_result 알림 + 다시 알림) : `P9` 마지막 입력 `[ToolMessage, HumanMessage, HumanMessage]`. 실제 Gemini 가 받아 주는지는 미확인.
7. [L3] 모델이 없을 때도 다시 알림을 한 번 보내고 select_tool 을 한 번 더 돈다 (`P8` notices 1). 해는 없지만 로그가 한 줄 더 생긴다.
8. [L4] `GraphRecursionError` 경로는 D4 의 "확인하지 못함" 줄을 넣지 않고 `result` 도 `{}` 다 (`graph.py:308-312`). 정상 경로 최대 노드 수는 약 27로 상한 42 보다 작아 실제로는 닿기 어렵다.
9. 확인한 정상 동작 : 인자 오류만 12번 → iterations 8 에서 멈춤 (`P7`), 큰 정수 인자 → 200 + `invalid_input`.

## 3. 고칠 것 목록

- 높음
	- H1 : 칸의 `tools` 가 둘 이상이면 한 tool 의 차단 · 영구 오류로 칸 전체를 unfillable 로 하지 않는다 (남은 tool 이 모두 막혔을 때만). 반례 테스트 추가 : rag_ask 차단 뒤 search_posts 로 후보가 채워져야 한다.
- 중간
	- M1 : 알림을 만들 때, 칸을 채울 tool 이 모두 `call_counts >= TOOL_LIMIT` 이면 그 칸을 미리 unfillable 로 표시하고 이유(`tool 별 상한`)를 failures 에 남긴다. 또는 알림 hint 에 "상한 도달" 을 적는다.
	- M2 : 9절 "최소 1회 호출" 을 LLM 에만 맡길지 사용자 결정이 필요. 유지한다면 README · 보고서에 "LLM 이 실패하면 tool 0회일 수 있음" 을 한계로 명시.
	- M3 : `README.md:91` 문장을 새 설계에 맞게 고치거나 지운다.
- 낮음
	- L1 : `failures` 의 같은 문장 중복 제거 (꼬리말 길이).
	- L2 : 연속 HumanMessage 를 실제 키 스모크로 확인.
	- L3 · L4 : 선택 사항.

## 4. 계획 대비 다른 점

- `AgentState` 에 계획에 없던 `reminder_pending` · `recent_failures` 추가 (`state.py`). 동작상 필요한 보조 칸이라 문제 아님.
- 영구 오류 범위를 `not_found` 하나로 한정 (`graph.py:210`). 계획이 "Claude Code 해석"이라 표시한 그대로.
- README 는 57 · 90행만 고쳐 91행이 낡은 채 남음 (M3).
- `pending_index_count` 는 계획대로 항상 0.
- 그 밖에는 계획 Step 1 테스트 표와 일치 : 지워진 테스트 24개 모두 표의 "지우거나 다시 쓸" 목록 안이고, 유지 목록 15개(`test_check_draft_result_has_every_field`, `test_agent_run_check_example`, `test_per_tool_limit_and_tools_used_order`, `test_agent_run_rejects_llm_tool_args_outside_int64_without_500`, `test_graph_shape_and_mermaid`, `test_recursion_error_returns_last_state` 등)는 모두 남아 있다. 9절 가드레일 · 10절 출력 칸 테스트 중 삭제된 것은 없다.

## 5. 확인하지 못한 범위

- 실제 Gemini 가 빈 칸 알림 · 함수 호출/응답 짝 · thought signature 를 받아 주는지 (설계 1.4). 네트워크 금지로 실행하지 않음.
- 실제 LLM 이 알림을 받고 올바른 tool 을 고르는 비율, 반복 8회가 충분한지 — 가짜 모델은 각본대로만 움직인다.
- 브라우저에서 "아직 색인 중인 글 N개" 표시 (node 단위 테스트만 확인).
- `scripts/agent_smoke.py` 실제 실행 (키 마스킹은 코드만 읽음, 테스트는 전체 묶음 안에서 통과).
- 2장 · 3장 (PostgreSQL · 작업 대기열 · CI) — 이 브랜치 범위 밖.
