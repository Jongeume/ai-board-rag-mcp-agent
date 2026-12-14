# 독립 검증 2차 — feat/agent-goal-loop HEAD 0bd2881 (ce66b2e..HEAD, 중점 8b0b481 · origin/dev 병합 뒤), opus-critic, 2026-12-14

## 판정 : 조건부 통과

- Task 5 규칙 1~4 (H1 · M1 · L1 · M3) 는 코드에 들어 있고, 이전 반례를 저장소 밖 탐침으로 다시 돌려 고쳐진 것을 직접 확인했다.
- 다시 알림 1회 · 반복 8회 · 상한 도달 시 "확인하지 못함" · 9절 가드레일 · 10절 출력 칸은 깨지지 않았다 (탐침 + 전체 테스트).
- integration marker 는 pytest.ini 정의와 맞는다. 이 브랜치가 더한 테스트 중 Flask · MCP · LangGraph · Chroma 를 실제로 쓰는 것이 빠른 묶음에 섞인 것은 없다.
- 조건 (코드 결함이 아니라 결정) : 과제 9절 "RAG 또는 MCP tool 최소 1회 호출" 을 코드가 보장하지 않는다 (모델 없음 · 모델 연속 예외 시 tool 0회). 설계 D5 의 결과지만 과제 필수 항목과 충돌할 수 있어 사용자가 받아들일지 정해야 한다.
- 높음 심각도 코드 결함은 찾지 못했다.

## 직접 실행한 명령

| 명령 | 기대 | 실제 |
|---|---|---|
| `.venv/Scripts/python -m pytest -q -p no:cacheprovider` | 전부 통과 | 322 passed, 0 failed (75.22s) |
| `.venv/Scripts/ruff check .` | 오류 없음 | All checks passed!, 종료 0 |
| `.venv/Scripts/python -m pytest -q -p no:cacheprovider -m "not integration"` | 전부 통과 | 153 passed, 169 deselected (4.76s) |
| `node --test tests/test_new_check.js` | 전부 통과 | tests 5, pass 5, fail 0 |
| 계획 "없애는 것" grep (+ `step_count` · `checkpointer`) on `app/` | 출력 없음 | 출력 없음 (grep 종료 1) |
| `-m "not integration" --collect-only` 파일별 개수 + AST 로 표시 없는 테스트의 고정물 · 호출 검사 | 이 브랜치 새 테스트 중 통합 성격이 빠른 묶음에 없음 | test_agent_slots 6 · test_agent_smoke 3 만 이 브랜치 몫, 둘 다 Flask 앱 · MCP 세션 · 그래프 실행 · Chroma 없음 |
| 저장소 밖 탐침 11개 (scratchpad `probe/test_probe2.py`, FakeToolModel, `tests/test_agent_graph.py` 의 `ctx` · `run` 재사용, 네트워크 없음) | — | 11 passed, 결과는 아래 |
| `git status --short` (검증 뒤) | 변경 없음 | 출력 없음 |

## 1. 요구사항 대조표

| 항목 | 판정 | 근거 |
|---|---|---|
| Task 5-1 (H1) 칸의 모든 tool 이 막혔을 때만 unfillable, 아니면 "<남은 tool> 로 채울 수 있음" | 됨 | `app/agent/graph.py:219-233`. 탐침 H1 : `rag_ask(q)`→같은 `rag_ask(q)`→`search_posts` 가 실행됨, `unfillable={}`, 차단 메시지 끝 `(이 칸(답변 또는 후보)은 search_posts 로 채울 수 있음)` |
| 설계 1.2 rag_qa "rag_ask 성공, 아니면 search_posts 성공" | 됨 | `slots.py:53-54`, 위 탐침. rag_ask 3회 상한 뒤에도 search_posts 로 채움 (탐침 H1-limit, iterations 5, tools_used `[search_posts]`) |
| Task 5-2 (M1) 채울 tool 이 모두 상한인 칸은 알림 전에 unfillable + failures | 됨 | `graph.py:253-276`. 탐침 M1 : get_post(2,3,4) 뒤 detect_duplicate+suggest_tags → 그 뒤 알림 없이 compose, failures `tool 별 상한(3회)에 닿아 더 시도할 수 없음: get_post` · `관련 글 상세 #1: 확인하지 못함`, 모델 선택 호출 4번으로 끝 |
| Task 5-3 (L1) failures 중복 제거 (run_tools · check_result · compose) | 됨 | `graph.py:57-58`, `:249`, `:275`, `:283-289`. 탐침 L1 : get_post(999)×10 → failures 4줄, 중복 없음 |
| Task 5-4 (M3) README 낡은 문장 | 됨 | `README.md:91` 이 빈 칸 알림 기준으로 바뀜. `README.md:57` 도 8회 · 확인하지 못함 |
| 설계 1.3 채울 수 없는 칸 (같은 호출 차단 · 3회 상한 · 영구 오류) | 됨 | `graph.py:219-233` (호출 시점), `:257-266` (상한 선제). check_draft `duplicate` → `detail` 연동 `:231-232`, 탐침 dup-invalid 에서 둘 다 unfillable |
| 1.3 다시 알림은 한 번 · 반복으로 안 셈 | 됨 | `graph.py:167`. 탐침 remind : tool 1회 뒤 "끝"×3 → 알림 2개(check_result 1 + 다시 알림 1), iterations 1. 탐침 exc : 예외 2번 → iterations 0, 모델 호출 4 |
| D3 반복 8회 (선택 1 + 실행) · 인자 오류만도 1회 | 됨 | `graph.py:248`, `:254`. 탐침 limit : 무관 호출 12개 준비 → iterations 8, 모델 호출 10 (분류 1 + 선택 8 + compose 1) |
| D4 상한 도달 시 보충 없음 · "확인하지 못함" | 됨 | `graph.py:280-282`. 탐침 limit · L1 의 failures 에 `최대 반복(8회)에 도달해 멈췄습니다` + `<label>: 확인하지 못함` |
| D5 없애는 것 전부 | 됨 | grep 출력 없음 |
| 9절 같은 tool 무한 반복 방지 · 최대 반복 | 됨 | `graph.py:194-197`, 위 탐침 |
| 9절 실패 이유 · 사용 tool 목록 · 실행 로그 | 됨 | `compose.py` 꼬리말(코드 미변경), `graph.py:45-50` final 로그. 전체 테스트 통과 |
| 9절 RAG 또는 MCP tool 최소 1회 호출 | 애매함 (결정 필요) | 탐침 exc : steps `[]`, tools_used `[]`. `test_run_request_without_a_model_reports_unchecked_slots` 가 0회를 정답으로 둠 |
| 10절 출력 6항목 | 됨 (가짜 모델 기준) | 탐침 M1 result 키 `duplicate · related_posts · recommendation · improved_title · suggested_tags · pending_index_count`, tool 목록은 꼬리말. 실제 Gemini 로는 입증 안 함 |
| CI marker (pytest.ini `integration: exercises Flask, MCP, LangGraph, Chroma, ...`) | 됨 | test_agent_graph · compose · api 는 `pytestmark` (`tests/test_agent_graph.py:19` 등), `test_detect_duplicate_reports_pending_index_count` 에 표시 (0bd2881). 표시 없는 test_agent_slots 는 순수 dict, test_agent_smoke 는 run_request 를 가짜로 바꿔 그래프 · MCP 를 실행하지 않음 (import 만) |

## 2. 위험 · 반례 (직접 실행)

1. [중간 · 결정] 9절 "최소 1회 tool 호출" 미보장
	- 입력 : writing_help, 모델이 `RuntimeError("429")` 두 번
	- 실제 : steps 0, tools_used `[]`, failures `tool 선택 LLM 실패: 429` · `추천 태그: 확인하지 못함`
	- 시연 중 429 두 번이면 "AI로 점검" 의 중복 판단 · 관련 글 · 태그가 모두 빈다
2. [낮음] 칸과 무관한 같은 실패 호출 반복은 여전히 8회를 다 쓴다 (L1 은 중복 문구만 고침)
	- 입력 : rag_qa, `get_post(999)` × 10
	- 실제 : iterations 8, 모델 호출 9 (분류 포함), 알림 7개. failures 는 4줄로 줄었다
	- 실제 Gemini 에서는 할당량 · 지연 낭비. 계획 Task 5 범위 밖이라 결함이 아니라 남은 위험
3. [낮음] M1 이유 문구가 사실과 다를 수 있다
	- 입력 : rag_qa, `rag_ask(q)` 실패 → 같은 `rag_ask(q)` 차단 → `search_posts({"keyword": 0|1|2})` 인자 오류 3회
	- 실제 : `unfillable["answer"] = "tool 별 상한(3회)에 닿아 더 시도할 수 없음: search_posts"`. rag_ask 는 상한이 아니라 같은 호출 차단이었는데 이유에 안 나온다 (`graph.py:263-264`)
	- 이유 문장에 칸 label 이 없어, 서로 다른 칸 두 개가 같은 이유로 막히면 중복 제거로 한 줄만 남는다 (`관련 글 상세 #<id>: 확인하지 못함` 줄은 칸마다 남으므로 정보 손실은 작다)
4. [낮음 · 설계 해석] 한 번 같은 호출 차단을 받은 tool 은 다른 인자로 아직 시도할 수 있어도 "막힌 tool" 로 센다
	- 입력 : rag_qa, `rag_ask(q)` → `rag_ask(q)` 차단 → `search_posts({"keyword": 5})` → 같은 호출 차단 → (준비된 `rag_ask("다른 질문")`)
	- 실제 : `answer` unfillable, 다섯 번째 선택은 불리지 않음 (rag_ask 호출 수 1, 상한 3 미만)
	- 계획 Task 5-1 의 "그 tool 의 호출이 차단 · 영구 오류를 받음" 과 같은 동작이다. 설계 1.3 문장과도 어긋나지 않는다. 다만 사용자가 의도한 해석인지는 확인 필요
5. [낮음 · 테스트 공백] `run_tools` 의 "tool 별 상한(3회) 차단 + 더 시도할 수 없음" 꼬리는 이제 직접 단언하는 테스트가 없다
	- `test_tool_limit_marks_slot_unfillable` 이 4회 → 3회로 바뀌어 M1 경로만 본다 (`tests/test_agent_graph.py:258-268`)
	- 이 경로는 한 선택 안에 상한을 넘는 호출이 들어 있을 때만 닿는다. 탐침 M1-same (한 선택에 get_post 4개) 에서 `tool 별 상한(3회) 차단: get_post (이 칸(관련 글 상세 #1)은 더 시도할 수 없음)` 로 정상 동작 확인
6. [낮음] 이전 L2 그대로 : 모델 예외 시 대화가 `HumanMessage(요청)` 다음 `HumanMessage(알림)` 으로 사용자 턴이 연달아 들어간다 (탐침 exc). 실제 Gemini 가 받아 주는지 미확인
7. [낮음] 이전 L4 그대로 : `GraphRecursionError` 경로 (`graph.py:346-350`) 는 "확인하지 못함" 줄 없이 끝난다. 정상 경로 최대 노드 약 27 < 상한 42 라 닿기 어렵다

## 3. 고칠 것 목록

- 높음
	- 없음
- 중간
	- 9절 "최소 1회 호출" 을 LLM 에만 맡길지 사용자 결정. 유지하면 README 한계 절에 "LLM 선택 실패 시 tool 0회일 수 있음" 명시
- 낮음
	- M1 이유 문장에 칸 label 과 막힌 이유(상한 / 차단)를 함께 적기 (`graph.py:263-264`)
	- `run_tools` 상한 차단 꼬리를 직접 단언하는 테스트 하나 (한 선택에 같은 tool 4개)
	- 칸과 무관한 같은 호출 차단 반복을 몇 번 뒤 끝낼지 (선택)
	- 실제 키 스모크로 연속 HumanMessage 확인

## 4. 계획 대비 다른 점

- 계획 Task 5 Files 에 없는 `tests/test_agent_api.py` 도 고쳤다 (`test_agent_run_check_reports_unfillable_detail_after_unrelated_lookups` 를 M1 동작에 맞춤, 세 번째 선택 제거). M1 의 결과로 필요한 수정이라 문제로 보지 않음. 단 Task 3 표의 원래 단언("관련 글 get_post 는 상한 차단, 메시지에 더 시도할 수 없음")은 이 테스트에서 사라졌다.
- 상태에 `blocked_slot_tools` 를 `AgentState` 가 아닌 그래프 전용 `_GraphState` 에 둠 (`graph.py:28-29`). API 응답은 `run.py` 가 키를 골라 돌려주므로 set 이 JSON 으로 새지 않는다 (`app/agent/run.py:16-19`).

## 5. 확인하지 못한 범위

- 실제 Gemini 가 알림 · "채울 수 있음" 꼬리를 읽고 대안 tool 을 고르는지 (설계 1.4). 네트워크 금지로 실행하지 않음.
- `.ai/runs/agent-goal-loop/smoke/` 에 실제 키 스모크로 보이는 기록 (3건 모두 빈 칸 0) 이 있지만, 언제 어느 커밋으로 돌렸는지 확인할 수 없어 근거로 쓰지 않았다.
- CI 가 GitHub 에서 실제로 도는지 (로컬에서 같은 명령만 실행).
- origin/dev 에서 온 기존 테스트의 marker 분류 (`test_mcp_tools.py` 의 표시 없는 `test_draft_tools_report_missing_index` 등) 는 이 브랜치 변경이 아니라 깊게 보지 않았다.
- 브라우저 화면 ("아직 색인 중인 글 N개") 은 node 단위 테스트만.
