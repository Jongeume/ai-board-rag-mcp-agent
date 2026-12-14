# critic-5 — 독립 검증 (db765a6..dbb4c33, 읽기 전용)

## 판정 : PASS-조건부

- 계획 Task 1~4 의 통과 조건은 모두 직접 재현으로 확인했다.
- 계획에 없던 행동 변화가 하나 있다. 실패한 필수 tool 을 규칙으로 다시 부르던 기존 복구가 사라졌다 (아래 N1, 중간).
- 이 변화로 기존 테스트 하나의 기대값이 "복구됨"에서 "복구 안 됨"으로 바뀌었다. 계획은 "설계와 충돌하면 보고에 적는다"고만 했고, 이 변화를 승인한 근거는 계획에 없다.
- 조건 : N1 을 사용자가 의도로 받아들이거나 고친다.

## 1. 전체 테스트 (직접 실행)

| 명령 | 결과 |
|---|---|
| `.venv/Scripts/python -m pytest -q -p no:cacheprovider --basetemp=<scratchpad>/pt/base` | `349 passed in 61.62s` |
| `node --test tests/test_new_check.js` | `# tests 2 # pass 2 # fail 0` |
| `git status --short` (실행 뒤) | 비어 있음 (저장소에 임시 파일 없음) |

## 2. 회귀 테스트가 고치기 전 코드에서 실패하는가

- 방법 : 스크래치 폴더에 `git worktree add --detach <wt> db765a6` → `git checkout dbb4c33 -- tests/` → 같은 테스트 실행. 끝난 뒤 `git worktree remove --force` 로 지웠다 (`git worktree list` 에 남지 않음).
- 결과 : `52 failed, 97 passed` (test_agent_api · graph · intent · compose).
	- 실패 목록에 Task 1 (`reserves_steps_for_required_tools` 5개 유형, `prioritizes_tags`, `keeps_both_required_tools`, `failed_duplicate_check_has_no_recommendation`), Task 2 (`ignores_out_of_range_post_numbers` 5개, `test_extract_post_id` 6개), Task 3 (`unserializable_selection_fields` 9개, `unserializable_llm_tool_args` 3개, dict-key/set/frozenset 3개, `preserves_serializable_fields_and_thought_signature` 2개, `drops_positional_signatures` 2개)가 모두 들어 있다.
- JS : 옛 코드에서 `not ok 1`(null 제안 문구 테스트) 실패, `ok 2`(실패한 단계 표시) 통과. Task 4 는 "코드가 이미 맞으면 테스트만 추가"이므로 계획대로다.

## 3. 요구사항 · 계획 대조표

| 항목 | 판정 | 근거 |
|---|---|---|
| T1 search_posts 만 반복해도 check 결과에 duplicate · related_posts · improved_title · suggested_tags · tools_used | 됨 | 프로브 P1/P9 : `tools_used ['search_posts','detect_duplicate','suggest_tags']`, `duplicate {"level":"high"...}`, `related_posts [{post_id:1...}]`, `suggested_tags [...]`, API 200 |
| T1 step_count <= max_steps | 됨 | P1 `step_count: 6`, P7 max_steps=1/2/3 에서 각각 1/2/3 (assert 통과) |
| T1 같은 tool 무한 반복 방지 유지 | 됨 | P5 같은 search 반복 → `같은 호출 반복 차단` 3회 뒤 규칙 보충, 모델 호출 6회. P6 detect_duplicate 반복 → 차단 4회, 6단계에서 멈춤 |
| T1 tool 없이 끝내도 필수 tool 실행 | 됨 | P2 : `detect_duplicate, suggest_tags, get_post` 모두 rules |
| T1 다른 유형 필수 tool 보충 | 됨 | P4 rag_qa→rag_ask, duplicate_check→detect_duplicate, writing_help→suggest_tags, P10 thread_summary(post 1)→get_post · summarize_thread |
| T1 suggest_tags 를 get_post 보다 앞에 | 됨 | `graph.py:102-116` (필수 먼저, get_post 는 `calls.extend` 로 뒤). P7 max_steps=2 에서 detect · suggest_tags 만 실행 |
| T1 detect_duplicate 실패 → recommendation null | 됨 | `compose.py:54`, P3b `recommendation: null, target_post_id: null` |
| T1 JS null 제안 문구 | 됨 | `static/js/new.js:62-63`, JS 테스트 1 |
| T1 보충 사실을 failures 에 한 줄 | 됨 (중복 있음) | `graph.py:301-302`. check_draft 는 두 줄이 생긴다 (N4) |
| T2 `#0` · `#큰수` 본문 → 200, 큰 수 post_id 아님 | 됨 | API 프로브 : 세 문장 모두 200, steps 에 post_id 인자 없음 |
| T2 "12번 게시글" · "제12번 글" · "#３" · "#0 #5" · "#큰수 #7" · "2026년 계획" | 됨 | 직접 호출 : 12 / 12 / 3 / 5 / 7 / None. 추가로 아랍 숫자 `#٣`→3, `#`+5000자리 `#4`→4 (ValueError 처리), `#9223372036854775808 #1`→1 |
| T2 post_id 필드 범위 밖 400 유지 | 됨 | 필드 0, -1, 2**63, 2**64, "3", True, 1.0 → 모두 400. 검사가 본문 추출보다 앞 (`ai_api.py:106-110`) |
| T3 dict 키 · set · frozenset 큰 정수, object(), 순환, usage 큰 정수, 깊은 중첩 → 200 + failures | 됨 | 프로브 8종 모두 200, `저장할 수 없는 값이 있어 버린 필드: <필드>` |
| T3 usage 만 큰 정수일 때 서명 키 보존 | 됨 | 직접 호출 : `additional_kwargs == {'__gemini_function_call_thought_signatures__': ...}`, `usage_metadata None` |
| T3 additional_kwargs 안 나쁜 키만 버리고 서명 키 유지 | 됨 | object · 2**64 키 · set 각각 `kw kept: ['__gemini_function_call_thought_signatures__']` |
| T3 인자 순환 참조 · 큰 정수 → 500 아님 | 됨 | `cyc args 200`, 실패 문구 "64비트 정수 범위를 벗어나거나 순환 참조" |
| T3 공유(비순환) 컨테이너는 막지 않음 | 됨 | `_out_of_int64({"a":x,"b":x}) == False` |
| T3 걸러낸 호출이 있으면 위치 서명 블록 제거 | 됨 | 직접 호출 : 한 개 걸렀을 때 `[{'type':'text'...}]`, 다 남겼을 때 블록 유지 |
| T3 직렬화기는 실제 체크포인트 것 | 됨 | `graph.py:13,27,147` `JsonPlusSerializer().dumps_typed`. 큰 정수 · object · 순환 리스트 모두 TypeError 를 내는 것 확인 |
| T4 실패한 단계 표시 JS 테스트 | 됨 | `tests/test_new_check.js` 두 번째 테스트, 통과 |
| 과제 9절 최대 반복 · 같은 tool 반복 방지 · 실패 이유 반영 · tool 목록 | 됨 | 위 P1~P7, answer 끝 줄 "사용한 tool:" / "실패한 단계:" |
| 과제 10절 4단계 "MCP tool 로 관련 게시글 상세 정보" | 애매함 | LLM 이 다른 tool 로 예산을 다 쓰면 get_post 가 실행되지 않는다 (N2) |

## 4. 새 지적

### N1 (중간) 실패한 필수 tool 을 규칙으로 다시 부르던 복구가 사라짐 — 계획에 없는 변화

- 원인 : `_rule_calls(state, ctx, missing)` 가 `missing`(한 번도 시도 안 한 것)만 본다 (`graph.py:102`). 옛 코드는 한 번뿐인 보충(`not supplemented`)에서 "성공하지 않은" 필수 tool 을 다시 불렀다.
- 계획 Task 1-1 의 "시도 = 성공 · 실패 · 차단" 정의는 **새 강제 보충**의 무한 루프 방지용이다. 기존 한 번 보충까지 없애라는 문장은 계획에 없다.
- 반례 (옛 코드 worktree 와 새 코드에서 같은 프로브를 직접 실행) :
	- check 모드, LLM 이 `detect_duplicate({"title": "x"})`(body 빠짐) 뒤 끝냄
		- 옛 코드 : 규칙으로 detect_duplicate 를 다시 실행해 성공, `duplicate high`, `related_posts [#1, comment_count 1]`, `recommendation comment`
		- 새 코드 : `duplicate null`, `related_posts []`, `recommendation null`. "AI로 점검" 출력의 중복 판단 · 관련 글이 빠진다
	- writing_help, LLM 이 `suggest_tags({"title": "x"})` 뒤 끝냄 : 옛 코드 `suggested_tags [...]`, 새 코드 `suggested_tags []`, tools_used `[]`
	- thread_summary(post_id=1), LLM 이 `get_post(2)` 뒤 끝냄 : 옛 코드 `post` 있음, 새 코드 `result.post null`
- 기존 테스트 `test_thread_summary_rejects_wrong_args_and_recovers_with_rules` 가 `..._without_retrying_attempted_tools` 로 이름 · 기대값이 바뀌었다 (`tests/test_agent_compose.py` diff : `result == {"post": None, "summary": None}`). `test_thread_summary_rejects_result_with_wrong_id`, `test_compose_fallback_*` 의 max_steps 조정도 같은 이유로 보인다.
- 고칠 것 : 강제 보충은 `missing` 기준을 유지하되, `not supplemented` 한 번 보충에서는 "성공하지 않았고 같은 인자로 막히지 않을" 필수 tool 을 다시 부르게 하거나, 이 변화를 사용자가 의도로 승인한다.

### N2 (중간~낮음) 예산 예약이 check_draft 의 get_post 를 몫으로 두지 않음

- `reserve` 는 빠진 필수 tool 수만 센다 (`graph.py:79`). check_draft 는 detect_duplicate → suggest_tags → get_post 두 단계 이상이 필요하다.
- 반례 : LLM 이 매번 search_posts 만 내면 (P1/P9) steps 가 `search×4, detect_duplicate, suggest_tags` 로 끝나 get_post 가 한 번도 실행되지 않는다. `related_posts[0].comment_count: null`.
- 과제 10절 4단계 "MCP tool 로 관련 게시글 상세 정보를 가져온다"가 이 경로에서는 충족되지 않는다. 계획의 통과 조건(related_posts 존재)은 만족한다.
- 같은 반례에서 search_posts 4번째 호출은 상한(3회)으로 막혀 단계 하나를 낭비한다.

### N3 (낮음) 정상 흐름에서도 "실패한 단계"에 보충 줄이 뜸

- LLM 이 tool 없이 끝내는 흔한 경우(P2)에도 `필수 tool 미호출로 규칙 보충: ...` 이 failures → 화면 "실패한 단계 :" 와 answer 끝 줄에 나온다. 모든 tool 이 성공해도 실패처럼 보인다.
- 계획이 정한 동작이라 결함은 아니고 표시 문제다.

### N4 (낮음) check_draft 보충 문구가 두 줄로 중복

- P1/P2 : `필수 tool 미호출로 규칙 보충: detect_duplicate, suggest_tags` 와 `필수 tool 미호출로 규칙 보충: suggest_tags` 가 함께 남는다. 첫 줄은 실제로 detect_duplicate 만 불렀을 때 찍힌다 (`graph.py:94-96` 이 detect_duplicate 하나만 돌려줌).
- 같은 이유로 `rule_calls[:remaining]` 로 잘렸을 때도 문구는 잘리기 전 이름을 다 적는다 (P7 max_steps=1 : suggest_tags 는 실행 안 됐는데 문구에 있음).

### N5 (낮음) 범위 밖 번호가 검색 핵심어로 쓰임

- `#0 #18446744073709551616 댓글 요약해줘` → thread_summary, 규칙 search_posts 인자 `{"keyword": "#18446744073709551616"}`. 200 이고 계획 조건은 만족하지만 쓸모없는 검색이다.

### N6 (낮음) 인자 검사 중 TypeError 가 아닌 예외가 나면 그 응답의 모든 호출을 잃음

- `_can_checkpoint` 는 TypeError 만 잡는다 (`graph.py:148`). 인자 루프(`graph.py:277`)에서 다른 예외가 나면 바깥 `except` 로 가서 `kept` 가 비고 규칙 보충으로 넘어간다. 500 은 아니다. 지금 확인한 큰 정수 · object · 순환은 모두 TypeError 라 실제로 재현되지는 않았다.

## 5. 고칠 것 목록

- 높음 : 없음
- 중간 : N1 (실패한 필수 tool 복구 회귀 — 고치거나 사용자 승인), N2 (check 모드에서 get_post 몫 예약)
- 낮음 : N3, N4, N5, N6

## 6. 검증하지 못한 범위

- 실제 Gemini 응답 형식 : 위치 기반 `function_call_signature` 블록의 실제 인덱스 의미(invalid_tool_calls 가 섞일 때 위치가 어긋나는지), id 가 None 인 호출에 새 uuid 를 줄 때 id 기준 서명 맵이 어긋나는지는 가짜 모델로만 봤다.
- 브라우저 실제 화면 : `new.js` 는 node vm 테스트로만 확인했다.
- 가짜 모델이 **같은 AIMessage 객체**를 여러 번 돌려주면 `'ToolMessage' object has no attribute 'tool_calls'` 예외가 났다 (메시지 id 가 같아 add_messages 가 덮어쓰는 것으로 추정). 실제 모델은 매번 새 메시지를 주므로 가짜 모델 사용 방식의 문제로 보고 판정에서 뺐다. 옛 코드에서도 같은지는 확인하지 않았다.
- LLM 라우터가 본문에서 0 · 음수 post_id 를 뽑는 경우(`intent.py:103` 은 큰 쪽만 검사)는 이번 변경 범위 밖이라 보지 않았다.
- 문서(`docs/impl/overview.md`) 대조는 요청대로 범위 밖.
