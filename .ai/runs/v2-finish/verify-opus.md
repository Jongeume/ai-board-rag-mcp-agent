# v2-finish 독립 검증 보고 (opus-critic, 읽기 전용)

> 검증자 최종 응답 원문 그대로 (Claude Code 가 파일로 옮김, 2026-12-14).

- 대상 범위: `chore/v2-finish`, `3bd867f..18f68be`. 커밋은 7개이고, 코드 마지막 커밋은 `325bde0`, 그 뒤 `18f68be` 는 문서만 바꿨다.
- PR: https://github.com/Jongeume/ai-board-rag-mcp-agent/pull/8 (headSha `18f68be9489762633d6bbc3cdffb03f170363163`)
- 판정: **merge 가능.** 높음과 중간 문제는 없다. 낮음 7건은 아래 "고칠 것"에 적었고, 문서 서술 두 곳은 고치는 것을 권한다.
- 저장소 파일은 고치지 않았다. 탐침 스크립트와 내려받은 artifact는 저장소 밖 임시 폴더에만 두었다.

## 1. 직접 실행한 명령

| 명령 | 기대 | 실제 |
|---|---|---|
| `.venv/Scripts/python -m ruff check .` | 통과 | `All checks passed!` (종료 0) |
| `pytest -q -p no:cacheprovider -m "not integration"` | 통과 | `156 passed, 292 deselected` (종료 0) |
| `node --test tests/test_new_check.js` | 통과 | 9 pass, 0 fail |
| `pytest --collect-only` | 오류 없음 | 448 수집 |
| `pytest -m integration --collect-only` | 오류 없음 | 292/448 수집 |
| 같은 빠른 묶음을 `TEST_DATABASE_URL`·`DATABASE_URL=postgresql://x:x@127.0.0.1:1/x` 로 실행 | DB 없이 통과 | `156 passed` |
| `3bd867f` 를 `git archive` 로 임시 폴더에 풀고 빠른 묶음 수집 | 변경 뒤보다 적음 | 145/435. 지금은 156/448 |
| Global Constraints grep (`db_path\|index_path\|RAG_INDEX_PATH\|config["DATABASE"]`, 대상 `app scripts tests run.py`) | 출력 없음 | 출력 없음 (종료 1) |
| `git diff --stat 325bde0 HEAD` | 문서만 | README, docs/impl 3개, spec 1개뿐 |
| 탐침: DB 꺼짐을 흉내 낸 `create_app` 에 여러 API 요청 | 아래 2.2 | 아래 2.2 |
| DB 주소를 꺼진 포트로 두고 `create_app()` 실행 | — | `psycopg.OperationalError` 로 기동 실패 |

### CI 재실행 (내가 직접 각 1회)

| 워크플로 | run id | 시도 | headSha | 결과 | 근거 |
|---|---|---|---|---|---|
| full-checks | 49311521618 | 2 | 18f68be | success | 로그 `448 passed in 41.80s`, ruff 통과 |
| smoke | 49311521582 | 2 | 18f68be | success | 아래 smoke 표. artifact 시각이 14:42 로 시도 2와 같다 |
| quick-checks | 49311521795 | 1 (재실행 안 함) | 18f68be | success | 지시 범위 밖이라 조회만 했다 |

- 링크: https://github.com/Jongeume/ai-board-rag-mcp-agent/actions/runs/49311521618 (attempt 2), https://github.com/Jongeume/ai-board-rag-mcp-agent/actions/runs/49311521582 (attempt 2)
- 두 워크플로의 시도 1도 success 였다. 재실행 전에 끝나기를 기다렸다.

## 2. 요구사항 대조표

| 항목 | 판정 | 근거 |
|---|---|---|
| T1 설정 키 `DATABASE_URL`, 옛 키 setdefault 제거 | 됨 | `app/__init__.py:43`, `:50` |
| T1 `ToolContext.database_url` 하나 | 됨 | `app/mcp/registry.py:22-24` |
| T1 `_context_from_settings(settings, database_url)` | 됨 | `registry.py:44`, `:66-72` |
| T1 `store.search(database_url, …)`, `postgresql://` 분기와 `# 임시` 주석 제거 | 됨 | `app/rag/store.py:117-137` |
| T1 색인 없음은 DB 상태로만 판정 | 됨 | `store.py:123-131` |
| T1 `answer_question(question, database_url, embed, generate, min_score, k)` | 됨 | `app/rag/ask.py:10-17`. 순서가 바뀌었지만 호출하는 곳은 모두 키워드 인자다 (grep) |
| T1 `drop_index` 를 한 트랜잭션으로 | 됨 | `tests/fakes.py:153-156` |
| T1 새 테스트 2개 | 됨 | `tests/test_store.py` `test_search_has_no_url_prefix_branch`, `tests/test_mcp_tools.py:19-22` |
| T1 `RAG_INDEX_PATH` 무시 테스트 삭제 | 됨 | `tests/test_rag_ask.py` 에 해당 문자열 없음 |
| T1 옛 키 호환 분기 없음 | 됨 | grep 결과 없음 |
| T2 `pytest.ini` marker 설명 | 됨 | `pytest.ini:6` |
| T2 세 파일의 파일 단위 `pytestmark` 제거와 ast 테스트 | 됨 | `tests/test_ci_config.py` `test_agent_tests_have_no_file_level_integration_mark` |
| T2 빠른 묶음 수 증가 (전·후) | 됨 | 직접 실행: 145 → 156. Agent 테스트 5개가 빠른 묶음에 들어온다 (graph 4, compose 1) |
| T2 빠른 묶음이 DB 에 연결하지 않음 | 됨 | 꺼진 포트 URL 로 156 passed |
| T3 인자 없는 fallback 의 JSONL 줄 | 됨 | `app/agent/graph.py:325-328`. 테스트 `test_fallback_without_args_writes_log_line` (빠른 묶음) |
| T3 rag_qa 빈 검색어면 search_posts 를 부르지 않음 | 됨 | `graph.py:334-339`. 테스트는 integration 이고 CI full 에서 통과 |
| T3 빈 검색어 경로의 로그 줄 | 애매함 | 코드에는 있다 (`graph.py:337`). 그 줄을 단언하는 테스트는 없다 |
| T3 꼬리말 `이름(fallback)` 과 호출하는 두 곳 | 됨 | `app/agent/compose.py:75-87`, `:163`, `graph.py:463-464` |
| T3 API 응답 필드 모양 불변 | 됨 | `app/agent/run.py:16-20` 는 범위 안에서 바뀌지 않았다. 출처는 꼬리말 텍스트에만 붙는다 |
| T4 `run_forever` 가 뜻밖의 예외를 로그하고 sleep 뒤 계속 | 됨 | `app/rag/worker.py:173-175`, `:179`. KeyboardInterrupt 는 잡지 않는다 (테스트 있음) |
| T4 `/api` 의 OperationalError 는 503 + 문구, 그 밖은 500, 화면 경로는 그대로 | 됨 (계획 문언대로) | `app/__init__.py:86-93`, `tests/test_api_errors.py`. 범위 문제는 위험 2.2-2 |
| T4 삼켜지던 assert 고침 | 됨 | `tests/test_index_jobs.py` `seen == ["pending"]` |
| T5 smoke.yml 트리거·if·permissions·concurrency·서비스·env | 됨 | `.github/workflows/smoke.yml:3-38`. 서비스 설정은 full-checks 와 같고 DB 이름만 `board` 다 (diff 로 확인) |
| T5 단계 순서 (키 확인 → seed → build_index → drain → 색인 확인 → smoke → grep → upload) | 됨 | `smoke.yml:39-86`. 키 값은 출력하지 않는다 |
| T5 요약 줄에 `iterations`·단계 `source`, 콘솔에 `iterations=` | 됨 | `scripts/agent_smoke.py:66-79`, `:97`, `:126-134`. CI 로그에 `iterations=2/1/2` 가 찍혔다 |
| T6 spec D5 에 fallback 예외 한 줄 | 됨 | `docs/superpowers/specs/2026-12-14-v2-design.md:17` |
| T6 overview 의 남은 한계 표와 "해결(2차)" | 됨 | `docs/impl/overview.md:168-221` |
| T6 core-logic 의 파일:줄 | 됨 | 아래 5절 |
| T6 v2.md (D1~D8, 주인 결정, mermaid) | 됨 | `docs/impl/v2.md` |
| T6 README 로컬 실행 7단계 | 됨 | `README.md` "로컬 실행" |
| T6 README "스모크 워크플로 실행법" | 애매함 | 트리거만 CI 표에 있다. 실행 방법 (Actions 수동 실행이나 `gh workflow run`, 시크릿 등록) 은 없다 |
| 의존성·스키마 변경 없음 | 됨 | diff 에 requirements 변경 없음. `app/db.py` 는 `get_db` 한 줄만 바뀌었다 |
| 대체 경로 규칙 (decision.md) 불변 | 됨 | 진입 조건 `graph.py:401-402` 는 바뀌지 않았다. 바뀐 것은 로그 줄과 빈 검색어 건너뛰기뿐이고, 둘 다 계획 Review Focus 2·3 이 요구한 것이다 |

### 2.1 Review Focus 5개

1. 색인 없음을 실제 DB 상태로 만든다: 됨. `replace(ctx, index_path=…)` 는 모두 `drop_index` 로 바뀌었다. `store.py:129` 의 조건 (글은 있는데 색인된 글이 없음) 에 맞는다. 글이 0개인 DB 에서는 `[]` 를 돌려준다 (기존 동작).
2. 인자 없는 fallback 의 로그 줄: 됨. 단위 테스트를 직접 실행해 통과했다.
3. 빈 검색어면 search_posts 를 부르지 않음: 됨. 테스트는 CI full 에서 통과했다.
4. `run_forever` 의 뜻밖의 예외: 됨. sleep 을 거치므로 바쁜 반복이 아니다.
5. DB 꺼짐이면 503: `/api/posts` 류는 됨. 다만 아래 2.2 의 반례가 있다.

### 2.2 위험과 반례

1. `/api/agent/run` 은 DB 가 꺼져도 503 이 아니다.
	- 탐침 결과: 응답 200, failures 에 `search_posts: 서버 오류가 발생했습니다`.
	- MCP 레지스트리가 `internal_error` 로 바꾸기 때문이다 (`registry.py:137`).
	- 그런데 README 6단계 ("PostgreSQL 이 꺼져 있으면 API 는 503") 와 `overview.md:154` 는 모든 API 에 해당하는 것처럼 쓴다.
	- `overview.md:211` 은 "MCP 는 internal_error" 라고 일부 인정한다.
2. OperationalError 는 "DB 꺼짐" 보다 범위가 넓다.
	- 탐침에서 `SerializationFailure` 와 `QueryCanceled` 도 503 과 "PostgreSQL 이 켜져 있는지 확인하세요" 를 돌려줬다.
	- psycopg 에서 `DeadlockDetected`, `LockNotAvailable`, `DiskFull` 도 OperationalError 의 하위 클래스다 (직접 확인).
	- 계획 문언과는 맞지만 안내 문구가 원인을 잘못 말한다.
3. DB 가 꺼진 채로 앱을 켜면 503 이 아니라 기동 실패다.
	- `create_app` 이 스키마를 확인하며 연결하므로 (`app/__init__.py:50`) `run.py` 가 traceback 으로 죽는다 (직접 실행).
	- README 6단계만 읽으면 503 을 기대하게 된다.
4. smoke 가 초록이어도 출력이 완전하다는 뜻은 아니다.
	- 시도 2에서 thread_summary 의 요약 칸이 비었는데도 (`empty_slots=1`) 워크플로는 success 였다.
	- `agent_smoke.py` 는 예외가 났을 때만 종료 1 이다.
5. smoke 트리거 비용과 취소.
	- `real-smoke` 라벨이 붙은 PR 에 다른 라벨 (예: `full-checks`) 을 붙이거나 push 할 때마다 실제 Gemini 실행이 새로 돈다.
	- 이전 실행은 `cancel-in-progress` 로 중간에 끊긴다.
6. 시크릿 노출 범위.
	- `GEMINI_API_KEY` 가 job 단위 env 라서 `pip install` (외부 패키지 빌드 스크립트), seed, build_index 단계에도 보인다.
	- 값이 출력되는 경로는 없다. 그래도 키가 필요한 단계 (worker, agent_smoke) 에만 두는 편이 좁다.
7. `_final_iterations` 는 JSONL 줄이 깨져 있으면 `JSONDecodeError` 로 스크립트 전체가 멈춘다 (`agent_smoke.py:73`). `_run_case` 의 try 밖이다.
8. README 4단계 설명이 실제 동작과 조금 다르다.
	- seed 가 글을 넣으면서 이미 색인 작업을 등록한다 (`create_post` → `jobs.enqueue`).
	- 그래서 바로 뒤의 `build_index.py` 는 "색인 작업 0개 등록" 을 출력한다 (smoke 로그로 확인).
	- 해롭지는 않지만, 처음 보는 사람은 이 출력에 헷갈릴 수 있다.

## 3. smoke 결과 (run 49311521582, 시도 2, artifact `smoke-logs` 를 직접 읽음)

| 요청 | intent (route_source) | tool 순서 (source) | 반복 | 빈 칸 | 오류 / 실패 | signature 문자열 |
|---|---|---|---|---|---|---|
| check_draft | check_draft (mode) | detect_duplicate → get_post #1, get_post #15, suggest_tags (모두 llm, 성공) | 2 | 없음 | 없음 | 없음 |
| rag_qa | rag_qa (llm) | 첫 선택이 Gemini 503 → 다시 알림 → rag_ask (llm, 성공) | 1 | 없음 | `tool 선택 LLM 실패: 503 UNAVAILABLE` 1건 | 없음 |
| thread_summary | thread_summary (llm) | get_post (성공), summarize_thread (Gemini 503 실패), 같은 호출이 반복 차단됨 | 2 | `글 · 요약 (요약)` | 503 과 반복 차단 | 없음 |

- 시도 2의 색인 확인: `Indexed posts: 30, failed index jobs: 0`, 워커 로그에 `done` 30줄.
- 키 검사: 워크플로의 `grep -rqF` 단계가 성공했고, 그래서 artifact 가 올라왔다 (조건이 `outcome == 'success'`).
- 내가 artifact 3개 파일에 `AIza…` 패턴과 `REDACTED` 를 찾아봤다: 0건. 키 값 자체는 볼 수 없어서 직접 대조는 못 했다.
- `signature` 문자열은 3개 파일 모두 0건이다.
- fallback 경로는 이번 실제 실행에서 지나가지 않았다. rag_qa 는 다시 알림이 먼저 걸렸다.
- thread_summary 의 빈 칸은 `overview.md:200` 에 적힌 한계와 같은 모양이다 (일시 503 뒤 같은 호출이 차단됨).

## 4. smoke.yml 시크릿과 트리거 점검

- `pull_request` 를 쓴다 (`pull_request_target` 아님). 그래서 fork PR 에는 시크릿이 없고, 키 확인 단계에서 `::error::` 로 실패한다. 값이 새지 않는다.
- 키를 출력하는 `echo` 는 없다. 키 확인은 `-z` 검사뿐이다.
- grep 단계의 `elif [[ $? -ne 1 ]]` 은 grep 의 종료 코드 2 (검사 오류) 를 실패로 처리한다. 맞다.
- `smoke-out` 이 없으면 (앞 단계 실패) 0 으로 통과하고, 올릴 파일도 없다.
- `persist-credentials: false` 와 `permissions: contents: read` 가 있다.
- 트리거 (`branches: [main, dev]`, types 4개, `workflow_dispatch`, job `if`) 는 계획 문언과 같다.
- 남은 위험은 2.2-5 (비용·취소) 와 2.2-6 (env 범위) 이다.

## 5. core-logic.md 줄 참조 대조

- 문서의 기준 커밋 `325bde0` 과 HEAD 는 코드가 같다 (`git diff --stat 325bde0 HEAD` 에 코드 파일 없음).
- 표의 범위 52개를 모두 HEAD 에서 대조했다. 각 범위의 첫 줄과 끝 줄이 해당 함수나 블록의 시작과 끝에 맞는다.
- 본문 안의 세부 줄도 대조했다.
	- graph.py 196, 198, 220-222, 247-248, 249-250, 254-264, 273-287, 370-371, 379-381, 325-328, 334-339
	- tools.py 141-143, repo.py 63, 83-86, worker.py 88-92, 97-103
- **틀린 것: 없다.**
- 사소한 것 두 가지.
	- `graph.py:357-366` 의 끝 366 은 빈 줄이다. 실제 끝은 365 다.
	- `overview.md:214` 의 `app/db.py:71-133` 은 함수 정의 줄 (69) 이 아니라 71 에서 시작한다.
- overview 표본 (379-380, 202-206, 247-248, 273-287, 362-363, 220-222, 460-465, 314-350, 75-90, store 16-40, 64-75, 101-114, db 146-149, repo 83-86, jobs 29-46) 은 모두 맞다.

## 6. 고칠 것 목록

높음: 없음.

중간: 없음.

낮음:
1. README 6단계와 `overview.md:154` 의 503 서술을 좁힌다. `/api/posts` 류와 `/api/rag/ask` 만 해당하고, `/api/agent/run` 은 200 에 failures 로 나오며, DB 가 꺼진 채로 기동하면 실패한다고 적는다 (재현: 2.2-1, 2.2-3).
2. 503 대상을 연결 실패로 좁히거나 문구를 일반화한다. 지금은 `SerializationFailure`·`QueryCanceled` 에도 "PostgreSQL 이 켜져 있는지" 라고 안내한다 (재현: 2.2-2 탐침). 계획 문언을 바꾸는 일이라 주인 판단이 필요하다.
3. 빈 검색어 경로의 로그 줄 (`graph.py:337`) 을 단언하는 테스트가 없다.
4. README 에 smoke 실행법이 없다. 시크릿 등록과 Actions 수동 실행 또는 `real-smoke` 라벨 사용법을 한두 줄 넣는다 (계획 Task 6 문언).
5. smoke 에서 `GEMINI_API_KEY` env 를 필요한 단계로만 좁힌다 (2.2-6).
6. `_final_iterations` 에서 JSON 해석 실패를 무시하게 한다 (2.2-7).
7. README 4단계에 "seed 가 이미 작업을 등록하므로 처음에는 build_index 가 0개를 등록한다" 를 적는다 (2.2-8).

## 7. 확인하지 못한 범위

- 통합 테스트 292개를 로컬에서 직접 돌리지 않았다 (주인 결정: 로컬 Docker 없음). CI full-checks 시도 2 의 `448 passed` 로만 판단했다.
- 실제 키 값으로 artifact 를 grep 하지 못했다. 워크플로 단계의 성공과 패턴 검색으로 대신했다.
- 실제 Gemini 에서 fallback 경로, 서명 블록 제거 경로, 병렬 호출 경로는 이번 smoke 에서 지나가지 않았다.
- smoke 는 1회만 재실행했다. Gemini 503 이 섞이므로 같은 결과가 다시 나오는지는 모른다.
- README 의 Docker 명령과 PowerShell 순서는 실제로 실행하지 않았다 (Docker 금지). 스크립트 코드를 읽어 대조만 했다.
- `.ai/runs/v2-finish/smoke.md` 의 "6 실행 중 3 실행이 빈 칸" 주장은 확인하지 않았다 (`overview.md:199` 의 출처).
- 브라우저 시연은 범위 밖이다.
