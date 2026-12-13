# critic-6 — 독립 재검증 (db765a6..0a36c6c, Task 5 중심, 읽기 전용)

## 판정 : PASS-조건부

- 계획 Task 5 의 통과 조건 6개는 모두 직접 재현으로 확인했다.
- Task 1~4 통과 조건도 Task 5 뒤에 그대로 유지된다.
- 무한 루프는 찾지 못했다. max_steps 1~6, 7개 시나리오(총 42회)에서 step_count <= max_steps 이고, 필수 tool 의 규칙 시도는 tool 마다 1회 이하였다.
- 조건 : 아래 M1(중간)을 고치거나, 사용자가 한계로 받아들인다.
	- Task 5-1 은 "실패한 필수 tool 도 규칙으로 한 번 다시 부른다"고 정했다.
	- 그런데 LLM 이 한 응답에 호출을 많이 몰아 넣으면 재시도 몫이 남지 않는다.
	- 계획의 반례 3개는 "LLM 이 부르고 끝내는" 경우라 이 경로를 잡지 못한다.

## 1. 전체 테스트 (직접 실행)

| 명령 | 결과 |
|---|---|
| `.venv/Scripts/python -m pytest -q -p no:cacheprovider --basetemp=<scratchpad>/pt/base` | `358 passed in 60.26s` |
| `node --test tests/test_new_check.js` | `# tests 2 # pass 2 # fail 0` |
| `git status --short` (실행 뒤, 프로브 뒤, worktree 제거 뒤) | 비어 있음 |

## 2. Task 5 회귀 테스트가 고치기 전 코드(0ca1b36)에서 실패하는가

- 방법 : 스크래치에 `git worktree add --detach <wt> 0ca1b36`, `git checkout 0a36c6c -- tests/`, agent 테스트 4개 파일 실행. 끝난 뒤 `git worktree remove --force`. `git worktree list` 에 남지 않았다. 목록에 남은 `orca/.../게시판-디자인-개선` 은 원래 있던 것이다.
- 결과 : `23 failed, 135 passed`.
	- N1 : `test_check_draft_retries_invalid_duplicate_check_with_rules`, `test_writing_help_retries_invalid_tags_with_rules`, `test_thread_summary_rejects_wrong_args_and_recovers_with_rules`, `test_failed_required_tool_is_retried_once_even_with_same_args`, `test_failed_required_tool_keeps_retry_budget_when_model_keeps_calling_it`
	- N2 : `test_agent_run_reserves_steps_for_required_tools[check_draft]`
	- N3·N4 : `test_check_draft_supplements_related_posts_and_tags[0.0/0.55]`, `test_check_draft_prioritizes_tags_when_one_step_remains`, `test_rules_supplement_writing_help[*]`
	- N5 : `test_extract_keyword[#0 #18446744073709551616 ...]`, `[(#１２３) #０]`
	- N6 : `test_agent_run_keeps_other_calls_after_checkpoint_value_error`
- 한 건은 옛 코드에서도 통과했다 : `test_extract_keyword[#３번 #TCP]`. 회귀 판별력은 없지만 해롭지는 않다.

## 3. 요구사항 · 계획 대조표

프로브는 저장소 밖 스크래치 파일(`test_probe6.py`, `test_probe7.py`)로 실행했다.
`-p tests.conftest` 로 저장소 fixture 를 썼고, tool 선택과 구조화 출력을 나눈 `FakeToolModel` 하위 클래스를 썼다. 실제 Gemini · 네트워크는 쓰지 않았다.

| 항목 | 판정 | 근거 |
|---|---|---|
| T5 N1 반례 ① check : LLM `detect_duplicate({"title":"x"})` 뒤 끝 | 됨 | API 200. steps `detect(llm,F) → detect(rules,T) → suggest_tags(rules,T) → get_post(rules,T)`. `duplicate high`, `related_posts [#1 comment_count 1]`, `recommendation comment` |
| T5 N1 반례 ② writing_help : `suggest_tags({"title":"x"})` 뒤 끝 | 됨 | steps `suggest_tags(llm,F) → suggest_tags(rules,T)`. tags `['청크','RAG',...]` |
| T5 N1 반례 ③ thread_summary(post_id=1) : LLM `get_post(2)` 뒤 끝 | 됨 | steps `get_post(llm,F) → get_post(rules,T) → summarize_thread(rules,T)`. `post.id == 1`, summary `가짜 답변` |
| T5 search_posts 만 반복 → check 결과에 get_post · comment_count | 됨 | API : steps `search×3(llm) → detect · suggest_tags · get_post (rules)`. `tools_used` 에 get_post 있음. `related_posts[0].comment_count 1`. `failures []`. steps 6 |
| T5 모든 tool 성공 → failures 비어 있음 | 됨 | check(규칙만 / LLM 이 전부 호출), rag_qa, thread_summary, duplicate_check, writing_help 6가지 모두 `failures == []`, answer 에 "실패한 단계" 없음 |
| T5 규칙 재시도도 실패 → 더 부르지 않고 종료 | 됨 | detect · suggest_tags · get_post · summarize_thread 를 강제로 실패시킨 4개 시나리오 × max_steps 1~6 : 같은 필수 tool 의 rules 단계는 1회 이하, `step_count <= max_steps`, `len(steps) == step_count` (assert 통과) |
| T5 step_count <= max_steps (max_steps 1~6) | 됨 | 7개 시나리오 × 6개 값, 42개 모두 통과 (`52 passed`) |
| T5 `extract_keyword("#0 #18446744073709551616 댓글 요약해줘")` | 됨 | `댓글`. API 에서 규칙 search 인자 `{'keyword': '댓글'}` |
| T5 `_can_checkpoint` 에서 ValueError → 500 없음 | 됨 | `graph.py:153-158` `except Exception`. 저장소 테스트 `test_agent_run_keeps_other_calls_after_checkpoint_value_error` 통과, 옛 코드에서는 실패 |
| T5 보충 사실은 failures 가 아니라 `_log` 의 `supplemented_tools` | 됨 | `graph.py:315,322-323`. 위 "모든 tool 성공" 프로브에서 failures 비어 있음 |
| T5-1 실패한 필수 tool 을 규칙으로 "한 번 다시 부른다"(일반 경우) | 애매함 | 예산이 모자라면 재시도하지 않는다 (M1) |
| T5-2 check_draft get_post 몫 | 됨 (조건부) | `graph.py:298`. LLM 이 get_post 를 3번 써 버리면 규칙 get_post 가 상한에 막힌다 (L3) |
| T1 같은 tool 무한 반복 방지 | 됨 | rag_qa 에서 같은 `search_posts({"keyword":"TCP"})` 20번 : 1회 성공, `같은 호출 반복 차단` 4회, 6단계째 규칙 rag_ask, 종료. 상한 차단 `tool 별 상한(3회)` 도 프로브에서 확인 |
| T1 필수 tool 보장(search_posts 반복 · tool 없이 끝냄) | 됨 | 위 search-only, check_end, 5개 유형 프로브 |
| T1 detect 실패 → recommendation null, JS 문구 | 됨 | `compose.py:52-54`, `static/js/new.js:62-63`, JS 테스트 통과 |
| T2 `#0` · `#큰수` 본문 → 200, 큰 수는 post_id 아님 | 됨 | 세 문장 모두 200. steps 인자에 post_id 없음 (`question` 또는 `keyword` 만) |
| T2 extract_post_id 6개 | 됨 | `[12, 12, 3, 5, 7, None]` |
| T2 post_id 필드 범위 밖 400 | 됨 | `0, -1, 2**63, 2**64, "3", True, 1.0` 7개 모두 400 |
| T3 저장 불가 값 → 200 + failures | 됨 | `{2**64:"v"}`, `{"s":{2**64}}`, `{"s":frozenset({2**64})}`, `{"o":object()}` 모두 200, `저장할 수 없는 값` 기록 |
| T3 usage 만 큰 정수일 때 서명 보존 | 됨 | 저장 메시지 `additional_kwargs == {'__gemini_function_call_thought_signatures__': {'a': 'sig'}}`, `usage_metadata None`, failures `버린 필드: usage_metadata` |
| T4 JS 실패 단계 표시 | 됨 | JS 테스트 2개 통과 |
| 과제 10절 출력 6가지 | 됨 (기본 경로) | check 기본 경로에서 duplicate · related_posts · recommendation · improved_title · suggested_tags · tools_used 모두 채워짐. M1 경로에서는 suggested_tags · comment_count 가 빠진다 |
| 과제 9절 tool 실패 이유 반영 | 됨 (예외 있음) | 실패는 failures/answer 에 남는다. 다만 max_steps 도달 문구가 조건부가 되어, 작은 max_steps 에서는 잘린 사실이 안 보인다 (L1) |

## 4. 새 지적

### M1 (중간) 한 응답에 호출이 많으면 실패한 필수 tool 의 규칙 재시도 몫이 없다

- 원인 : `_budget_calls` (`graph.py:78-89`).
	- `budget = remaining - (len(pending) - len(first_attempts))` 는 LLM 이 아직 시도하지 않은 필수 tool 몫만 남긴다.
	- 이번 응답에서 처음 시도한 필수 tool 이 실패할 때 쓸 재시도 몫은 남기지 않는다.
	- 83행 주석 "it must leave room for a rule retry" 와 실제 계산이 다르다.
- 반례 (max_steps=6, 가짜 모델의 첫 응답 하나에 모두 넣음) :
	- check : `detect_duplicate({"title":"x"})`, `suggest_tags({"title":"x"})`, `search_posts` 4개
		- 실제 steps : `detect(llm,F), suggest(llm,F), search×3(llm), detect(rules,T)` 에서 6단계가 끝난다
		- 결과 : `suggested_tags []`, `related_posts[0].comment_count None`, get_post 실행 없음
	- writing_help : `suggest_tags({"title":"x"})` + `search_posts` 5개
		- 6개가 모두 실행된다. 그중 search 2개는 상한(3회)에 막혀 단계만 쓴다
		- 결과 : `suggested_tags []`, 규칙 재시도 0회
	- thread_summary(post_id=1) : `get_post(2)`, `summarize_thread(2)`, `search_posts` 4개
		- 결과 : `post None`, `summary None`, 규칙 재시도 0회
- 영향 : 과제 10절 "추천 태그" · "관련 게시글 상세"가 빠진다. 실패 이유는 failures 에 남아 숨지는 않는다.
- 고칠 방향 (제안) : 몫을 `len(pending)`(이번 처음 시도 포함)만큼 남긴다. 또는 실행 단계에서 `TOOL_LIMIT` 에 막힐 호출을 예산 계산 전에 걸러 단계 낭비를 막는다.

### L1 (낮음) "최대 반복 도달" 문구가 실패가 있을 때만 붙는다 — 계획에 없는 변경

- `graph.py:389` `if step_count >= max_steps and (state["failures"] or failures)`. Task 5 계획에는 보충 문구를 빼라는 말만 있고, 이 조건은 없다.
- 반례 (run_graph 직접 호출) :
	- thread_summary(post_id=1), max_steps=1 : get_post 만 실행되고 summarize_thread 는 시도하지 않음. `failures == []`
	- check, max_steps=1 : detect_duplicate 만 실행. suggest_tags 를 시도하지 않았는데 `failures == []`
	- 결과가 비어 있는데 사용자에게 이유가 보이지 않는다.
- API 는 `max_steps=6` 고정(`app/agent/run.py:7`, `ai_api.py:112`)이다. 6에서는 이 경우를 재현하지 못했다. 그래서 낮음으로 둔다.
- 제안 : 필수 tool 중 성공하지 못한 것이 남아 있을 때도 문구를 붙인다.

### L2 (낮음) LLM 이 `failed_rules` 의 tool 을 고르면 아무 기록 없이 버린다

- `graph.py:273-274` 는 `continue` 만 한다. failures 에도, `_log` 에도 남지 않는다.
- 프로브 : writing_help, 규칙 suggest_tags 실패 뒤 LLM 이 suggest_tags 를 10번 내도 step 1 에서 정상 종료한다. 무한 루프는 없다.
- 일시적인 오류였다면 LLM 이 다른 인자로 다시 시도할 길이 막힌다. 설계 선택이지만 로그에는 남기는 편이 추적에 낫다.

### L3 (낮음) check_draft 에서 LLM 이 get_post 를 3번 쓰면 관련 글 상세 조회가 상한에 막힌다

- `detail_reserve` 는 단계 수만 남기고, tool 별 상한(`TOOL_LIMIT=3`)은 남기지 않는다.
- 반례 : LLM 이 detect · suggest_tags 를 성공시킨 뒤 `get_post(99/98/97)` 를 부름. 규칙 `get_post(1)` 이 `tool 별 상한(3회) 차단` 으로 끝나고 `comment_count None`.

### L4 (낮음) rag_ask 규칙 재시도가 search 대체보다 먼저 단계를 쓴다

- N1 수정으로 실패한 rag_ask 도 규칙으로 다시 부른다. 인덱스가 없으면 다시 불러도 같은 이유로 실패한다.
- 기존 테스트 `test_compose_fallback_respects_max_steps` 의 기대값이 바뀌었다 : max_steps=2 에서 예전에는 search 후보가 나왔지만 이제는 `rag_ask` 2번으로 끝나 후보가 없다. `test_compose_fallback_shares_attempt_limits` 의 max_steps 도 3→4, 5→6 으로 올렸다.
- 기본값 6 에서는 search 대체가 여전히 실행된다. 계획 5-1 의 정의를 따른 결과라 결함은 아니고, 행동 변화로 적어 둔다.

## 5. 고칠 것 목록

- 높음 : 없음
- 중간 : M1 (첫 시도 실패분의 규칙 재시도 몫 예약)
- 낮음 : L1 (최대 반복 문구 조건), L2 (걸러낸 호출 기록), L3 (get_post 상한 몫), L4 (행동 변화 기록)

## 6. 검증하지 못한 범위

- 실제 Gemini 가 한 응답에 병렬 호출을 몇 개까지 내는지는 확인하지 못했다. 그래서 M1 이 실제로 얼마나 자주 생기는지는 모른다.
- 실제 Gemini 의 위치 기반 서명 블록 의미는 가짜 모델로만 확인했다 (critic-5 와 같은 한계).
- 브라우저 실제 화면은 보지 않았다. `new.js` 는 node 테스트로만 확인했다.
- `select_tool` 로그(`agent_runs.jsonl`)의 `supplemented_tools` 는 저장소 테스트가 통과한 것만 확인했다. 프로브로 따로 읽지는 않았다.
- API 의 max_steps 는 6 고정이라, 1~5 경계는 `run_graph` 를 직접 불러서만 확인했다.
