# 독립 검증 — 커밋 a5f2623 (선택 실패 시 기본 tool 1회)

- 검증자 : opus-critic (읽기 전용, 원본 코드 수정 없음)
- 대상 : `feat/agent-goal-loop` HEAD = `a5f2623c4fbc28a79e653530fabb73aca47a4134`
- 기준 : `.ai/runs/agent-goal-loop/fallback/decision.md` · 설계 `docs/superpowers/specs/2026-12-14-v2-design.md` 0장 · 1장 · 계획 Task 6 · 과제요구사항 9 · 10절

## 판정 : 조건부 통과

- 결정문의 핵심 조건(모델 없음 · 모델 예외 · 호출 0회 · 1회 · 상한 도달 시 없음)은 코드와 직접 실행으로 확인됐다.
- 회귀 없음 : 전체 336 통과, 빠른 묶음 153 통과, node 5 통과, ruff 통과.
- 조건 : 아래 중간 2건(실제 "키 없음"에서 안내 문구와 tool 목록이 서로 맞지 않음 · "LLM 이 스스로 끝낸 뒤 예외" 반례)을 주인이 받아들이거나 고쳐야 한다.

## 직접 실행한 명령

| 명령 | 기대 | 실제 |
|---|---|---|
| `.venv/Scripts/ruff check .` | 통과 | `All checks passed!`, 종료 0 |
| `.venv/Scripts/python -m pytest -q -p no:cacheprovider` | 전부 통과 | `336 passed in 79.67s`, 종료 0 |
| `.venv/Scripts/python -m pytest -q -p no:cacheprovider -m "not integration"` | 전부 통과 | `153 passed, 183 deselected`, 종료 0 |
| `node --test tests/test_new_check.js` | 전부 통과 | `tests 5 · pass 5 · fail 0`, 종료 0 |
| 반례 스크립트 (저장소 밖 scratchpad `edge/test_edge_fallback.py`, FakeToolModel · model=None, 네트워크 없음) | 아래 반례 표 | `11 passed` (단언 없이 출력만 확인, 결과는 아래 표) |

- 실행 뒤 `git status` : `.ai/project.json` 만 수정 (검증 전부터 있던 상태). 저장소 파일 변경 없음.

## 1. 요구사항 대조표

| 항목 | 판정 | 근거 |
|---|---|---|
| 모델 없음 · 모델 예외일 때만 보충 | 됨 | `app/agent/graph.py:153` 에서 참으로 두고, 모델 응답이 오면 `:166` 에서 거짓. 예외는 `:185` 에서 잡힘 |
| 키 없음 | 됨 | `app/agent/run.py:10-14` 키 없으면 model=None → 위와 같은 경로 |
| 이 실행에서 tool 호출 0회일 때만 (성공 · 실패 · 차단 포함) | 됨 | `graph.py:338` `not state["steps"]`. 차단 호출도 steps 에 들어감 (`:262`) |
| 1회만 | 됨 | `graph.py:367` fallback → compose 고정 간선. 다시 select_tool 로 가지 않음 |
| 반복 상한 도달 시 보충 없음 | 됨 (구조로 보장) | 상한 도달은 `check_result → compose` (`:342-345`) 로만 가서 `after_selection` 를 거치지 않음. `max_steps=0` 반례도 보충 없음 |
| LLM 이 스스로 끝내면 보충 없음 | 애매함 | 마지막 선택만 본다. "끝" → 다시 알림 → 예외 순서면 보충함 (반례 B) |
| 이미 tool 호출이 있으면 보충 없음 | 됨 | `:338`, 테스트 `test_no_fallback_after_any_tool_call` |
| 기본 tool 매핑 | 됨 | `graph.py:98-113` 이 결정문 매핑과 같음 |
| 매핑이 설계 1.2 출력 칸과 맞는지 | 됨 (부분 채움 2건) | thread_summary(번호 있음)는 칸 둘 중 "글"만, check_draft 는 칸 셋 중 "중복 판단"만 채움. 결정문이 정한 그대로라 어긋남은 아님 |
| 같은 호출 차단 · tool 별 상한 · MCP 입력 검증을 그대로 거침 | 됨 (차단 · 상한은 실제로는 걸릴 수 없음) | `graph.py:289` 가 `run_tools` 와 같은 `execute_calls` 를 씀. 보충은 steps 가 빌 때만 돌아서 seen · counts 가 항상 비어 있으므로 차단 · 상한은 이론상으로만 적용됨. 입력 검증은 반례 K (title 201자 → invalid_input) 로 확인 |
| steps 에 출처 fallback | 됨 | `graph.py:264` |
| 사용 tool 목록에 드러남 | 애매함 | 성공할 때만 이름이 들어가고 출처 표시는 없음. 실패하면 목록이 "없음"이 됨 (반례 D) |
| 실행 로그(JSONL)에 드러남 | 됨 | `graph.py:284`, `:291` 에서 `node=fallback, tool, ok`. 반례 D 의 로그 줄로 확인. args 는 기록하지 않음 |
| 답변 안내 문구 | 됨 (문구가 사실과 어긋날 수 있음) | `graph.py:327-329`. tool 이 실패해도 "대신했습니다" (반례 D) |
| 결정문이 요구한 테스트 3종 | 됨 | 모델 없음 `tests/test_agent_graph.py` `test_fallback_runs_default_tool_when_model_is_missing` (6개 parametrize). 예외 2회 `test_fallback_runs_once_after_two_model_errors`. 상한 `test_no_fallback_at_iteration_limit` (단언이 약함, 아래 참고) |
| 다시 알림 1회 | 회귀 없음 | 반례 A · B · C 에서 다시 알림 뒤 추가 알림 없음. 기존 테스트 통과 |
| 반복 8회 · 다시 알림은 반복으로 세지 않음 | 회귀 없음 | fallback 은 `iterations` 를 늘리지 않음 (`graph.py:281-292`) |
| 확인하지 못함 보고 | 회귀 없음 | 반례 D · F 에서 빈 칸이 `확인하지 못함` 으로 남음 |
| 9절 가드레일 (최소 1회 호출 · 상한 · 반복 방지 · 실패 이유 · tool 목록 · 로그) | 됨 (최소 1회는 실패한 호출 포함) | 키 없음이면 rag_qa · check_draft · writing_help 의 기본 tool 이 실패하지만 호출은 일어남 |
| 10절 출력 칸 | 회귀 없음 | `tests/test_agent_compose.py` 기존 결과 칸 단언 통과. 보충 뒤에도 남은 칸은 확인하지 못함으로 보고 |

## 2. 위험 · 반례 (직접 실행)

| # | 입력 | 실제 결과 | 판단 |
|---|---|---|---|
| A | thread_summary post_id=1, 모델이 인자 오류만 → 예외 → 예외 | `get_post` 를 fallback 으로 1회, iterations 1 | 계획 규칙 1 "인자 오류만 낸 경우 보충 안 함"과 긴장 관계. 마지막 선택이 예외였으므로 결정문 문구로는 허용됨. 애매함 |
| B | thread_summary post_id=1, 모델이 "끝"(스스로 끝냄) → 다시 알림 → 예외 | `get_post` 를 fallback 으로 1회 | 결정문 "LLM 이 스스로 끝낸 경우 보충하지 않는다"와 어긋날 수 있음. 마지막 선택만 보기 때문 (`graph.py:166`, `:338`) |
| C | 예외 → 다시 알림 → "끝" | 보충 없음, steps [] | 결정문과 일치 |
| D | 실제 키 없음 재현 (model=None, ctx.embed · generate 가 LLMError) | rag_qa→rag_ask, check_draft→detect_duplicate, writing_help→suggest_tags 모두 `ok=False`. 답변 첫 줄 "모델을 쓸 수 없어 기본 tool(rag_ask)로 대신했습니다.", 마지막 줄 "사용한 tool: 없음". thread_summary→get_post 만 성공 | 같은 답변 안에서 "대신했다"와 "사용한 tool 없음"이 충돌함. 임베딩이 같은 키를 쓰므로 "키 없음"(결정문이 든 대표 사례)에서는 5유형 중 3유형의 보충이 늘 실패함. rag_qa 는 출력 칸상 `search_posts` 로도 채울 수 있고 search_posts 는 키 없이도 성공하지만, 결정문이 rag_ask 를 지정함 |
| F | thread_summary post_id=999, model=None | get_post not_found, "이 칸(글 · 요약 (글))은 더 시도할 수 없음", 두 칸 모두 확인하지 못함 | 정상. 대상 검사 · 꼬리가 같은 경로로 적용됨 |
| J | 요청 "#12" (thread_summary, 번호 없음), 예외 2회 | `search_posts {"keyword": "#12"}` | extract_keyword 가 `#\d+` 를 버린 뒤 요청 원문으로 되돌아감. 무의미한 검색이지만 해는 없음 |
| K | check_draft, title 201자, model=None | detect_duplicate invalid_input, failures 에 `invalid_input: title: ...` | MCP 입력 검증을 거침. API 는 title 200자를 넘으면 미리 막으므로(`app/ai_api.py:60-66`) API 로는 도달할 수 없음 |
| L | rag_qa, model=None, max_steps=0 | 보충 없음, "최대 반복(0회)에 도달해 멈췄습니다" | D4 와 일치 (API 는 max_steps 8 고정, `app/ai_api.py:112`) |

## 3. 고칠 것 목록

### 중간

1. 기본 tool 이 실패해도 안내가 "대신했습니다"이고, 꼬리말은 "사용한 tool: 없음"이라 서로 맞지 않는다 (`app/agent/graph.py:327-329`, 반례 D).
   - 예 : 실패하면 "…기본 tool(rag_ask)을 시도했지만 실패했습니다" 처럼 `ok` 에 따라 문구를 나눈다.
2. 실제 "키 없음"에서는 rag_ask · detect_duplicate · suggest_tags 가 같은 키로 임베딩하므로 보충이 늘 실패한다 (반례 D). 9절 "최소 1회 호출"을 문자 그대로는 지키지만 효과는 thread_summary 만 남는다.
   - 결정문이 매핑을 정했으므로 코드 결함이 아니라 주인에게 알릴 사항이다. rag_qa 는 설계 1.2 칸상 `search_posts` 도 허용된다.
3. "LLM 이 스스로 끝낸 뒤, 다시 알림에서 예외"면 보충한다 (반례 B). 결정문 문구와 어긋날 수 있다. 이 실행에서 모델이 한 번이라도 정상 응답했으면 보충하지 않을지 주인이 정해야 한다. 반례 A(인자 오류 → 예외)도 같은 질문이다.

### 낮음

4. `test_no_fallback_at_iteration_limit` 는 steps 가 이미 있는 상태에서 상한에 닿으므로, 상한 규칙이 없어도 "호출 있음" 조건만으로 통과한다. 상한 자체를 따로 떼어 보여 주지 못한다. (`test_no_fallback_when_model_only_returns_invalid_arguments` 가 호출 0회 상한 경로를 일부 덮는다)
5. 같은 호출 차단 · tool 별 상한은 보충 호출에 구조적으로 걸릴 수 없다 (steps 가 비었을 때만 실행되므로). "그대로 거친다"는 코드 경로 공유로만 참이다. 테스트로 입증된 것은 입력 검증뿐이다.
6. `invalid_input` 코드를 실패 이유에 붙이는 것은 fallback 출처일 때만이다 (`graph.py:256`). 같은 오류가 llm 출처면 문장 형식이 달라진다. 테스트 단언(`"invalid_input" in reason`)에 맞춘 특수 처리로 보인다.
7. JSONL 의 fallback 줄에 args 가 없다 (`run_tools` 줄은 args 를 기록, `graph.py:278` vs `:291`). final 줄에도 출처가 없다.
8. 문서가 맞지 않는다 : 설계 1.3 "호출 출처 … 사실상 모두 llm", D5 "규칙 보충 제거", README 57줄 Agent 설명에 보충 경로가 없다.
9. 사용 tool 목록(꼬리말)에 출처 표시가 없다. 출처는 답변 첫 줄 안내와 steps 에서만 보인다.

## 4. 확인하지 못한 범위

- 실제 Gemini (모델 예외 종류 · 429 뒤 compose 동작). 네트워크 금지라 가짜 모델로만 확인함.
- 실제 키 없음 환경 전체 (embeddings 모듈이 정말 같은 키로 실패하는지는 ctx.embed 를 LLMError 로 바꿔 흉내 냄. `app/rag/embeddings.py` 자체는 읽지 않음).
- 웹 UI(`tests/test_new_check.js` 외) 에서 안내 문구 · steps.source 표시.
- PostgreSQL 쪽 (이 브랜치 범위 밖).
- 반례 스크립트는 단언 없이 출력만 확인했으며 저장소에 넣지 않았다.
