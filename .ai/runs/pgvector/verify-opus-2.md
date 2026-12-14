# feat/pgvector 2차 독립 검증 (opus-critic, 읽기 전용)

- 범위 : 5e04705..49cae33. Task 4 · 5 · 6 (36ddf88 · 9524883 · 03ebd28) 과 origin/dev merge 커밋 49cae33.
- 요구 원본
	- 계획 `docs/superpowers/plans/2026-12-14-pgvector.md` 의 "추가 Task" 절
	- 옛 단언 `git show e3d2400^:tests/test_fakes.py`
	- 설계 2.2
	- 지휘 결정 (라벨 트리거 · 워크플로마다 따로 둔 concurrency 그룹). 요청문에 있던 Claude Code 요약이다
- 판정 근거 : 직접 실행한 결과, 직접 읽은 코드와 GitHub 실행 로그만 썼다.

## 최종 판정

**pgvector 변경(Task 4~6, merge 결과)은 merge 가능. 다만 PR #5 의 full-checks 는 지금 빨간색이고, 원인은 이 브랜치 밖에 있다.**
- 높음 1건 : H1. 범위 밖 Agent 테스트가 Linux 에서만 실패한다. 이 브랜치에서는 Agent 파일을 고칠 수 없다.
- 중간 : 없음
- 낮음 2건

## 1. 실행한 명령과 결과

| # | 명령 | 기대 | 실제 |
|---|---|---|---|
| 1 | (03ebd28 에서) `.venv/Scripts/python -m pytest -q -p no:cacheprovider` | 전부 통과 | 336 passed |
| 2 | (HEAD 49cae33, board-pg Up) 같은 명령 | 전부 통과 | **356 passed** (123.6s) |
| 3 | `.venv/Scripts/python -m ruff check .` (HEAD) | 통과 | All checks passed |
| 4 | `node --test tests/test_new_check.js` (HEAD) | 통과 | tests 5 · pass 5 · fail 0 |
| 5 | `git diff --stat origin/dev..HEAD -- app/agent tests/test_agent_*.py` | 비어 있음 | 비어 있음 |
| 6 | 저장소 밖 임시 폴더에 `git archive 03ebd28` 를 풀고 `app/rag/store.py` 만 b97d00e 판으로 바꾼 뒤 `pytest tests/test_store.py::test_comment_during_embedding_leaves_post_pending` | 실패 (테스트가 경쟁 상황을 실제로 잡는지 확인) | **1 failed** (`indexed_at < updated_at` 에서 두 값이 같음) |
| 7 | `gh run view 49228602318 --log-failed` (headSha 03ebd28) | — | 2 failed / 346 passed : `test_agent_run_rejects_unserializable_llm_tool_args[depth]`, `test_detect_duplicate_reports_pending_index_count[with-candidates]` (ForeignKeyViolation) |
| 8 | `gh run view 49250489444 --log-failed` (headSha 49cae33) | — | **1 failed / 355 passed** : `[depth]` 만 실패 |
| 9 | `gh pr view 5` | — | 라벨 `full-checks`, base dev. 검사 : full-checks FAILURE · quick-checks SUCCESS |
| 10 | Windows .venv 3.13.14 와 `docker run python:3.13-slim` (3.13.18) 에서 5000단 중첩 dict 를 `json.dumps(…, sort_keys=True, ensure_ascii=False, allow_nan=False)` | — | Windows : `RecursionError` / Linux : **dumps ok** (두 쪽 모두 recursionlimit 1000) |
| 11 | 임시 스키마 probe2.py : 글 읽기 → 댓글 추가 → `build_index` | — | `indexed_at==updated_at: True`, 그 댓글이 든 chunk 0개 (L1) |

## 2. 요구사항별 판정

| 항목 | 판정 | 근거 |
|---|---|---|
| T4 `pull_request` branches `[main, dev]` · types 에 `labeled` 포함 | 충족 | `.github/workflows/full-checks.yml:4-6` |
| T4 job `if` (pull_request 가 아님 · base main · 라벨 있음) | 충족 (읽음) | `full-checks.yml:21`. 라벨이 붙은 dev PR #5 에서 실제로 돌았다 (실행 8) |
| T4 라벨 없는 dev PR 에서 skipped, 그래도 quick-checks 에 영향 없음 | 읽어서 충족 / 실제는 **미검증** | 서로 다른 워크플로 파일이라 required check 이름도 다르다. 라벨 없는 dev PR 에서 full-checks.yml 이 돈 기록은 아직 없다 (#6 은 이 파일이 없던 때) |
| T4 concurrency 를 워크플로마다 따로 | 충족 | full-checks `group: full-checks-${{ github.ref }}`, quick-checks `${{ github.workflow }}-${{ github.ref }}` → `quick-checks-…`. 실행 49250489444 · 49250489392 가 같은 시각에 시작했고 quick-checks 가 success (취소되지 않음). 06:38 opened+labeled 때는 full-checks 끼리만 취소됨 (49228600306 cancelled) — 의도한 동작 |
| T4 README 의 SQLite · Chroma 표현 정리, 라벨 안내 한 줄 | 충족 | `README.md:3 · 44 · 67 · 71`, `tests/test_ci_config.py::test_readme_has_no_sqlite_or_chroma` |
| T5 chunk 단위로 단언, 글마다 하나로 줄이지 않음 | 충족 | `tests/test_vector_regression.py:66-84`. 행 수 == `len(build_chunks(SAMPLE_POSTS))` 를 단언한다. DISTINCT ON 없이 chunk 마다 점수를 정렬한다 |
| T5 옛 단언과 같은 의미 | 충족 | 옛 단언은 정규화된 fake 벡터의 내적, 새 단언은 `1 - 코사인 거리` 다. 정규화된 벡터에서 두 값은 같다 (768칸 중 늘어난 칸은 0). 1위 글 = 1, 1·2위 차 >= 0.2 (2위가 같은 글이어도 됨), 무관 질의는 모든 chunk 최대 < 0.3. 세 단언 모두 같다 |
| T5 글 단위 테스트 유지 | 충족 | 9524883 은 `tests/test_vector_regression.py` 에 추가만 했다 |
| T6 임베딩 전에 스냅숏, 반영 때 그 값 | 충족 | `app/rag/store.py:85-89, 76-80` |
| T6 테스트가 경쟁 상황을 재현 | 충족 | embed 안에서 별도 연결로 댓글을 커밋한다. 수정 전 코드에서는 실패하고 (실행 6), 지금은 통과한다 |
| T6 설계 2.2 "읽을 때 기억한 updated_at" | 부분 충족 | 글 읽기와 스냅숏이 다른 연결 · 트랜잭션이라 그 사이 틈이 남는다 (L1) |
| merge 뒤 Agent 파일 미수정 (origin/dev 기준) | 충족 | 실행 5 |
| merge 뒤 로컬 전체 테스트 | 충족 | 실행 2 |
| merge 뒤 GitHub full-checks | **미충족** | 실행 8, H1 |

## 3. 문제

### 높음

**H1. `tests/test_agent_api.py::test_agent_run_rejects_unserializable_llm_tool_args[depth]` 가 Linux 에서만 실패한다. 이 때문에 PR #5 의 full-checks 가 빨간색이다.**
- 원인 (직접 확인)
	- 이 테스트는 5000단 중첩 dict 를 `json.dumps` 하면 `RecursionError` 가 난다고 전제한다 (`app/agent/graph.py:82-83` 의 검사).
	- 실행 10 에서 보듯 Windows Python 3.13 은 RecursionError 를 내지만, Linux Python 3.13.18 은 같은 호출을 그대로 직렬화한다. C 코드의 재귀 한도가 플랫폼마다 다르기 때문이다.
	- 그래서 Linux 에서는 그 tool 호출이 거르지 않고 실행된다. get_post 단계가 `{'post_id': 1, 'extra': …}` 로 하나 더 기록되어 `== [{'post_id': 2}]` 단언이 깨진다.
- pgvector 와는 관계없다
	- 이 테스트와 그 검사는 dev 에 들어온 feat/agent-goal-loop 쪽 코드다. HEAD 와 origin/dev 사이에 Agent diff 는 없다.
	- 모듈 전체가 integration 이라 quick-checks 에서는 돈 적이 없다. full-checks(Linux)에서 처음 드러났다.
- 영향
	- dev 의 required check 는 quick-checks(성공)라서 dev merge 는 막히지 않는다.
	- 하지만 dev→main PR 에서는 full-checks 가 항상 돌기 때문에 이대로면 반드시 실패한다.
	- 실제 동작에는 큰 해가 없다고 본다 (지나간 인자는 get_post 의 pydantic 검증 `extra` 금지에서 invalid_input 으로 걸린다고 추정, 확인하지 않음). 문제는 테스트가 플랫폼에 따라 결과가 갈린다는 점이다.
- 할 일 : 이 브랜치에서는 Agent 파일 수정이 금지이므로 별도 fix 브랜치가 필요하다. 예 : 중첩을 직접 깊이를 세어 막거나, 테스트의 중첩 깊이를 플랫폼과 무관하게 실패하는 값으로 바꾼다. 어느 쪽으로 할지는 사용자가 정한다.

**참고 : 03ebd28 실행에서 난 ForeignKeyViolation 은 해결됐다.**
- 원인 : dev 쪽 `test_detect_duplicate_reports_pending_index_count` 가 Chroma 를 전제로, DB 에 글을 넣지 않고 `make_index(SAMPLE_POSTS)` 를 불렀다. chunks.post_id 의 FK 에 걸린 것이다.
- 49cae33 merge 에서 `seed_sample_posts` 를 먼저 부르게 바뀌었다 (`tests/test_mcp_tools.py:237-238`). 실행 8 에서 통과했다.

### 중간
- 없음

### 낮음

**L1. Task 6 뒤에도 "글 읽기 → 스냅숏" 사이에 틈이 남는다.**
- 재현 : 실행 11. `scripts/build_index.py` 는 `list_posts_full` 을 한 연결에서 읽고, `build_index` 는 다른 연결에서 스냅숏을 읽는다. 그 사이에 달린 댓글은 chunk 에 없는데도 `indexed_at == updated_at` 이 된다.
- 틈은 몇 ms 이고 (임베딩 시간 전체였던 1차 M3 보다 훨씬 좁다), 계획 Task 6 이 적은 그대로 구현했다.
- 다음 브랜치의 워커는 설계 2.2 대로 글 본문과 updated_at 을 한 번의 읽기(같은 트랜잭션)에서 얻어야 한다.

**L2. `detect_duplicate` 의 `pending_index_count` 는 아직 상수 0 이다.**
- 근거 : `app/mcp/tools.py:142`.
- 이제 `indexed_at` 으로 셀 수 있지만, 설계 2.3 F 와 2.2 는 이 브랜치 범위 밖이라 결함은 아니다. 다음 브랜치에서 할 일로 적어 둔다.

## 4. 확인하지 못한 범위
- 라벨 없는 dev PR 에서 full-checks job 이 실제로 skipped 로 표시되는지, 그리고 branch protection 이 그것을 어떻게 다루는지 (실행 기록 없음)
- `labeled` 이벤트로 다른 라벨을 붙였을 때 진행 중인 full-checks 가 취소되고 다시 도는 동작 (읽어서는 그렇게 된다)
- H1 을 고친 뒤 Linux 에서 전체가 초록인지
- `[depth]` 말고 다른 Agent 테스트가 플랫폼에 따라 다르게 도는지는 GitHub 실행 1회(355 passed)로만 봤다
- 1차 기록의 M2 (한 글이 후보를 다 차지함) 와 L1 ~ L6 은 이번 범위에서 다시 보지 않았다
