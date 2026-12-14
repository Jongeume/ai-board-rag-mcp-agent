# critic-7 — 독립 최종 검증 (db765a6..8640a23, Task 6 중심, 읽기 전용)

## 판정 : PASS

- Task 6 통과 조건 3개를 모두 직접 재현했다 (API 경로, max_steps=6).
- critic-6 M1 반례 3개가 해결됐다. L1 · L2 도 해결됐다.
- Task 1~5 통과 조건은 Task 6 뒤에도 유지된다.
- 무작위 퍼즈 1,200회(시드 40 × max_steps 1~6 × 요청 유형 5)에서 아래 불변식 위반이 0건이었다.
	- step_count <= max_steps
	- len(steps) == step_count
	- 필수 tool 의 규칙 시도는 tool 마다 1회 이하
	- 예산이 충분하면 모든 필수 tool 이 성공했거나 규칙으로 시도됨
	- 필수 tool 이 미성공인 채 상한에 닿으면 최대 반복 문구가 있음
- 높음 · 중간 지적은 없다. 낮음 3건과 정보 2건이 남는다 (4절).
- PASS 는 "가짜 모델 기준"이다. 실제 Gemini 에서의 동작은 입증하지 못했다 (6절).

## 1. 전체 테스트 (직접 실행)

| 명령 | 실제 출력 |
|---|---|
| `.venv/Scripts/python -m pytest -q -p no:cacheprovider --basetemp=<scratchpad>/pt/base` | `364 passed in 57.52s` |
| `node --test tests/test_new_check.js` | `# tests 2 # pass 2 # fail 0` |
| `git status --short` (테스트 뒤, 프로브 뒤, worktree 제거 뒤) | 비어 있음 |

## 2. Task 6 회귀 테스트가 고치기 전 코드(c7e6a83)에서 실패하는가

- 방법 : 스크래치에서 `git worktree add --detach <wt> c7e6a83`, 그 안에서 `git checkout 8640a23 -- tests/`, agent 테스트 4개 파일 실행. 끝난 뒤 `git worktree remove --force`.
- 결과 : `9 failed, 155 passed`
	- M1 : `test_check_draft_reserves_retries_and_details_when_model_fills_budget`, `test_writing_help_reserves_retry_when_model_fills_budget`, `test_thread_summary_reserves_retries_when_model_fills_budget`
	- L1 : `test_step_limit_reports_missing_required_tool_even_without_tool_errors`
	- L2 : `test_failed_required_tool_is_retried_once_even_with_same_args` (skipped_tools 검사 추가분)
	- 기대값을 바꾼 기존 테스트 : `test_per_tool_limit_and_tools_used_order`, `test_check_draft_keeps_both_required_tools_in_overlong_selection[2-rules]` · `[5-llm]`, `test_selection_drops_positional_signatures_when_first_call_is_filtered[step-budget]`
- 옛 코드에서도 통과한 것 : `test_step_limit_does_not_report_failure_when_all_required_tools_succeed`. 부정 사례라 당연하다. 회귀 판별력은 없다.
- 제거 뒤 `git worktree list` 에는 본 저장소와 원래 있던 `orca/.../게시판-디자인-개선` 만 남았다.

## 3. 대조표

프로브는 저장소 밖 스크래치 `test_probe7.py`(85개) · `test_probe8.py`(2개)로 실행했다.
실행 방법 : `-p tests.conftest --rootdir=.` 로 저장소 fixture 를 쓰고, `tests/fakes.py` 의 `FakeToolModel` 하위 클래스로 tool 선택과 구조화 출력(분류 · 답변 작성)을 나눴다.
실제 Gemini · 네트워크는 쓰지 않았다 (conftest 가 실제 호출을 막는다).
결과 : `test_probe7.py` `85 passed`.

### 3-1. Task 6 (계획 `docs/superpowers/plans/2026-12-14-final-fix.md:97-111`)

| 항목 | 판정 | 근거 (실제 출력) |
|---|---|---|
| M1 check : 첫 응답 detect(bad)+suggest(bad)+search 4개 | 됨 | API 200. steps `detect(llm,F) suggest(llm,F) search(llm,T) detect(rules,T) suggest(rules,T) get_post(rules,T)`. duplicate `high`, suggested_tags 5개, related_posts[0].comment_count 1, 6단계 |
| M1 writing_help : suggest(bad)+search 5개 | 됨 | steps `suggest(llm,F) search×4(llm, 4번째 상한 차단) suggest(rules,T)`. tags `['청크','RAG',...]`, 6단계 |
| M1 thread_summary(post_id=1) : get_post(2)+summarize(2)+search 4개 | 됨 | steps `get_post(llm,F) summarize(llm,F) search×2 get_post(rules,T) summarize(rules,T)`. post.id 1, summary `가짜 답변`, 6단계 |
| M1 변형 : 필수 호출을 목록 끝에 둠 / bad detect·suggest 를 2번씩 | 됨 | 두 경우 모두 규칙 재시도로 duplicate · suggested_tags · get_post 가 나옴 |
| 예산 계산과 주석 일치 | 됨 | `app/agent/graph.py:83-84` `limit = max(0, remaining - len(pending) - detail_reserve)` |
| L1 max_steps=1, 필수 tool 미성공 → 최대 반복 문구 | 됨 | thread_summary(post_id=1) `['최대 반복(1회)에 도달해 멈췄습니다']`, check `['최대 반복(1회)...']` |
| L1 max_steps=1, 모든 필수 tool 성공 · 실패 없음 → 문구 없음 | 됨 | writing_help · rag_qa · duplicate_check 모두 `failures == []` |
| L1 조건 코드 | 됨 | `graph.py:389-392` |
| L2 skipped_tools 로그 | 됨 | 규칙 suggest_tags 를 실패시킨 뒤 LLM 이 suggest_tags+search 를 냄 → `agent_runs.jsonl` select_tool 항목 `('llm', ['search_posts'], skipped=['suggest_tags'])`. failures 에는 `suggest_tags: 서버 오류가 발생했습니다` 만 있고 skipped 문구 없음. 코드 `graph.py:272-274,322-323` |

### 3-2. Task 1~5 유지

| 항목 | 판정 | 근거 |
|---|---|---|
| 필수 tool 보장 : search_posts 만 반복 (인자 바꿈), 5개 유형 API | 됨 | 5개 유형 모두 필수 tool 이 tools_used 에 있음. check 는 `search×3 → detect · suggest · get_post(rules)`, failures `[]` |
| 필수 tool 보장 : tool 없이 끝냄, 5개 유형 API | 됨 | 5개 유형 모두 규칙으로 실행, failures `[]` |
| 같은 tool 무한 반복 방지 : 같은 `search_posts({"keyword":"TCP"})` 30번, 5개 유형 | 됨 | 1회 성공 뒤 `같은 호출 반복 차단`, 필수 tool 규칙 실행, 6단계 이하로 끝남. 상한 차단 `tool 별 상한(3회)` 도 search_only 에서 확인. 코드 `graph.py:336-341` |
| max_steps 1~6 경계 step_count <= max_steps | 됨 | 퍼즈 1,200회 위반 0건 |
| 모든 tool 성공 → failures 비어 있음 (LLM 이 다 부름) | 됨 | 5개 유형 모두 `[]`, answer 에 "실패한 단계" 없음 |
| `#0` · `#큰수` 본문 → 200, 큰 수는 post_id 아님 | 됨 | 3개 문장 모두 200. 인자는 `question` 또는 `keyword` 만 |
| extract_post_id 6개 | 됨 | `[12, 12, 3, 5, 7, None]` |
| post_id 필드 범위 밖 → 400 | 됨 | `0, -1, 2**63, 2**64, "3", True, 1.0` 모두 400 |
| 저장 불가 값 → 200 + failures | 됨 | `{2**64:"v"}`, `{"s":{2**64}}`, `{"s":frozenset({2**64})}`, `{"o":object()}`, 순환 dict 모두 200, `버린 필드: additional_kwargs` |
| usage 만 큰 정수일 때 서명 보존 | 됨 | 저장 메시지 `additional_kwargs == {'__gemini_function_call_thought_signatures__': {'a': 'sig'}}`, `usage_metadata None` |
| detect 실패 → recommendation null, JS 문구 | 됨 | `app/agent/compose.py:51-54`, `static/js/new.js:62-63`, JS 테스트 통과 |

### 3-3. 과제 원본 7~10절 (`W16 과제요구사항.md:111-201`)

| 절 · 항목 | 판정 | 근거 |
|---|---|---|
| 7 제목 · 본문 · 태그 · 댓글 → RAG 문서 | 충족 | `app/rag/documents.py:1-22` |
| 7 긴 본문 chunk 분할 | 충족 | `documents.py:25-68` (size 500, overlap 100) |
| 7 chunk embedding | 충족 | `app/rag/store.py:40-91`, `app/rag/embeddings.py:27` |
| 7 질문 embedding 과 top-k 검색 | 충족 | `app/rag/ask.py:20-21`, `store.py:94` |
| 7 검색 글을 context 로 LLM 답변 | 충족 | `ask.py:22-48` |
| 7 참고 게시글 ID · 제목 표시 | 충족 | `ask.py:36` sources, `static/js/assistant.js:24-33` |
| 7 근거 부족 시 "근거가 부족" | 충족 | `ask.py:7-8,38-39,53` |
| 7 `/api/rag/ask` | 충족 | `app/ai_api.py:25` |
| 8 tool 최소 3개 | 충족 (5개) | `app/mcp/tools.py:82,105,113,124,140` (search_posts · get_post · summarize_thread · suggest_tags · detect_duplicate) |
| 8 입력값 검증 | 충족 | `app/mcp/registry.py:91-107` (`invalid_input`). 프로브에서 `body: Field required` 확인 |
| 8 오류 응답 | 충족 | `registry.py:87-88` `{"ok": false, "error": {code, message}}` |
| 8 호출 로그 | 충족 | `registry.py:110-130` (TOOL_LOG_PATH jsonl) |
| 9 요청 유형 분류 | 충족 | `app/agent/intent.py:86-` route (LLM → 규칙 대체) |
| 9 RAG 또는 MCP 최소 1회 | 충족 | 필수 tool 규칙 보충 `graph.py:309-318`, 프로브 toolless 5개 유형 |
| 9 최대 반복 횟수 | 충족 | `app/agent/run.py:7` max_steps=6, `graph.py:438-441` |
| 9 같은 tool 무한 반복 방지 | 충족 | `graph.py:336-341`, 프로브 same_repeat |
| 9 tool 실패 이유를 최종 답변에 | 충족 | `compose.py:80-84` "실패한 단계" 줄 |
| 9 사용한 tool 목록 | 충족 | `compose.py:81` "사용한 tool" 줄, API `tools_used` |
| 9 실행 과정 로그 | 충족 | `graph.py:38-55` (AGENT_LOG_PATH jsonl, 노드별 + final) |
| 9 요청 유형 4가지 이상 | 충족 | rag_qa · duplicate_check · writing_help · thread_summary (+ check_draft) |
| 10 중복 가능성 판단 | 충족 | `compose.py:51-63`, `new.js:44-45` |
| 10 관련 게시글 목록 (상세 조회 포함) | 부분 | 기본 경로 · M1 경로 충족. LLM 이 무관한 글을 get_post 로 먼저 조회하면 관련 글 상세(comment_count)가 빠진다 (N1) |
| 10 새 글 / 댓글 작성 제안 | 충족 | `compose.py:61-63` recommendation, `new.js:62-68` |
| 10 개선된 제목 | 충족 | `compose.py` improved_title, `new.js:69` |
| 10 추천 태그 | 충족 | M1 경로에서도 나옴 |
| 10 사용한 tool 목록 | 충족 | `new.js:73` |

## 4. 새 지적

### N1 (낮음) check_draft 의 관련 글 상세 몫이 "아무 get_post 성공"으로 풀린다 — critic-6 L3 보다 넓다

- `graph.py:298` `detail_reserve = int(intent == "check_draft" and "get_post" not in tools_used)`.
- 후보 글이 아닌 글을 get_post 로 한 번 성공해도 예약이 사라진다.
- 반례 (API, max_steps=6) : 첫 응답 `get_post(2) get_post(3) get_post(4) search×4`, 둘째 응답 같은 내용.
	- 실제 steps : `get_post×3(llm,T) get_post(llm,F 같은 호출 반복 차단) detect(rules,T) suggest_tags(rules,T)`
	- 규칙 `get_post(1)` 은 `rule_calls[:remaining]` 에서 잘림
	- 결과 : related_posts[0] = #1, `comment_count None`. 과제 10절 4단계(관련 글 상세 조회)가 빠진다
- 퍼즈에서 max_steps=6 check 200회 중 5회 같은 현상. 그중 1회(시드 13)는 다른 원인이다 : 규칙 get_post(1) 뒤 LLM 이 다른 본문으로 detect_duplicate 를 다시 불러 후보가 바뀌었다 (`compose._tool_results` 는 마지막 결과를 쓴다).
- 실제 LLM 이 detect 전에 무관한 글을 조회할 일은 드물다. 그래서 낮음.
- 제안 : 예약 조건을 "후보 글(`_related_ids`)의 get_post 가 아직 처리되지 않음"으로 바꾼다. 또는 한계로 기록한다.

### N2 (낮음 · 정보) 두 LLM 응답의 메시지 id 가 같으면 그래프가 예외로 끝난다 (API 500)

- `test_probe8.py` : 두 tool 선택 응답에 `id="same"` → `AttributeError: 'ToolMessage' object has no attribute 'tool_calls'` (`graph.py:434`). id 가 다르면 정상.
- 원인 : `add_messages` 가 같은 id 메시지를 덧붙이지 않고 바꿔 넣어 마지막 메시지가 ToolMessage 가 된다.
- 설치된 `langchain_google_genai/chat_models.py` 의 예시는 호출마다 `run-<uuid>` 형식이라 실제로는 드물 것으로 본다. 실제 Gemini 응답 id 는 확인하지 못했다.
- 가짜 모델이 같은 AIMessage 객체를 재사용해도 생긴다. 앞으로 테스트를 쓸 때 주의할 점이다.

### N3 (낮음 · 정보) 예산 예약으로 작은 max_steps 에서는 LLM 선택이 버려진다 — 행동 변화

- check 에서 `limit = max_steps - 2 - 1` 이므로 max_steps <= 3 이면 LLM 의 올바른 호출도 버리고 규칙으로 간다.
- 기존 테스트 기대값이 이에 맞춰 바뀌었다 : `test_check_draft_keeps_both_required_tools_in_overlong_selection` max_steps=2 의 source 가 `llm` → `rules`, `test_per_tool_limit_and_tools_used_order` step_count 6 → 5, 서명 테스트 max_steps 1 → 2.
- API 는 max_steps=6 고정(`run.py:7`)이라 사용자 영향은 없다. 계획 Task 6-1 정의를 따른 결과다.

### N4 (정보) 필수 tool 이 모두 규칙으로 성공해도 "최대 반복 도달" 문구가 붙는다

- M1 세 반례 모두 결과는 완전하지만 failures 끝에 `최대 반복(6회)에 도달해 멈췄습니다` 가 있다. 앞서 LLM 호출 실패가 있었기 때문이다.
- 계획 Task 6-2 ("실패가 있거나") 그대로다. 결함은 아니다. 다만 화면의 "실패한 단계" 줄이 실제보다 나빠 보일 수 있다.

### 남은 기존 지적

- critic-6 L3 (LLM 이 get_post 를 3번 쓰면 규칙 get_post 가 상한에 막힘) : 손대지 않음. N1 에 포함된다.
- critic-6 L4 (rag_ask 규칙 재시도가 search 대체보다 먼저 단계를 씀) : 손대지 않음. 행동 변화.
- LLM 이 상한(3회)에 막힐 호출에도 단계를 쓴다 (writing_help search_only 에서 2단계 낭비). 필수 tool 은 예약 덕분에 영향받지 않았다.

## 5. 고칠 것 목록

- 높음 : 없음
- 중간 : 없음
- 낮음 : N1 (관련 글 상세 예약 조건), N2 (메시지 id 충돌 방어 — 선택)
- 정보 : N3, N4 (README 한계 또는 보고에 기록 정도)

## 6. 검증하지 못한 범위

- 실제 Gemini 를 부르지 않았다. 병렬 호출 개수, 응답 메시지 id, 위치 기반 서명 블록의 실제 의미는 가짜 모델로만 확인했다.
- 브라우저 화면은 보지 않았다. `new.js` 는 node 테스트 2개로만 확인했다. 템플릿 파일 위치도 확인하지 않았다.
- API 의 max_steps 는 6 고정이라 1~5 경계는 `run_graph` 직접 호출(퍼즈 포함)로만 확인했다.
- 퍼즈는 시드 40개의 무작위 호출 조합이다. 모든 경로를 다 덮었다고 입증하지는 않는다.
- 과제 4 · 5 · 6 · 12절(seed 30개, 화면, README)은 이번 범위가 아니라 보지 않았다.
