# critic-8 — 독립 검증 (c12b634..05947b1, Task 7, 읽기 전용)

## 판정 : PASS-조건부

- Task 7 통과 조건 2개를 직접 재현했다 (가짜 모델, 실제 Gemini · 네트워크 없음).
- 회귀 테스트 2개는 c12b634 코드에서 실패하고 05947b1 에서 통과한다.
- Task 1~6 불변식은 퍼즈 1,800회(시드 60 × max_steps 1~6 × 요청 유형 5)에서 예외 0건, 위반 0건이다.
- `_related_ids` 의 None 은 모든 호출 지점에서 안전하다 (코드 + 재현).
- 조건 : 관련 글 상세 조회는 여전히 "보장"이 아니다. 낮음 2건(N1' · N2')이 남는다 (4절).
- PASS 는 가짜 모델 기준이다. 실제 Gemini 동작은 입증하지 못했다.

## 1. 전체 테스트 (직접 실행)

| 명령 | 실제 출력 |
|---|---|
| `.venv/Scripts/python -m pytest -q -p no:cacheprovider --basetemp=<scratchpad>/pt/base` | `366 passed in 59.26s` |
| `node --test tests/test_new_check.js` | `# tests 2 # pass 2 # fail 0` |
| `git status --short` (끝난 뒤) | app/ · static/ · tests/ 변경 없음. docs/ · README.md 변경만 보임 (다른 작업자, 범위 밖) |

## 2. 회귀 테스트가 고치기 전 코드(c12b634)에서 실패하는가

- 방법 : 스크래치에 `git worktree add --detach <wt> c12b634`, 그 안에서 `git checkout 05947b1 -- tests/`, `tests/test_agent_api.py` 실행.
- 결과 : `2 failed, 55 passed`
	- `test_agent_run_check_reserves_related_detail_after_unrelated_lookups` : `test_agent_api.py:237` AssertionError (get_post(1) 없음)
	- `test_agent_run_keeps_both_selections_with_reused_message_id` : `AttributeError: 'ToolMessage' object has no attribute 'tool_calls'`
- 같은 worktree 에서 내 퍼즈를 돌리면 옛 코드는 예외 141건 · 관련 글 상세 누락 11건. 새 코드는 예외 0건 · 6건 (3절).
- 끝난 뒤 `git worktree remove --force`. `git worktree list` 는 본 저장소와 원래 있던 `orca/.../게시판-디자인-개선` 만 남음.

## 3. 대조표

프로브 : 저장소 밖 `<scratchpad>/probe/test_probe9.py`. `-p tests.conftest --rootdir=.` 로 저장소 fixture 사용.
가짜 모델 : `tests/fakes.py` `FakeToolModel` 하위 클래스. tool 선택 응답과 구조화 출력(RouteDecision · ComposeOut)을 나눴다.

### 3-1. Task 7 (`docs/superpowers/plans/2026-12-14-final-fix.md:113-125`)

| 항목 | 판정 | 근거 |
|---|---|---|
| N1 반례 : get_post(2)(3)(4) + search×4 를 두 번 | 됨 | steps `get_post 2(llm,T) 3(llm,T) 4(llm,F 관련 글 상세 조회 몫 차단) detect(rules,T) suggest(rules,T) get_post 1(rules,T)`. related_posts `[(1, comment_count 1)]`. 6단계 |
| N1 변형 : detect 를 LLM 이 먼저 부른 뒤 get_post 3개 (순서 (3,4,2) (2,3,4) (5,4,3) (2,5,3)) | 됨 | 네 경우 모두 셋째 무관 get_post 가 차단되고 규칙 get_post(1) 성공, related #1 comment_count 1 |
| N2 : 같은 id 두 번 (회귀 테스트) | 됨 | 전체 테스트에서 통과, 옛 코드에서 AttributeError |
| N2 변형 : id `same` 3번 (tool 선택 2번 + 마지막 tool 없는 응답), check · thread_summary · writing_help | 됨 | 메시지 id 11/11, 9/9, 8/8 모두 서로 다름. 두 선택 모두 남음. failures `[]` |
| 코드 : 예약 조건 | 됨 | `app/agent/graph.py:305` `detail_reserve = int(detail_ids is None or bool(detail_ids))`, `graph.py:80-87` handled 기준이 Task 5 와 같음 |
| 코드 : id 바꾸기 | 됨 | `graph.py:327-328` |

### 3-2. `_related_ids` 의 None 처리 (`graph.py:68-77`)

| 호출 지점 | 판정 | 근거 |
|---|---|---|
| `_pending_related_ids(state, None)` | 안전 | `graph.py:81-82` `not None` → None 그대로 |
| 프롬프트 | 안전 | `graph.py:263` `if related_ids:`. 프로브 : detect 전 프롬프트에 "관련 글 번호" 줄 없음, 뒤에는 `[1]`. 퍼즈 1,800회 프롬프트에 `관련 글 번호: None` 0건 |
| 예산 예약 | 안전 | `graph.py:305` None → 1 |
| 규칙 호출 | 안전 | `graph.py:317` `detail_ids or []` |
| 실행 단계 | 안전 | `graph.py:342-343,355` `(detail_ids or [])` |
| check_draft 외 유형 | 안전 | `graph.py:69-70` `[]` → 예약 0 |
| 다른 파일 | 해당 없음 | `grep _related_ids|_pending_related_ids|detail_ids` : graph.py 밖 사용 없음 |
| detect 가 영원히 실패 (embed 예외) | 안전 (500 없음) | steps `get_post 2,3(T) 4(F 차단) detect(rules,F) suggest(rules,F)`, step_count 5. 다만 4절 N2' |

### 3-3. Task 1~6 불변식 (퍼즈)

퍼즈 : 호출마다 0~7개 tool 호출을 무작위로(잘못된 인자 · 없는 tool · 다른 글 본문 detect 포함), 메시지 id 도 `None/dup/dup2` 중 무작위. 1,800회.

| 불변식 | 판정 | 근거 |
|---|---|---|
| 예외 · 500 없음 | 됨 | 0건 (옛 코드 141건) |
| step_count <= max_steps, len(steps) == step_count | 됨 | 0건 |
| 필수 tool 규칙 시도 tool 마다 1회 이하 | 됨 | 0건 |
| 예산이 남았으면 필수 tool 이 성공했거나 규칙 시도됨 | 됨 | 0건 |
| 같은 호출 반복 : 성공한 단계 중 같은 (tool, args) 없음 | 됨 | 0건 |
| tool 별 성공 3회 이하 | 됨 | 0건 |
| 모든 단계 성공 + 필수 tool 모두 성공 → failures `[]` | 됨 | 0건. (max_steps=1 에서 필수 tool 이 빠진 경우의 최대 반복 문구 120건은 Task 6-2 정의대로라 위반에서 뺐다) |
| 메시지 id 중복 없음 | 됨 | 0건 |
| check 결과 키 duplicate · related_posts · improved_title · suggested_tags | 됨 | 모든 check 실행에 있음 |
| check, max_steps=6 : duplicate · suggested_tags 있음, tools_used 에 detect · suggest | 됨 | 0건 |
| check, max_steps=6 : related_posts[0].comment_count 가 null 아님 | 부분 | 360회 중 6회 null (4절 N1') |

### 3-4. 과제 원본 9 · 10절 (`W16 과제요구사항.md:150-201`)

| 항목 | 판정 | 근거 |
|---|---|---|
| 9 최대 반복 · 같은 tool 반복 방지 · 사용한 tool | 충족 | 3-3 퍼즈 |
| 10-4 MCP tool 로 관련 글 상세 | 부분 (개선됨) | 무관한 get_post 로는 더 막히지 않는다. 남은 경로는 N1' |
| 10 출력 6항목 | 충족 | 3-3 check 결과 키, `tools_used` |

## 4. 새 지적

### N1' (낮음) 관련 글 상세가 여전히 빠지는 두 경로

1. LLM 이 detect_duplicate 를 다른 본문으로 다시 불러 후보가 바뀐다. 퍼즈 null 6건 모두 이 경우다 (마지막 단계가 LLM detect 라 예산이 남지 않음).
	- 예 (시드 19) : `detect(rules) suggest(rules) get_post 1(rules) get_post 3(llm) rag_ask(llm) detect(llm, 다른 본문)` → related_posts 가 새 후보 기준이라 첫 글 comment_count null.
	- critic-7 이 이미 짚은 경로다. Task 7 범위 밖.
2. 후보가 2개 이상일 때 LLM 이 셋째 get_post 를 둘째 후보에 쓰면 첫째 후보가 상한에 막힌다.
	- 재현 : `min_score=0.0` (후보 [1, 5]), LLM `detect(body)` → `get_post(2) get_post(4) get_post(5)`.
	- 실제 : `get_post 2,4,5(llm,T) suggest(rules,T) get_post 1(rules,F tool 별 상한(3회) 차단)`. related_posts `[(1, None), (5, 0), ...]`.
	- 원인 : `graph.py:355` 는 `requested in detail_ids` 면 어느 후보든 셋째 몫을 허락한다. 계획 문구("후보 중 아직 처리되지 않은 글이 있을 때 1을 예약")는 지켰지만 "첫 글 comment_count" 는 보장하지 않는다.
	- 기본 min_score 의 샘플 데이터에서는 후보가 1개라 재현되지 않았다. 실제 데이터에서는 후보 2개가 흔할 수 있다.
- 제안 : 한계로 기록하거나, 셋째 몫을 `detail_ids[0]` 에만 허락한다.

### N2' (낮음 · 정보) detect 가 끝내 실패하면 관련 글 예약이 헛돈다

- `_related_ids` 는 성공한 detect 가 없으면 계속 None → `detail_reserve` 1, 셋째 get_post 차단이 계속된다.
- 규칙 detect 까지 실패한 뒤에는 조회할 후보가 생길 수 없는데 LLM 예산 1단계와 get_post 1회를 계속 막는다.
- 재현 (embed 예외) : `get_post 4(llm,F 관련 글 상세 조회 몫을 남기기 위해 호출 차단)`. failures 에 이 차단 문구가 실패로 남는다.
- 영향 : 결과는 어차피 duplicate null. 화면의 "실패한 단계" 줄이 하나 늘 뿐.

### N3' (정보) 내부 예약 차단이 사용자 "실패한 단계" 에 보인다

- N1 반례의 failures : `['get_post: 관련 글 상세 조회 몫을 남기기 위해 호출 차단: get_post', '최대 반복(6회)에 도달해 멈췄습니다']`.
- 결과(관련 글 · 중복 · 태그)는 완전한데 실패 2줄이 붙는다. Task 6 의 "규칙 재시도 몫" 차단과 같은 방식이다. 결함은 아니다.

## 5. 고칠 것 목록

- 높음 : 없음
- 중간 : 없음
- 낮음 : N1' (첫 후보 우선 · detect 재호출) — 고치거나 README 한계에 기록
- 낮음 · 정보 : N2', N3'

## 6. 검증하지 못한 범위

- 실제 Gemini 를 부르지 않았다. 실제 응답 메시지 id 가 겹치는지, 병렬 호출 개수는 모른다.
- 브라우저 화면은 보지 않았다. `new.js` 는 node 테스트 2개로만 확인했다.
- 퍼즈는 시드 60개 무작위 조합이다. 모든 경로를 덮었다고 입증하지 않는다.
- 후보 2개 이상 경로는 `min_score=0.0` 인위 설정으로만 재현했다. 기본 설정의 실제 데이터에서 빈도는 모른다.
- `/api/agent/run` 은 max_steps=6 고정이라 1~5 는 `run_graph` 직접 호출로만 확인했다.
- 과제 4~8 · 11~12절은 이번 범위가 아니라 다시 보지 않았다.
