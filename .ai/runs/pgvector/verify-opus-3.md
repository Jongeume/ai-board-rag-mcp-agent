# feat/pgvector 3차 독립 검증 — Task 7 tool 인자 중첩 깊이 상한 (opus-critic, 읽기 전용)

- 범위 : 49cae33..9975348 (e246713 계획, 9975348 구현)
- 요구 원본
	- 계획 `docs/superpowers/plans/2026-12-14-pgvector.md` 의 Task 7
	- 지휘 결정 (Claude Code 요약, 요청문)
- 판정 근거 : 직접 읽은 코드와 직접 실행한 결과만 썼다.

## 최종 판정

**merge 가능.** 2차 기록의 H1 (Linux 에서만 `[depth]` 실패) 이 해결됐다.
- 높음 · 중간 : 없음
- 낮음 2건

## 1. 실행한 명령과 결과

| # | 명령 | 기대 | 실제 |
|---|---|---|---|
| 1 | `git diff --stat 49cae33..HEAD -- app tests` | Task 7 파일만 | `app/agent/graph.py` +26, `tests/test_agent_graph.py` +27. 추가만 있다 (계획 문서 외 다른 파일 없음) |
| 2 | `git diff 49cae33..HEAD -- app/agent tests/test_agent_*.py` 를 읽음 | 상수 · 도우미 · `_valid_calls` 의 검사 하나 · 테스트 2개 | 그 범위 그대로. `json.dumps` 와 `RecursionError` 를 잡는 경로는 그대로 남아 있다 |
| 3 | Windows .venv `pytest -q -p no:cacheprovider` (HEAD) | 전부 통과 | **358 passed** |
| 4 | `ruff check .` · `node --test tests/test_new_check.js` | 통과 | All checks passed · pass 5 fail 0 |
| 5 | `docker run python:3.13-slim` (3.13.18). 저장소를 읽기 전용으로 마운트해 컨테이너 안에 복사하고, DB 는 `host.docker.internal` 의 board_test. `[depth]` · `[cycle]` · `[object]` · `[set]` 와 Task 7 테스트 2개를 3번 반복 | 매번 통과 | **6 passed ×3** |
| 6 | 같은 Linux 컨테이너에서 전체 `pytest -q` | 전부 통과 | **358 passed** |
| 7 | scratchpad/depth.py : `_arg_depth` 경계 · 순환 · 공유 참조 · 시간 측정 | — | 아래 2절 |
| 8 | `_valid_calls` 에 기존 `cyclic_dict()` · `deeply_nested_dict()` · `{2**64}` 를 넣어 봄 | — | cycle · depth → "인자 중첩이 32단을 넘습니다", set → "인자를 JSON으로 저장할 수 없습니다" |
| 9 | 끝난 뒤 board_test 에서 `t_%` · `probe_%` 스키마 수 | 0 | 0. 검증용 컨테이너는 멈춤 |

## 2. 확인 결과

| 항목 | 판정 | 근거 |
|---|---|---|
| 범위가 이 검사 하나뿐 | 충족 | 실행 1 · 2. `graph.py:26-28, 75-90, 102-106` |
| 상한 이유를 주석에 | 충족 | `graph.py:26-27` |
| 깊이 계산 정확 (경계값) | 충족 | dict 1 · 31 · 32 · 33 단 → 1 · 31 · 32 · 33, 5000 단 → 33. list 32 · 33 → 32 · 33. `{"a": (1, frozenset({(2,)}))}` → 4. `{}` → 1, `{"a": {}}` → 2, 스칼라 → 0 |
| 재귀 없이 끝남 | 충족 | 명시적 스택을 쓴다 (`graph.py:76-89`). 5000단도 예외 없이 33 |
| 순환에서 끝남 | 충족 | dict 순환 · list 순환 · 넓은 순환(`d["a"]=d; d["b"]=d`) 모두 33. 깊이 우선이라 한 경로로 33에 바로 닿는다 |
| 공유 참조에서 시간이 폭증하지 않음 | **미충족 (낮음)** | L1 |
| 테스트가 상한 바로 위 · 아래 두 값으로 결정적 | 충족 | `tests/test_agent_graph.py:619-636`. 32 는 통과, 33 은 실패이고 메시지를 정확히 비교한다. Windows · Linux 모두 통과 |
| 기존 `[depth]` · `[cycle]` 이 이제 깊이 검사로 거부됨 | 충족 | 실행 8. RecursionError 나 json 의 순환 검사에 기대지 않는다 |
| 테스트 값은 바꾸지 않음 | 충족 | `tests/test_agent_api.py` 는 diff 없음 |
| Linux 에서 결정적으로 통과 | 충족 (로컬 Docker 기준) | 실행 5 · 6. GitHub Actions 에서 다시 돈 결과는 보지 않았다 |

## 3. 문제

### 높음 · 중간
- 없음

### 낮음

**L1. 같은 객체를 여러 번 가리키는 구조(DAG)에서는 경로 수만큼 지수적으로 돈다.**
- 재현 : `v=None; for _ in range(n): v=[v, v]` 로 만든 `{"a": v}`. 측정 결과는 아래와 같다.

| 깊이 | `_arg_depth` | `json.dumps` |
|---|---|---|
| 17 | 0.09s | 0.015s |
| 19 | 0.31s | 0.06s |
| 21 | 1.16s | 0.23s |
| 23 | 4.7s | 1.0s |

- 깊이 32 (상한 안이라 거부되지 않음) 면 2^31 개 노드를 돈다. 23단 측정에서 추정하면 수십 분이다.
- 원래부터 있던 `json.dumps` 도 같은 지수 폭증을 겪는다. 새 검사는 그 앞에 약 4~5배 비용을 더한다.
- 실제로 일어날 수 있는지 : 실제 LLM 의 tool_call args 는 JSON 텍스트를 파싱해 만든 트리라서 공유 참조가 생기지 않는다고 본다 (추정, langchain 내부는 확인하지 않음). 그래서 낮음이다.
- 막으려면 방문한 노드 수에 상한을 두거나, `id()` 로 이미 본 객체를 기록하면 된다. 고칠지는 사용자가 정한다.

**L2. 순환 참조도 "인자 중첩이 32단을 넘습니다" 로 보고된다.**
- 실제 원인(순환)과 문구가 다르다. 거부 결과와 failures 에 남는 동작은 맞다.

## 4. 확인하지 못한 범위
- 이 커밋으로 GitHub Actions full-checks 를 다시 돌린 결과 (로컬 Linux Docker 로만 확인)
- langchain · Gemini 어댑터가 공유 참조가 있는 args 를 만들 수 있는지 (L1 의 실제 가능성)
