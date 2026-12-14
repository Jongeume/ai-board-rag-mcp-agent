# 독립 검증 — fix/agent-fallback HEAD 3689434 (대체 경로 검증 지적 처리)

- 검증자 : opus-critic (읽기 전용, 원본 코드 수정 없음. 이 파일만 씀)
- 범위 : origin/dev(7dd9a5c)..HEAD = 0c81a89 (설계 · 계획 문서), 3689434 (graph.py · state.py · README · 테스트)
- 기준 : `.ai/runs/agent-goal-loop/fallback-2/decision.md`, `.ai/runs/agent-goal-loop/fallback/decision.md`, 설계 `docs/superpowers/specs/2026-12-14-v2-design.md` 0장 · 1.2 · 1.3, 계획 Task 6 · 7, 과제요구사항 9 · 10절

## 판정 : 통과

- 결정 (1) (2) (3) 은 코드와 직접 실행으로 모두 확인됐다.
- 회귀 없음 : 전체 344 통과, 빠른 묶음 153 통과, node 5 통과, ruff 통과.
- 결정 위반은 찾지 못했다. 아래 중간 1건은 코드 결함이 아니라 CI 관문 문제다. 낮음 5건은 문서 · 관찰성 문제다.

## 직접 실행한 명령

| 명령 | 기대 | 실제 |
|---|---|---|
| `.venv/Scripts/ruff check .` | 통과 | `All checks passed!`, 종료 0 |
| `.venv/Scripts/python -m pytest -q -p no:cacheprovider` | 전부 통과 | `344 passed in 88.46s`, 종료 0 |
| `.venv/Scripts/python -m pytest -q -p no:cacheprovider -m "not integration"` | 전부 통과 | `153 passed, 191 deselected in 12.96s`, 종료 0 |
| `node --test tests/test_new_check.js` | 전부 통과 | `tests 5 · pass 5 · fail 0`, 종료 0 |
| 반례 스크립트 (저장소 밖 scratchpad `edge2/test_edge2.py`, FakeToolModel · model=None · 가짜 tool, 네트워크 없음) | 아래 반례 표 | `12 passed` (단언 없이 출력만 보고 판단함) |

- 실행 뒤 `git status` : `.ai/project.json` 만 수정됨 (검증 전부터 그 상태). 저장소 파일 변경 없음.

## 1. 요구사항 대조표

| 항목 | 판정 | 근거 |
|---|---|---|
| (1) rag_qa : rag_ask 먼저 | 됨 | `app/agent/graph.py:104-105`, `:302` |
| (1) rag_ask 실패 시 search_posts 1회 더 | 됨 | `graph.py:303-316`. 반례 A (키 없음) : rag_ask 실패 → search_posts 성공 |
| (1) "답변 또는 후보" 칸이 채워짐 | 됨 | 칸 정의 `app/agent/slots.py:53-54`. 반례 A 의 final 로그 `empty_slots: []`, 답변에 후보 `#3` 표시 (`compose.py` 의 rag_qa 후보 분기) |
| (1) 다른 유형 매핑 그대로 | 됨 | `graph.py:106-117` 이 이전 결정문 매핑과 같음. `_fallback_search_keyword` 로 함수만 뽑아냄 (`:98-99`) |
| (1) 실패 이유를 정직하게 보고 | 됨 | 반례 B : check_draft 키 없음 → 첫 줄 "…기본 tool(detect_duplicate)을 시도했지만 실패했습니다.", 꼬리말에 `detect_duplicate: GEMINI_API_KEY 가 없습니다` · 칸 3개 확인하지 못함. 반례 D : 둘 다 실패 → "기본 tool(rag_ask, search_posts)을 시도했지만 실패했습니다" + 두 이유 |
| (2) 시도 수 상태 `attempts` | 됨 | `app/agent/state.py:36`, 초기값 `graph.py:414` |
| (2) 인자 검증 실패 · 같은 호출 차단 · 상한 차단을 시도로 셈 | 됨 | `execute_calls` 가 처리한 호출 수 전부를 더함 `graph.py:277` (차단 · 실패 포함). 테스트 `test_repeat_calls_are_blocked…` attempts 8, `test_per_tool_limit…` attempts 7 |
| (2) invalid_tool_calls · JSON 불가 인자도 시도로 셈 | 됨 | `graph.py:173`. 테스트 `test_no_fallback_after_invalid_only_selection` 2종. 반례 E (예외 → 인자 오류 → 예외) : 보충 없음, attempts 1 |
| (2) 시도가 하나라도 있으면 보충 안 함 | 됨 | `graph.py:367`. 반례 L (예외 → 잘못된 대상 호출 → 예외) : 보충 없음 |
| (2) "끝" 뒤 다시 알림에서 예외 → 시도 0회면 보충 | 됨 | 같은 조건이 마지막 `selection_failed` 만 보므로 성립. 테스트 `test_fallback_after_self_end_then_reminder_error` |
| D4 : LLM 이 스스로 끝냄 → 보충 없음 | 됨 | 반례 F ("끝" → 다시 알림 → "끝") : steps [], attempts 0, 보충 없음 |
| D4 : 반복 상한 도달 → 보충 없음 | 됨 | 상한은 `check_result → compose` (`:371-374`) 로만 가거나, `remaining <= 0` 이면 `selection_failed=False` (`:155-157`). iterations 가 늘려면 호출 또는 인자 오류가 있어야 하므로 attempts ≥ 1 도 함께 성립. 테스트 `test_no_fallback_when_iteration_limit_is_zero` |
| (3) 상한 테스트 단언 강화 | 됨 | `tests/test_agent_graph.py` `test_no_fallback_at_iteration_limit` 에 fallback 로그 없음 단언 추가, 시도 0회 상한 경로를 따로 떼는 `test_no_fallback_when_iteration_limit_is_zero` 추가 |
| (3) JSONL fallback 줄에 인자 기록 | 됨 | `graph.py:293-294`, `run_tools` 줄과 같은 `json.dumps([...])[:200]`. 반례 A · D 로그 확인, 테스트 `test_fallback_log_records_args` |
| (3) spec 1.3 줄 추가와 이유 | 됨 | 설계 문서 1.3 "호출 출처" 아래 예외 줄 (주인 결정 12-14, 9절 근거, D4 유지 명시) |
| (3) README Agent 설명 | 됨 | `README.md:57` |
| 대체 호출이 같은 호출 차단 · tool 별 상한 · 입력 검증을 거침 | 됨 (차단 · 상한은 코드 경로 공유로만) | 두 호출 모두 `execute_calls` 를 씀 (`:291`). 반례 D 에서 `call_counts {'rag_ask': 1, 'search_posts': 1}` · `seen_calls` 2개로 누적 확인. 입력 검증은 `test_fallback_goes_through_input_validation` |
| 출처 fallback 이 steps 에 | 됨 | `graph.py:268-271`, 반례 A · D |
| 사용 tool 목록에 | 됨 (성공한 것만, 출처 표시 없음) | 반례 A : `사용한 tool: search_posts`, 실패한 rag_ask 는 실패한 단계에 있음 |
| 로그에 | 됨 | 호출마다 `node=fallback` 줄 (반례 A 2줄) |
| 답변 안내 | 됨 | `graph.py:351-358`. 성공 하나라도 있으면 그 이름, 모두 실패면 이름들 |
| 다시 알림 1회 | 회귀 없음 | 반례 E · F · L, 기존 테스트 통과 |
| 반복 8회 · fallback 은 반복으로 세지 않음 | 회귀 없음 | 반례 A · D iterations 0, `test_repeat_calls_are_blocked…` iterations 8 |
| 확인하지 못함 | 회귀 없음 | 반례 B · D · E 에서 빈 칸마다 보고 |
| 9절 가드레일 (최소 1회 · 상한 · 반복 방지 · 실패 이유 · tool 목록 · 로그) | 됨 | 위 항목들. 키 없음 rag_qa 에서 이제 실제로 성공한 호출(search_posts)이 생김 |
| 10절 출력 칸 | 회귀 없음 | `tests/test_agent_compose.py` · node 테스트 통과. 이번 변경은 check_draft 결과 칸을 건드리지 않음 |

## 2. 위험 · 반례 (직접 실행)

| # | 입력 | 실제 결과 | 판단 |
|---|---|---|---|
| A | rag_qa "TCP 재전송 알려줘", model=None, embed · generate 가 LLMError (키 없음 흉내) | rag_ask 실패 → search_posts `{"keyword": "TCP"}` 성공, 후보 #3, 첫 줄 "기본 tool(search_posts)로 대신했습니다.", 꼬리말에 rag_ask 실패 이유 | 결정 (1) 대로 |
| B | check_draft, 키 없음 | detect_duplicate 실패, "시도했지만 실패", 칸 3개 확인하지 못함 | 정직 보고. 효과는 없음 (설계상 받아들인 한계) |
| C | rag_qa "오늘 점심 메뉴 질문", 색인 있음, model=None | rag_ask 성공(근거 부족) → search_posts 안 부름, 답 "근거가 부족합니다" | 설계 1.2 상 rag_ask 성공이면 칸이 채워지므로 맞음. 후보 글도 없이 끝난다는 점만 알아 둘 것 |
| D | rag_qa, 가짜 tool 로 rag_ask · search_posts 둘 다 실패 (build_graph 직접) | 두 step 모두 fallback, "기본 tool(rag_ask, search_posts)을 시도했지만 실패했습니다", 두 이유 + "답변 또는 후보: 확인하지 못함", failures 중복 없음 | 맞음 |
| E | thread_summary #1, 예외 → 인자 오류만 → 예외 | 보충 없음, attempts 1 | 결정 (2) 대로 |
| F | "끝" → 다시 알림 → "끝" | 보충 없음 | D4 대로 |
| G | 한 응답에 올바른 호출 1 + invalid 1 | attempts 2 | 맞음 |
| H | rag_qa, 모델 있음, 선택 예외 2회 | rag_ask 성공 1회, iterations 0 | 맞음 |
| I | thread_summary 번호 없음, 요청 "   ", 예외 2회 | 호출 없음, "기본 tool 을 부를 인자가 없습니다", **JSONL 에 fallback 줄 없음** | 이전 코드는 이 경우에도 `node=fallback, ok=False` 를 남겼다. 이번에 그 줄이 사라짐 (낮음 2) |
| J | rag_qa, 요청 "   " (run_graph 직접) | rag_ask `{"question": "   "}` 성공(근거 부족) | API 가 빈 요청을 막으므로(`app/posts.py:19-22` `require_text`) 실제로는 닿지 않음. rag_ask 가 실패했다면 search_posts `{"keyword": ""}` 를 그대로 보냈을 것 (빈 키워드 확인이 rag_qa 경로에는 없음, `graph.py:311`) |
| K | "TCP 글 댓글 요약" 키 없음 (번호 없음) | search_posts 성공 | 맞음 |
| L | 예외 → get_post #999 (대상 불일치) → 예외 | 보충 없음 | 맞음 |

## 3. 고칠 것 목록

### 높음

- 없음.

### 중간

1. 이번 변경을 검증하는 테스트가 `feat → dev` PR 의 CI 빠른 묶음에서 하나도 돌지 않는다.
   - `tests/test_agent_graph.py:19` `pytestmark = pytest.mark.integration` 이라 새 테스트 7개와 강화된 단언 전부가 `-m "not integration"` 에서 빠진다. 빠른 묶음 수는 변경 전과 같은 153 이다.
   - 설계 3장의 CI 구분대로라 코드 결함은 아니다. 하지만 dev 로 합칠 때 이 동작을 막는 자동 관문은 없고, main PR 의 전체 실행에서야 잡힌다. 주인이 받아들일지 정할 일이다.

### 낮음

2. 기본 tool 인자가 없을 때(반례 I) JSONL 에 `node=fallback` 줄이 사라졌다. 이전 코드는 `tool=…, ok=False` 를 남겼다. 계획 Task 7 규칙 3 이 "부른 호출마다 한 줄" 이라 계획과는 맞지만, 대체 경로에 들어갔다는 흔적이 로그에서 final 줄의 실패 문구 하나만 남는다.
3. rag_qa 의 두 번째 호출은 빈 키워드를 확인하지 않는다 (`graph.py:311-312`). 다른 유형은 `None` 이면 부르지 않는다 (`:117`). API 로는 닿지 않는다 (반례 J).
4. 같은 호출 차단 · tool 별 상한은 대체 호출에 여전히 구조적으로 걸릴 수 없다. 시도 0회일 때만 돌고, 두 호출의 이름이 다르기 때문이다. "거친다"는 코드 경로를 공유한다는 뜻으로만 참이다. 테스트로 입증된 것은 입력 검증뿐이다.
5. 설계 0장 D5 줄 "규칙 보충 … 제거" 에는 예외 표시가 없다. 1.3 에만 예외가 있다. 결정 (3) 이 1.3 만 요구했으므로 결정 위반은 아니다.
6. 사용 tool 목록(꼬리말)과 final 로그 줄에는 출처(fallback) 표시가 없다. 출처는 첫 줄 안내 · steps · fallback 로그 줄에서만 보인다. 결정문이 요구한 범위는 충족한다.

## 4. 검증하지 못한 것

- 실제 Gemini (429 · 예외 종류, compose 가 모델을 쓸 때 fallback AIMessage 가 섞인 대화의 처리). 네트워크 금지라 가짜 모델로만 봤다.
- 실제 키 없음 환경 전체. ctx.embed · generate 를 LLMError 로 바꿔 흉내 냈다. `app/rag/embeddings.py` 는 읽지 않았다.
- 웹 UI 에서 안내 문구 · steps.source 표시. `tests/test_new_check.js` 5개만 돌렸다.
- PostgreSQL 쪽 (이 브랜치 범위 밖, Docker 금지).
- 반례 스크립트는 단언 없이 출력만 확인했고 저장소에 넣지 않았다. 하네스 기록(`harness-agl-4*`)은 판정 근거로 쓰지 않았다.
