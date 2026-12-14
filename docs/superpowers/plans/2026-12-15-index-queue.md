# 색인 작업 대기열 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.
> 이 저장소에서는 `jungle-study:codex-harness` 로 Task 마다 Codex 가 테스트 먼저 구현하고, 커밋은 Claude Code 가 한다.

**Goal:** 글 · 댓글 저장 트랜잭션에서 색인 작업을 등록하고, 별도 워커(`scripts/worker.py`)가 임대 · 임베딩 · 반영 · 재시도로 `chunks` 를 갱신하며, `detect_duplicate` 가 색인 대기 글 수를 실제로 센다.

**Architecture:** `app/rag/jobs.py` 가 작업 등록 · 대기 수(트랜잭션 안에서 쓰는 SQL 도우미)를, `app/rag/retry.py` 가 DB 없는 순수 재시도 정책(오류 분류 · 백오프 · 서버 지연 값)을, `app/rag/worker.py` 가 `Worker` (임대 → 트랜잭션 밖 임베딩 → 반영 트랜잭션 → 성공/재시도/실패 기록)를 맡는다. `app/repo.py` 의 쓰기 함수가 같은 트랜잭션에서 `jobs.enqueue` 를 부르고, `scripts/build_index.py` 는 모든 글의 작업을 등록하는 스크립트가 된다. 워커의 시간은 주입한 시계로만 읽어 테스트에서 가짜 시계로 기다림을 대신한다.

**Tech Stack:** Python 3.13, Flask, psycopg 3, pgvector, PostgreSQL 17 (`FOR UPDATE SKIP LOCKED`), google-genai 3.9 (`google.genai.errors.APIError`), pytest, GitHub Actions full-checks.

**Spec:**
- 2차 설계 : `docs/superpowers/specs/2026-12-14-v2-design.md` — 0장 D7, 1.3 의 "색인 대기 수", 2.2 쓰기 경로 1~5, 2.3 의 A~F (G 는 영향받는 두 테스트만)
- 요구사항 원본 : `D:/ObsidianVaults/크래프톤정글/주차 학습/16주차/00. 프로젝트 목표/W16 과제요구사항.md` (7절 RAG · 10절 통합 시나리오)
- 앞 계획 : `docs/superpowers/plans/2026-12-14-pgvector.md` (스키마 · `store` · 테스트 고정물), 결과 `.ai/runs/pgvector/`

## Global Constraints

- **로컬 Docker 없음 (주인 결정 12-14).** 로컬 · 하네스에서는 `-m "not integration"` 만 돈다. DB 가 필요한 테스트는 모두 `@pytest.mark.integration` (또는 `pg_url` 고정물로 자동 표시)이고, PR 의 full-checks(PostgreSQL 서비스 컨테이너)에서만 돈다. 그래서 integration 테스트도 로컬에서 실행하지 못한 채 쓰게 된다 — 기존 고정물(`pg_url` · `app` · `client` · `tests.fakes`)과 기존 테스트의 패턴을 그대로 따른다.
- 스키마는 바꾸지 않는다 (`index_jobs` · `posts.updated_at` · `indexed_at` 는 pgvector 브랜치에서 만들었다). 같은 글 pending 은 하나 : `index_jobs_one_pending`.
- **Agent 코드(`app/agent/*`) · 화면 코드(`static/*`) 는 고치지 않는다.** `pending_index_count` 는 이미 compose 가 그대로 넘기고 `static/js/new.js` 가 `> 0` 일 때 " · 아직 색인 중인 글 N개" 를 붙인다 (`tests/test_new_check.js` 로 확인됨). 이번에 바꾸는 것은 `detect_duplicate` 의 실제 계산뿐.
- 재시도 (설계 2.2-3) : 일시 오류(429 · 타임아웃 · 5xx)만 지수 백오프 + 지터. **Claude Code 해석** : "최대 5회 (2·4·8·16·32초, 약 1분)" 를 *재시도 최대 5회* 로 읽는다 — 첫 시도 + 재시도 5번 = 시도 최대 6번, n번째 재시도 전 기다림 `2**n` 초 + 지터 (합 약 62초). 6번째 시도도 일시 오류면 `failed`. 서버가 재시도 지연을 알려 주면 그 값(지터 없이). 영구 오류(키 없음 · 잘못된 입력 · 그 밖의 분류 안 된 예외)는 바로 `failed` + `last_error`.
- 지터 : `2**n + rand() * 1.0` 초 (`rand` 는 주입, 기본 `random.random`). 정해진 2·4·8·16·32 를 아래 한계로 둔다.
- 임대 : `locked_until = now + 300초`. `locked_until` 값을 그 임대의 표(fencing token)로 쓴다 — 반영 · 실패 기록은 `status='running' AND locked_until = <내 임대>` 일 때만.
- 워커의 "지금" 은 주입한 `clock()` (기본 `datetime.now(timezone.utc)`) 하나로만 읽는다. SQL 의 `now()` 와 섞지 않는다 (작업 등록의 `DEFAULT now()` 만 예외).
- 폴링 1초 (설계 2.2-2).
- 색인 대기 정의 (설계 2.2-4) : `indexed_at IS NULL OR updated_at > indexed_at` 인 글 수.
- 문서 : README 의 실행 절만 (워커 실행 방법). `docs/impl/overview.md` · `core-logic.md` 는 건드리지 않는다.
- 의존성 추가 없음.

## Review Focus

1. 임베딩 중에 같은 글에 댓글이 달림 → 워커가 기억한 옛 `updated_at` 을 `indexed_at` 으로 남기고, 새 pending 작업이 다시 처리한다 (D3, Task 4).
2. 같은 글에 작업 두 개가 겹쳐 늦게 끝난 옛 임베딩이 새 chunk 를 덮어씀 → 반영 트랜잭션은 `indexed_at` 이 기억한 값보다 새로우면 chunk 를 바꾸지 않고 작업만 `done` (Task 3 `test_stale_result_does_not_overwrite_newer_index`).
3. 실패한 작업을 pending 으로 되돌릴 때 같은 글의 새 pending 이 이미 있음 → 유일 제약 위반으로 워커가 죽으면 안 된다. 이 작업은 `done` + `last_error = "새 작업으로 넘김: <원래 오류>"` (Task 3 `test_retry_yields_to_newer_pending_job`).
4. 임대가 끝난 뒤 늦게 돌아온 워커의 결과 → 표(locked_until)가 달라 반영하지 않는다 (E2, Task 4).
5. 워커 실행 중 DB 가 끊김 → `run_forever` 는 한 줄 출력 뒤 폴링을 계속하고, `--drain` · `--once` 는 한 줄 오류 + 종료 1, 추적 정보 없음 (Task 3 스크립트 테스트).

---

### Task 1: 재시도 정책 (순수 로직, 단위 테스트)

**Files:**
- Create: `app/rag/retry.py`
- Test: `tests/test_retry.py` (전부 단위, DB 없음)

**Interfaces:**
- Produces (`app/rag/retry.py`):
  - `MAX_RETRIES = 5`, `BASE_DELAY = 2.0`, `JITTER = 1.0`
  - `@dataclass(frozen=True) class Failure: transient: bool; message: str; retry_after: float | None = None`
  - `classify_error(exc: BaseException) -> Failure` — `exc` 와 그 `__cause__` / `__context__` 사슬을 따라가며 :
    - `google.genai.errors.APIError` : `code` 가 429 · 408 · 500~599 → 일시, 그 밖 → 영구. 일시면 `retry_after = server_retry_delay(error)`
    - `TimeoutError`, `httpx2.TimeoutException`, `httpx2.TransportError`, `ConnectionError` → 일시
    - `psycopg.Error` → 일시 (반영 트랜잭션 실패 · DB 순간 끊김)
    - 사슬에 위 어느 것도 없으면 영구 (예 : 원인 없는 `llm.LLMError("GEMINI_API_KEY가 설정되지 않았습니다")`, `ValueError`)
    - `message` 는 가장 바깥 예외의 `str()` 앞 200자 (비면 예외 클래스 이름)
  - `server_retry_delay(error) -> float | None` — 우선순위 : ① `error.details` 의 `error.details[]` 중 `@type` 이 `type.googleapis.com/google.rpc.RetryInfo` 인 항목의 `retryDelay` (`"17s"`, `"1.5s"` 형식) ② `error.response.headers["Retry-After"]` 의 초 숫자. 없거나 못 읽거나 음수면 `None`.
  - `backoff_delay(retry_number: int, rand: Callable[[], float]) -> float` — `retry_number` 1..5 에 `BASE_DELAY ** retry_number + rand() * JITTER`.
  - `next_step(failure: Failure, attempts: int, rand) -> float | None` — 다음 시도까지 기다릴 초, 더 시도하지 않으면 `None`. `attempts` 는 방금 끝난 시도까지 센 수(1부터). 영구 → `None`; `attempts > MAX_RETRIES` → `None`; 아니면 `failure.retry_after` 가 있으면 그 값, 없으면 `backoff_delay(attempts, rand)`.

- [ ] **Step 1: 실패하는 테스트** (`tests/test_retry.py`, 실제 `google.genai.errors.ClientError(429, {...})` · `ServerError(503, {...})` 객체를 만들어 `llm.LLMError(...)` 의 `__cause__` 로 감싸 넘긴다 — `raise LLMError(...) from api_error` 를 `try` 로 잡아 쓴다) :
  - `test_429_and_5xx_and_timeouts_are_transient` : 429 · 500 · 503 · 408, `TimeoutError`, `httpx2.ReadTimeout("x")`, `httpx2.ConnectError("x")`, `psycopg.OperationalError("x")` → `transient is True`.
  - `test_missing_key_and_bad_request_are_permanent` : `LLMError("GEMINI_API_KEY가 설정되지 않았습니다")` (원인 없음) · `ClientError(400, …)` · `ClientError(403, …)` · `ValueError("차원")` → `transient is False`, `"GEMINI_API_KEY" in message` (첫 경우).
  - `test_server_retry_delay_from_retry_info` : 429 응답 JSON `{"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": "quota", "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "17s"}]}}` → `retry_after == 17.0`; `"1.5s"` → `1.5`; RetryInfo 없음 → `None`; `"abc"` → `None`.
  - `test_backoff_schedule_with_jitter` : `rand=lambda: 0.0` 로 1..5 → `[2, 4, 8, 16, 32]`; `rand=lambda: 0.999` → 각각 `< 2**n + 1`.
  - `test_next_step_limits` : 일시 · `attempts` 1..5 → 기다림 있음, 6 → `None`; 영구 · 1 → `None`; `retry_after=17.0` · `attempts=1` → `17.0` (백오프 무시).
- [ ] **Step 2: 실패 확인** — `.venv/Scripts/python -m pytest -q -p no:cacheprovider tests/test_retry.py` → FAIL (모듈 없음).
- [ ] **Step 3: 구현** — 위 Interfaces 대로.
- [ ] **Step 4: 통과 확인** — `.venv/Scripts/python -m ruff check . && .venv/Scripts/python -m pytest -q -p no:cacheprovider -m "not integration"` 통과.
- [ ] **Step 5: 커밋** (Claude) — `feat: 색인 재시도 정책 — 일시/영구 오류 구분, 지수 백오프 + 지터, 서버 지연 값 우선`

### Task 2: 저장 트랜잭션 안의 작업 등록 · 색인 대기 수 (B · F)

**Files:**
- Create: `app/rag/jobs.py`, `tests/test_index_jobs.py`
- Modify: `app/repo.py` (`create_post` · `add_comment`), `app/mcp/tools.py` (`detect_duplicate`, Chroma 주석 삭제)
- Modify tests: `tests/test_mcp_tools.py` (pending 테스트에 0 이 아닌 경우 추가)

**Interfaces:**
- Produces (`app/rag/jobs.py`, 모두 호출자 트랜잭션 안에서 쓰는 함수, 커밋하지 않음):
  - `enqueue(conn, post_id: int) -> None` — `INSERT INTO index_jobs (post_id) VALUES (%s) ON CONFLICT (post_id) WHERE status = 'pending' DO NOTHING` (pending 이 이미 있으면 그대로 둠 — 설계 2.2-1)
  - `enqueue_all(conn) -> int` — 모든 글에 `enqueue` 와 같은 규칙으로 한 문장 `INSERT … SELECT id FROM posts … ON CONFLICT … DO NOTHING`, 새로 등록한 수를 돌려줌
  - `pending_index_count(conn) -> int` — `SELECT count(*) FROM posts WHERE indexed_at IS NULL OR updated_at > indexed_at`
- `app/repo.py` : `create_post` 는 태그까지 넣은 뒤, `add_comment` 는 `updated_at` 갱신 뒤 **같은 `_write_transaction` 블록 안에서** `jobs.enqueue(conn, post_id)` (모듈 속성으로 불러 테스트가 `monkeypatch.setattr(jobs, "enqueue", …)` 할 수 있게). 그래서 `seed_database` · `seed_sample_posts` 로 넣은 글도 작업이 생긴다.
- `app/mcp/tools.py::detect_duplicate` : 검색 전에 `with closing(db.connect(ctx.db_path)) as conn: pending = jobs.pending_index_count(conn)`, 반환 모양 그대로 (`hits` 가 없을 때 포함).

- [ ] **Step 1: 실패하는 테스트** (`tests/test_index_jobs.py`, 전부 integration — `pg_url` · `client` 사용) :
  - **A0** `test_create_post_registers_one_job` : `POST /api/posts` → 201, `index_jobs` 에 그 글의 `pending` 1행 (`attempts=0`, `locked_until IS NULL`). 같은 글에 댓글 2개 → 여전히 pending 1행 (pending 은 하나).
  - **A0** `test_comment_after_done_registers_new_job` : 작업을 SQL 로 `done` 으로 바꾼 뒤 댓글 → pending 1행 새로 (done 1 · pending 1).
  - **B1** `test_failed_post_save_leaves_no_job` : `repo.create_post(conn, …, created_at="not-a-date")` → `psycopg.Error`; 롤백 뒤 `posts` · `index_jobs` 0행. `repo.add_comment(conn, 999, …)` (없는 글, FK 위반) → `psycopg.Error`, `index_jobs` 0행.
  - **B2** `test_failed_job_registration_rolls_back_post` : `monkeypatch.setattr(jobs, "enqueue", <psycopg.errors.CheckViolation 을 던지는 함수>)` → `POST /api/posts` 는 500 (`{"error": "서버 오류가 발생했습니다"}`), `posts` · `post_tags` · `tags` 0행. 같은 방식으로 댓글 → 500, `comments` 0행, 그 글의 `updated_at` 은 그대로.
  - **F1** `test_pending_index_count_counts_unindexed_and_stale_posts` : `seed_sample_posts` · `make_index` 뒤 `pending_index_count == 0`; 새 글 1개 → 1; 색인된 글에 댓글 → 2.
  - **F2** `test_detect_duplicate_reports_real_pending_count` (`tests/test_mcp_tools.py`) : 기존 `test_detect_duplicate_reports_pending_index_count` 의 고정물 위에서 `repo.create_post` 로 색인 안 된 글 2개 → `detect_duplicate` 결과 `pending_index_count == 2` (기존 0 단언 테스트는 그대로 둔다).
  - **F3** `test_ai_check_shows_pending_index_count` (`tests/test_index_jobs.py`) : `tests/test_agent_api.py::test_agent_run_check_example` 와 같은 방식(`board` 와 같은 준비 : `embed_texts` · `generate` 가짜, `FakeToolModel`)으로 "AI로 점검" 요청(`/api/agent/run`, check_draft) 을, 색인 뒤 새 글 1개를 만든 상태에서 보냄 → 200, `result["pending_index_count"] == 1`. 화면 표시는 `node --test tests/test_new_check.js` 의 기존 테스트(` · 아직 색인 중인 글 3개`)가 맡는다.
- [ ] **Step 2: 실패 확인** — 로컬은 DB 가 없으므로 `.venv/Scripts/python -m pytest -q -p no:cacheprovider --collect-only tests/test_index_jobs.py` 로 수집만 확인하고, 단위 묶음 `-m "not integration"` 이 여전히 초록인지 본다. (실패 → 통과는 PR full-checks 에서 확인)
- [ ] **Step 3: 구현** — 위 Interfaces 대로.
- [ ] **Step 4: 통과 확인** — `.venv/Scripts/python -m ruff check . && .venv/Scripts/python -m pytest -q -p no:cacheprovider -m "not integration"` 통과, 새 테스트 모두 `integration` 으로 표시됨(`-m integration --collect-only` 에 나옴).
- [ ] **Step 5: 커밋** (Claude) — `feat: 글 · 댓글 저장 트랜잭션에서 색인 작업 등록, detect_duplicate 가 색인 대기 글 수를 셈`

### Task 3: 워커 — 임대 · 임베딩 · 반영 · 재시도 (A · C), `scripts/worker.py`, `build_index.py` 를 작업 등록으로

**Files:**
- Create: `app/rag/worker.py`, `scripts/worker.py`, `tests/test_worker.py`
- Modify: `app/rag/store.py` (`_chunk_rows` · `replace_post_chunks` 로 나눔, `build_index` 는 그대로 동작), `scripts/build_index.py`, `tests/fakes.py` (`FakeClock`, `drain`), `tests/test_vector_regression.py` (G2 · G3 만), `tests/test_store.py` (build_index 스크립트 테스트만), `README.md` (실행 절)

**Interfaces:**
- Consumes: Task 1 `retry.classify_error` · `retry.next_step`; Task 2 `jobs.enqueue` · `jobs.enqueue_all` · `jobs.pending_index_count`.
- Produces (`app/rag/store.py`):
  - `chunk_rows(chunks: list[dict], vectors: list[list[float]]) -> list[tuple[int, int, str, Vector]]` — 지금 `build_index` 안의 개수 · 차원 검사(`ValueError` 문구 그대로)와 행 만들기를 옮김. `build_index` 도 이것을 씀.
  - `replace_post_chunks(conn, post_id: int, rows, model: str) -> None` — 그 글의 chunk 만 `DELETE` 후 `INSERT` (테이블 잠금 없음)
- Produces (`app/rag/worker.py`):
  - `LEASE_SECONDS = 300`, `POLL_SECONDS = 1.0`
  - `class Worker(url: str, embed=None, clock=None, rand=None, sleep=time.sleep, log=print)` — `embed` 기본 `embeddings.embed_texts`
  - `Worker.run_once() -> str` — 아래 중 하나 : `"idle"` (잡을 작업 없음), `"done"`, `"stale"` (더 새 색인이 있어 반영 안 함, 작업은 done), `"retry"`, `"yielded"` (재시도할 차례지만 같은 글의 새 pending 이 있어 그쪽에 넘김), `"failed"`, `"lost"` (임대를 잃어 아무것도 쓰지 않음). DB 오류(`psycopg.Error`)가 **임대 · 기록 단계**에서 나면 그대로 올린다.
    1. **잡기** (짧은 트랜잭션) : `now = clock()`; `SELECT id, post_id, attempts FROM index_jobs WHERE (status='pending' AND next_run_at <= %(now)s) OR (status='running' AND locked_until < %(now)s) ORDER BY next_run_at, id LIMIT 1 FOR UPDATE SKIP LOCKED` → 없으면 `"idle"`. 있으면 `status='running', locked_until = now + LEASE_SECONDS, attempts = attempts + 1` 로 바꾸고 커밋. 이 `locked_until` 이 임대 표.
    2. **처리** (트랜잭션 밖) : 짧은 읽기로 `repo.get_post` 와 그 글의 `updated_at` 을 함께 읽어 기억 (같은 연결의 한 트랜잭션, 커밋/롤백 후 연결은 트랜잭션 없이 둠). 글이 없으면 작업 `done` (`"done"`). `documents.build_chunks([post])` → `embed([...], "document")` → `store.chunk_rows`.
    3. **반영** (한 트랜잭션) : 작업 행을 `WHERE id=%s AND status='running' AND locked_until=%s FOR UPDATE` 로 다시 확인 — 없으면 롤백 `"lost"`. `UPDATE posts SET indexed_at = %(remembered)s WHERE id = %s AND (indexed_at IS NULL OR indexed_at <= %(remembered)s) RETURNING id` — 행이 없으면 chunk 는 그대로 두고 작업만 `done` (`"stale"`). 있으면 `store.replace_post_chunks(conn, post_id, rows, store.current_embed_model())` → 작업 `status='done', locked_until=NULL, last_error=NULL` → 커밋 `"done"`.
    4. **실패** (2 · 3 에서 예외) : 반영 트랜잭션은 롤백(이전 chunk 유지). `failure = retry.classify_error(exc)`, `wait = retry.next_step(failure, attempts_after_claim, rand)`. 새 트랜잭션에서 표가 맞을 때만 : `wait is None` → `status='failed', last_error=failure.message, locked_until=NULL` (`"failed"`); 아니면 같은 글의 다른 pending 이 있으면 `status='done', last_error='새 작업으로 넘김: ' + message` (`"yielded"`), 없으면 `status='pending', next_run_at = now + wait, locked_until=NULL, last_error=message` (`"retry"`). 표가 안 맞으면 `"lost"`.
  - `Worker.drain(max_runs: int = 10_000) -> int` — `run_once` 가 `"idle"` 일 때까지, 처리한 작업 수(`idle` 아닌 결과 수)를 돌려줌
  - `Worker.run_forever(stop: threading.Event | None = None, poll: float = POLL_SECONDS) -> None` — `run_once` 반복, `"idle"` 이면 `sleep(poll)`. `psycopg.Error` 는 `log` 로 한 줄(`"DB 오류: <첫 줄>"`) 남기고 `sleep(poll)` 뒤 계속. `stop` 이 set 되면 끝.
  - 작업 하나 처리할 때마다 `log(f"작업 {job_id} 글 {post_id}: {결과}")` (실패 · 재시도면 `: {message}` 덧붙임).
- Produces (`scripts/worker.py`): `main(argv=None, embed=None) -> int` — `--db` (기본 `db.default_database_url()`), `--once` (`run_once` 1번), `--drain` (`drain` 뒤 종료), 둘 다 없으면 `run_forever` (Ctrl+C → 0). `load_dotenv()`, stdout utf-8. `--once` · `--drain` 에서 `psycopg.Error` → 첫 줄만 출력, 종료 1. 시작할 때 대상 DB 를 `db.mask_database_url` 로 가려 출력.
- Produces (`scripts/build_index.py`): `main(argv=None) -> int` — `--db` 만. 한 트랜잭션에서 `jobs.enqueue_all` → 출력 `"색인 작업 {n}개 등록 (게시글 {total}개, 색인 대기 {pending}개). scripts/worker.py 로 처리하세요"`. `store.indexed_models` 가 비어 있지 않고 현재 모델과 다르면 먼저 `"임베딩 모델이 바뀌었습니다 (<옛> → <새>). 전체 재색인합니다"` 출력 (설계 2.2-5). `psycopg.Error` → 한 줄 + 1. `embed` 인자는 없앤다 (이 스크립트는 임베딩하지 않음).
- Produces (`tests/fakes.py`):
  - `class FakeClock` — `__init__(start: datetime | None = None)` (기본 `datetime.now(timezone.utc)`), `__call__() -> datetime`, `advance(seconds: float) -> None`
  - `drain(url, embed=fake_embed, clock=None) -> int` — `Worker(url, embed=embed, clock=clock, rand=lambda: 0.0, log=lambda *_: None).drain()`

- [ ] **Step 1: 실패하는 테스트**
  - `tests/test_worker.py` 단위 (DB 없음) :
    - `test_worker_script_reports_unreachable_db` : subprocess 로 `scripts/worker.py --db postgresql://board:board@127.0.0.1:1/x --drain` → 종료 1, stdout 한 줄 이상, `Traceback` 없음. (`--once` 도 같게)
    - `test_build_index_script_reports_unreachable_db` 는 `tests/test_store.py` 의 기존 테스트가 이미 맡는다 (모양 유지).
  - `tests/test_worker.py` integration (`pg_url`, `FakeClock`, `rand=lambda: 0.0`) :
    - **A1** `test_saved_post_is_indexed_by_one_worker_run` : `POST /api/posts` (제목 "프로세스 문맥 교환 비용", 본문 임의) → `Worker(pg_url, embed=hash_embed, clock=FakeClock()).run_once() == "done"` → 그 글의 chunk 수 == `len(build_chunks([post]))`, `embed_model == "gemini-embedding-001"`, `indexed_at == updated_at`, 작업 `done` · `attempts == 1` · `locked_until IS NULL`; `store.search(pg_url, hash_embed([제목+본문], "query")[0])[0]["post_id"] == 새 글`; 다시 `run_once() == "idle"`.
    - **A2** `test_ai_check_finds_freshly_indexed_post_as_duplicate` (시연 장면) : `seed_sample_posts` 뒤 `drain(pg_url, embed=hash_embed)` → 새 글 저장 → `drain` → 그 글과 같은 제목 · 본문으로 "AI로 점검" (`/api/agent/run`, Task 2 F3 와 같은 준비, 단 `embed_texts` 는 `hash_embed`) → `result["duplicate"]["level"] == "high"`, 후보 첫 글 == 새 글, `pending_index_count == 0`.
    - **A3** `test_comment_replaces_chunks` : 색인 뒤 댓글 (본문에 고유 단어 "쿼카코알라") → pending 1 → `run_once() == "done"` → 그 글 chunk 들 중 하나에 "쿼카코알라" 포함, 이전 chunk 행 id 와 겹치는 것 없음, `indexed_at == updated_at`.
    - **C1** `test_retries_429_twice_then_succeeds` : `embed` 가 처음 두 번 `LLMError` (원인 `ClientError(429, {...RetryInfo 없음})`) 를 던지고 세 번째에 `fake_embed`. `run_once() == "retry"` → 작업 `pending`, `attempts == 1`, `next_run_at == clock() + 2s`, `last_error` 있음 → 곧바로 `run_once() == "idle"` → `clock.advance(2)` → `"retry"`, `next_run_at == clock() + 4s` → `advance(4)` → `"done"`, `attempts == 3`, chunk 있음.
    - **C2** `test_server_retry_delay_wins` : 첫 오류에 RetryInfo `"17s"` → `next_run_at == clock() + 17s`.
    - **C3** `test_gives_up_after_five_retries` : 늘 503 → `retry` 5번 (기다림 2 · 4 · 8 · 16 · 32 만큼 `advance`) 뒤 6번째 `run_once() == "failed"`, `attempts == 6`, `status == 'failed'`, `last_error` 에 `503`, chunk 없음, 이후 `advance(3600)` 해도 `"idle"`.
    - **C4** `test_missing_key_fails_without_retry` : `embed=embeddings.embed_texts` (conftest 가 키를 비움) → `"failed"`, `attempts == 1`, `last_error` 에 `"GEMINI_API_KEY"`.
    - **C5** `test_failure_while_replacing_keeps_previous_chunks` : 색인 완료 상태에서 댓글 → `monkeypatch.setattr(store, "replace_post_chunks", <DELETE 를 실행한 뒤 psycopg.errors.DiskFull 을 던지는 함수>)` → `run_once() == "retry"` → 그 글의 chunk 행(id · text)과 `indexed_at` 이 전과 같음, 작업 `pending`.
    - `test_stale_result_does_not_overwrite_newer_index` (Review Focus 2) : 작업 하나를 잡은 뒤(embed 안에서) 다른 `Worker` 로 같은 글의 더 새 상태를 먼저 색인하게 만들고(embed 안에서 댓글 추가 → 두 번째 워커 `run_once`), 첫 워커의 결과는 `"stale"`, chunk 는 두 번째 워커의 것 그대로.
    - `test_retry_yields_to_newer_pending_job` (Review Focus 3) : 임베딩 중 댓글(새 pending 생김) + 그 임베딩이 429 → `run_once() == "yielded"` (예외 없음), 원래 작업 `done` + `last_error` 가 `"새 작업으로 넘김: "` 로 시작, pending 1개.
    - `test_build_index_script_enqueues_all_posts` : `seed_sample_posts` 뒤 작업을 모두 `done` 으로 바꾸고 → `build_index.main(["--db", pg_url]) == 0` → pending == 글 수, 출력에 `"색인 작업 5개 등록"`; 한 번 더 → `"색인 작업 0개 등록"`.
  - `tests/test_vector_regression.py` (설계 2.2-5 에 따른 변경, 단언의 뜻은 유지) :
    - **G2** : `build_index_script.main(["--db", pg_url])` (embed 인자 없이) 출력에 `"gemini-embedding-001 → other-model"` · `"전체 재색인"` 그대로 → 이어서 `fakes.drain(pg_url)` → `indexed_models == ["other-model"]`, search 정상.
    - **G3** : seed 뒤 `build_index_script.main(["--db", pg_url]) == 0` → `fakes.drain(pg_url)` → chunk 수 · `indexed_at = updated_at` 단언 그대로, 마지막 단언 `index_jobs 0행` 은 `status <> 'done'` 인 작업 0행 + `done` 작업의 글 집합 == 전체 글 (동기 색인 → 작업 대기열로 바뀐 것).
  - `tests/test_store.py` 의 `script_builds_index_from_db` 는 "작업 등록 + `drain`" 으로 같은 결과(검색 결과)를 확인하게 바꾼다.
- [ ] **Step 2: 실패 확인** — 단위 `tests/test_worker.py -m "not integration"` → FAIL (모듈 없음). integration 은 `--collect-only` 로 수집만.
- [ ] **Step 3: 구현** — 위 Interfaces 대로. README 실행 절 : `python scripts/seed.py --reset` → `python scripts/build_index.py` (작업 등록) → `python scripts/worker.py` (별도 터미널, 1초 폴링, `--drain` 은 쌓인 작업만 처리하고 종료) → `python run.py`. 새 글 · 댓글은 워커가 떠 있으면 자동 색인된다는 한 줄, 그리고 "AI로 점검" 의 "아직 색인 중인 글 N개" 가 무엇인지 한 줄.
- [ ] **Step 4: 통과 확인** — `.venv/Scripts/python -m ruff check . && .venv/Scripts/python -m pytest -q -p no:cacheprovider -m "not integration"` 통과.
- [ ] **Step 5: 커밋** (Claude) — `feat: 색인 워커 — 임대(SKIP LOCKED) · 트랜잭션 밖 임베딩 · 반영 · 재시도, build_index 는 작업 등록`

### Task 4: 동시성 · 장애 시나리오 (D · E, 실제 스레드 · 프로세스)

**Files:**
- Create: `tests/test_worker_concurrency.py` (전부 integration)
- Modify: 테스트가 드러낸 결함이 있을 때만 `app/rag/worker.py` (Interfaces 는 Task 3 그대로)

**Interfaces:**
- Consumes: Task 3 `Worker` · `FakeClock` · `drain`.
- 기다림은 `threading.Event.wait(timeout=10)` 처럼 상한을 두고, 상한을 넘으면 실패로 단언한다 (멈춘 채 CI 를 붙잡지 않게).

- [ ] **Step 1: 테스트**
  - **D1** `test_two_workers_take_a_job_once` : 글 1개 · 작업 1개. 워커 A 의 embed 는 `entered.set()` 뒤 `release.wait(10)`. 스레드로 A `run_once` → `entered` 기다림 → 워커 B `run_once() == "idle"` → `release.set()` → A 결과 `"done"`; embed 호출 총 1번.
  - **D1b** `test_two_workers_drain_many_jobs_without_duplicates` : 글 20개 (`repo.create_post`). 스레드 2개가 각자 `Worker(...).drain()` → 두 워커의 embed 가 받은 글 ID 를 합치면 각 글이 정확히 한 번, 모든 작업 `done`.
  - **D2** `test_web_write_succeeds_while_worker_applies` : `store.replace_post_chunks` 를 감싸 원래 함수를 부른 뒤 `in_apply.set()` · `release.wait(10)` (반영 트랜잭션이 열린 채 멈춤). 워커 스레드 시작 → `in_apply` 기다림 → 그동안 `client` 로 다른 글 작성 · 다른 글에 댓글 → 둘 다 2초 안에 201. 같은 글에 댓글은 스레드로 보내고 `release.set()` 뒤 10초 안에 201. 워커 결과 `"done"`.
  - **D3** `test_comment_during_embedding_is_reindexed` : embed 가 멈춘 사이 같은 글에 댓글 → 풀어 줌 → 결과 `"done"`, 그 글 `indexed_at < updated_at`, `pending_index_count == 1`, pending 작업 1개 → 다시 `run_once() == "done"` → `indexed_at == updated_at`, 댓글 본문이 chunk 에 있음.
  - **E1** `test_jobs_pile_up_without_worker_and_catch_up` : 워커 없이 `client` 로 글 3개 · 댓글 2개 → pending 3, `pending_index_count == 3` → 스레드에서 `run_forever(stop, poll=0.05)` → `pending_index_count == 0` 이 될 때까지 10초 상한 폴링 → `stop.set()`, 스레드 종료 확인, 모든 작업 `done`.
  - **E2** `test_lease_expires_after_worker_dies` : `multiprocessing.get_context("spawn").Process(target=_claim_and_hang, args=(pg_url,))` — `_claim_and_hang` 은 이 테스트 모듈의 최상위 함수로, embed 가 영원히 멈추는 `Worker(url).run_once()`. 작업이 `running` 이 될 때까지 10초 상한 폴링 → `terminate()` · `join(10)`. 이어서 `FakeClock()` 워커 `run_once() == "idle"` (임대 남음) → `clock.advance(LEASE_SECONDS + 1)` → `run_once() == "done"`, `attempts == 2`, chunk 있음.
  - **E3** `test_late_worker_cannot_apply_after_lease_lost` (Review Focus 4) : 워커 A 가 embed 안에서 멈춘 사이, 가짜 시계를 `LEASE_SECONDS + 1` 앞당긴 워커 B 가 같은 작업을 다시 잡아 `"done"` → A 를 풀어 주면 결과 `"lost"`, chunk 는 B 의 것, 작업 `done`.
- [ ] **Step 2: 실행** — 로컬은 `--collect-only` 로 수집 확인 + 단위 묶음 초록. 실제 실행 결과는 PR full-checks.
- [ ] **Step 3: 커밋** (Claude) — `test: 색인 워커 동시성 · 장애 시나리오 (D · E)`

### 마무리 (Claude Code, 구현 Task 아님)

1. push → `gh pr create --repo Jongeume/ai-board-rag-mcp-agent --base dev --draft --label full-checks`. quick-checks · full-checks 결과를 보고, full-checks 실패는 원인을 보고 새 수정 Task 로 Codex 에게 넘긴다 (단언을 바꿔 통과시키지 않는다).
2. 독립 검증 : opus-critic 또는 새 Codex 스레드 (읽기 전용). 넘기는 것 = Spec 위치 · 이 계획 · 브랜치 · README 실행 방법 · PR 번호. 검증자가 단위 테스트를 직접 돌리고, full-checks 는 `gh run rerun` 또는 빈 커밋으로 직접 한 번 돌려 그 실행 링크로 판정. 기록 `.ai/runs/index-queue/`.
3. 실제 키 스모크 : 로컬 DB 가 없어 생략 (주인 결정 12-14). CI 실행 결과로 대신하고, 실제 키 시연은 v2 마무리 단계에서.
4. 초록이면 `gh pr ready`. merge 는 하지 않는다.

---

## 추가 Task (12-14, 1차 독립 검증 뒤 지휘 결정)

근거 : `.ai/runs/index-queue/verify-opus.md` (중간 1 · 2, 낮음 일부). 설계 변경 아님 — 설계 2.2-4 "색인 대기 글은 결국 다시 처리된다" 를 지키는 수정.

### Task 5: 색인 누락 경쟁 조건 두 가지 · 검증 낮음 항목

**Files:** Modify `app/repo.py` (`add_comment`), `app/rag/worker.py` (`_apply`), `app/rag/retry.py`, `README.md` (121줄 "색인은 스냅샷이라…" 문장만), `tests/test_worker.py` (subprocess 테스트 마커), `tests/test_retry.py`, `tests/test_worker_concurrency.py`, `tests/test_index_jobs.py`

- **updated_at 단조 증가** : `add_comment` 의 갱신을 `UPDATE posts SET updated_at = GREATEST(now(), updated_at + interval '1 microsecond') WHERE id = %s` 로. (같은 글 행 잠금이 갱신을 줄 세우므로 커밋 순서대로 커진다.)
- **반영 뒤 다시 등록** : `_apply` 의 반영 트랜잭션 끝(`"done"` · `"stale"` 둘 다, 작업 `done` 으로 바꾼 뒤 · 커밋 전)에서 `SELECT updated_at > indexed_at OR indexed_at IS NULL` 이 참이면 `jobs.enqueue(conn, post_id)`. (posts 행을 이미 UPDATE 로 잠갔거나, stale 이면 `SELECT … FOR UPDATE` 로 잠근 뒤 읽는다 — 커밋 전 댓글 트랜잭션이 있으면 그 커밋을 기다려 최신 updated_at 을 본다.) 반환값 · Interfaces 는 Task 3 그대로.
- **오류 분류** : `httpx` 가 설치돼 있으면 `httpx.TimeoutException` · `httpx.TransportError` 도 일시 오류 (`google-genai` 가 `GOOGLE_GENAI_HTTP_CLIENT` 로 httpx 를 쓸 수 있음).
- **README 121줄** : "색인은 스냅샷이라 글과 댓글 변경 시 재생성이 필요하다. 이후에는 바뀐 글만 다시 색인하고," → "글 · 댓글을 저장하면 색인 작업이 등록되고 워커가 바뀐 글만 다시 색인한다. 이후에는" 로 (뒤 문장 그대로).
- **마커** : `tests/test_worker.py::test_worker_script_reports_unreachable_db` 에 `@pytest.mark.integration` (저장소 규칙 : subprocess 는 integration, `pytest.ini`).

- [ ] **Step 1: 테스트** (DB 테스트는 integration)
  - `test_comment_updated_at_is_monotonic` (`tests/test_index_jobs.py`) : 글의 `updated_at` 을 SQL 로 `now() + interval '1 hour'` 로 바꾼 뒤 `repo.add_comment` → 새 `updated_at` > 바꾼 값.
  - `test_uncommitted_comment_during_claim_is_reindexed` (`tests/test_worker_concurrency.py`) : 색인 완료 + pending 작업 1개 상태에서, 별도 연결 C 로 `repo.add_comment(conn_c, post_id, …, commit=False)` (커밋 안 함, 작업 등록은 기존 pending 과 충돌해 아무것도 안 함). 스레드로 워커 `run_once` — embed 가 `entered.set()` 뒤 바로 결과를 돌려줌. `entered` 를 기다린 뒤 C 커밋 → 워커 join(10) → 결과 `"done"`, 그 글 `updated_at > indexed_at`, pending 작업 1개 (다시 등록됨) → `run_once() == "done"` → `indexed_at == updated_at`, `pending_index_count == 0`.
  - `test_claim_skips_row_locked_by_another_transaction` (`tests/test_worker_concurrency.py`) : pending 작업 1개, 별도 연결이 `SELECT … FROM index_jobs WHERE id = %s FOR UPDATE` 로 잠근 채 → 스레드로 워커 `run_once` → 5초 안에 `"idle"` 로 끝남 (SKIP LOCKED 가 없으면 잠금을 기다려 멈춤). 잠금 풀고 → `run_once() == "done"`.
  - `test_failed_after_enqueue_rolls_back_job` (`tests/test_index_jobs.py`) : `jobs.enqueue` 를 "원래 함수 호출 뒤 예외" 로 감싸 `POST /api/posts` → 500, `posts` · `index_jobs` 0행 (작업 등록이 실제로 실행된 뒤의 실패도 롤백).
  - `test_httpx_errors_are_transient` (`tests/test_retry.py`, 단위) : `httpx.ReadTimeout("x")` · `httpx.ConnectError("x")` → `transient is True`.
- [ ] **Step 2: 구현** — 위대로.
- [ ] **Step 3: 통과 확인** — `.venv/Scripts/python -m ruff check . && .venv/Scripts/python -m pytest -q -p no:cacheprovider -m "not integration"` 통과, 새 DB 테스트 `--collect-only -m integration` 에 나옴. 통합 결과는 PR full-checks.
- [ ] **Step 4: 커밋** (Claude) — `fix: 커밋 전 댓글 · 거꾸로 가는 updated_at 으로 색인이 빠지는 경쟁 조건, SKIP LOCKED 테스트`

---

## 추가 Task (12-14, 주인 결정)

근거 : 결정문 `.ai/runs/index-queue/fix-1/decision.md`, 설계 1.3 · 2.2-3 · 2.3 C · F 의 "주인 결정 12-14" 줄.

### Task 6: 색인 실패 글 따로 세기 · 서버 재시도 지연 상한 300초

> 실패 글 정의와 build_index 출력 문구는 Task 7 · Task 8 로 대체되었다 (최종 정의 : 색인 대기 글 중 대기 · 실행 중 작업이 없고 `failed` 작업이 하나라도 있는 글).

**Files:** Modify `app/rag/jobs.py`, `app/mcp/tools.py` (`detect_duplicate`), `app/agent/compose.py` (`_duplicate_parts` · 결과에 `failed_index_count` 전달만 — 이 Task 에 한해 허용), `static/js/new.js` (표시 한 줄 — 이 Task 에 한해 허용), `app/rag/retry.py`, `scripts/build_index.py` (출력에 실패 수), `README.md` (실행 절의 "아직 색인 중" 설명 옆에 "색인 실패" 한 줄)
Tests: `tests/test_retry.py`, `tests/test_index_jobs.py`, `tests/test_mcp_tools.py`, `tests/test_agent_compose.py` (결과 키 집합에 `failed_index_count` 추가만), `tests/test_new_check.js`, `tests/test_worker.py`

**Interfaces:**
- "실패 글" 정의 : 글의 최신 작업(`index_jobs` 에서 그 글의 `id` 최대 행)이 `status = 'failed'`.
- `jobs.pending_index_count(conn) -> int` — 색인 대기 글(`indexed_at IS NULL OR updated_at > indexed_at`) 중 최신 작업이 `failed` 가 **아닌** 글 수 (작업이 없는 글 포함).
- `jobs.failed_index_count(conn) -> int` — 색인 대기 글 중 최신 작업이 `failed` 인 글 수.
- `detect_duplicate` 반환에 `"failed_index_count": int` 추가 (`hits` 없을 때 포함). compose 의 check_draft · duplicate_check 결과에 `failed_index_count` (detect_duplicate 결과가 없으면 `None`, `pending_index_count` 와 같은 규칙).
- 화면 (`static/js/new.js`) : `result.failed_index_count > 0` 이면 중복 줄 끝에 ` · 색인 실패 ${N}개` (색인 중 표시 뒤).
- `retry.MAX_SERVER_DELAY = 300.0`; `server_retry_delay` 가 돌려주는 값은 `min(값, MAX_SERVER_DELAY)`. 기다림은 워커가 잠드는 것이 아니라 `next_run_at` 재예약이므로 임대(`LEASE_SECONDS = 300`)와 무관 — `Worker` 는 바꾸지 않는다.
- `build_index.py` 출력 : `"색인 작업 {n}개 등록 (게시글 {total}개, 색인 대기 {pending}개, 색인 실패 {failed}개). scripts/worker.py 로 처리하세요"` — 단, 작업 등록 뒤 계산하므로 다시 등록된 실패 글은 대기로 센다.

- [ ] **Step 1: 테스트**
  - 단위 `test_server_retry_delay_is_capped` (`tests/test_retry.py`) : RetryInfo `"3600s"` → `300.0`; `Retry-After: 900` → `300.0`; `"17s"` → `17.0`; `next_step` 에 `retry_after=3600` 이 아닌 잘린 값이 쓰임.
  - 통합 `test_failed_post_counts_as_failed_not_pending` (`tests/test_index_jobs.py`) : 색인된 상태에서 새 글 1개 → 작업을 워커로 `failed` 로 만듦 (`Worker(pg_url, embed=embeddings.embed_texts)`, 키 없음) → `pending_index_count == 0`, `failed_index_count == 1` → 그 글에 댓글 → `pending == 1`, `failed == 0` → `fakes.drain` → 둘 다 0.
  - 통합 `test_detect_duplicate_reports_failed_index_count` (`tests/test_mcp_tools.py`) : 위와 같은 상태에서 결과 `pending_index_count == 0`, `failed_index_count == 1`. 기존 `pending_index_count` 단언 테스트들은 그대로 두고 결과 키 집합 단언에만 키 추가.
  - 통합 `test_ai_check_shows_failed_index_count` (`tests/test_index_jobs.py`) : F3 과 같은 준비로 실패 글 1개 상태에서 "AI로 점검" → `result["failed_index_count"] == 1`, `result["pending_index_count"] == 0`.
  - 통합 `test_server_delay_over_lease_reschedules_without_sleep` (`tests/test_worker.py`) : RetryInfo `"3600s"` 429 → `run_once() == "retry"`, `next_run_at == clock() + 300s`, `locked_until IS NULL`, `status == 'pending'`, 주입한 `sleep` 이 한 번도 불리지 않음.
  - node (`tests/test_new_check.js`) : `failed_index_count` 2 · 0 · null 각각 — 2 일 때만 ` · 색인 실패 2개` 가 줄 끝에, pending 3 과 함께면 `· 아직 색인 중인 글 3개 · 색인 실패 2개`.
- [ ] **Step 2: 구현** — 위대로.
- [ ] **Step 3: 통과 확인** — `.venv/Scripts/python -m ruff check . && .venv/Scripts/python -m pytest -q -p no:cacheprovider -m "not integration"` 와 `node --test tests/test_new_check.js` 통과, 새 DB 테스트 `--collect-only -m integration` 에 나옴. 통합 결과는 PR full-checks.
- [ ] **Step 4: 커밋** (Claude) — `feat: 색인 실패 글을 따로 세어 "색인 실패 N개" 표시, 서버 재시도 지연 상한 300초 (주인 결정 12-14)`

### Task 7: 실패 글 정의를 "살아 있는 작업 없음"으로 좁힘 (fix-1 검증 중간)

근거 : `.ai/runs/index-queue/fix-1/verify-opus.md`. 재시도는 같은 작업 행을 pending 으로 되돌리므로 "id 최대 = failed" 만으로는 살아 있는 작업이 있는 글도 실패로 센다.

**Files:** Modify `app/rag/jobs.py` (`index_counts`), `scripts/build_index.py`, `README.md` (Task 6 에서 넣은 "색인 실패" 줄), Tests `tests/test_index_jobs.py`, `tests/test_agent_compose.py` (단언 추가만), `tests/test_retry.py`, `tests/test_worker.py` (build_index 출력)

- 실패 글 : 색인 대기 글(`indexed_at IS NULL OR updated_at > indexed_at`) 중 **`pending` · `running` 작업이 하나도 없고** 최신 작업(id 최대)이 `failed` 인 글. 그 밖의 색인 대기 글은 모두 pending 으로 센다 (작업 없는 글 포함). 반환 모양 그대로.
- `build_index.py` : 실패 수는 `enqueue_all` **전에** 센 값으로 출력 — `"색인 작업 {n}개 등록 (게시글 {total}개, 색인 대기 {pending}개, 다시 등록한 색인 실패 {failed}개). scripts/worker.py 로 처리하세요"` (pending 은 등록 뒤 값).
- README 줄 : "글을 다시 저장하거나 댓글을 달면" → "댓글을 달거나 `scripts/build_index.py` 를 다시 실행하면" (글 수정 기능은 없음).

- [ ] **Step 1: 테스트** (DB 테스트는 integration)
  - `test_failed_with_live_job_counts_as_pending` : 같은 글에 SQL 로 작업 두 행 — id 작은 쪽 `pending` (next_run_at 미래), id 큰 쪽 `failed` → `index_counts == (1, 0)`. 작은 쪽을 `running` 으로 바꿔도 `(1, 0)`.
  - `test_index_counts_edge_cases` : 작업이 하나도 없는 미색인 글(SQL 로 작업 삭제) → pending 으로 셈; 색인된 글(`indexed_at = updated_at`)에 failed 작업만 있음 → 어느 쪽에도 안 셈; 옛 색인이 있고 그 뒤 댓글로 낡았으며 최신 작업이 failed · 살아 있는 작업 없음 → failed 로 셈; 최신 작업이 `done` (+ `last_error` "새 작업으로 넘김: …") 이고 살아 있는 작업 없는 낡은 글 → pending 으로 셈.
  - `test_build_index_reports_failed_before_requeue` (`tests/test_worker.py`) : 실패 글 1개 상태에서 `build_index.main(["--db", pg_url])` 출력에 `"다시 등록한 색인 실패 1개"`, 그 뒤 `index_counts` 의 failed == 0.
  - `tests/test_agent_compose.py` : 중복 점검 결과가 없을 때 `state["result"]["failed_index_count"] is None` 단언 추가 (pending 단언 옆).
  - `tests/test_retry.py` 단위 : `"300s"` → 300.0, `"300.5s"` → 300.0, `Retry-After: 299` → 299.0.
- [ ] **Step 2: 구현** — 위대로.
- [ ] **Step 3: 통과 확인** — Task 6 Step 3 과 같음.
- [ ] **Step 4: 커밋** (Claude) — `fix: 살아 있는 작업이 있는 글은 색인 실패로 세지 않음, build_index 는 다시 등록한 실패 수를 출력`

### Task 8: 실패 정의를 id 순서와 무관하게 (fix-1 2차 검증 중간)

근거 : `.ai/runs/index-queue/fix-1/verify-opus-2.md`. Task 7 의 `test_index_counts_edge_cases` 마지막 블록(최신 done "새 작업으로 넘김" → pending)은 지휘 실수로 틀린 정답이었다 — 이 Task 에서 고친다.

**Files:** Modify `app/rag/jobs.py` (`index_counts`), `README.md` (색인 실패 줄), `docs/superpowers/specs/2026-12-14-v2-design.md` (1.3 "구현 정리" 줄 — Claude 가 고침), Tests `tests/test_index_jobs.py`, `tests/test_worker.py` (marker), `tests/test_worker_concurrency.py`

- 실패 글 : 색인 대기 글 중 **`pending` · `running` 작업이 없고, `failed` 작업이 하나라도 있는** 글 (id 순서를 보지 않는다). 나머지 색인 대기 글은 pending (작업이 없는 글 포함 — `build_index.py` 로 다시 등록).
- `test_index_counts_edge_cases` 의 "최신 done '새 작업으로 넘김' + 앞 작업 failed · 살아 있는 작업 없음" 단언은 `(0, 1)` 로 고친다. 다른 블록은 그대로.
- MagicMock 만 쓰는 `test_build_index_output_uses_counts_on_both_sides_of_enqueue` 의 integration marker 를 뺀다 (DB 없음 → 단위).

- [ ] **Step 1: 테스트**
  - `test_retry_and_yield_then_failure_counts_as_failed` (`tests/test_worker_concurrency.py`, integration) : 반례 재현 — 낡은 글 P, 워커 X 가 작업 A 를 잡고 embed 안에서 멈춤 → 댓글로 작업 B pending → 워커 Y 가 B 를 잡고 embed 안에서 멈춤 → X 의 embed 가 429 (RetryInfo 없음) → X 결과 `"retry"` (A pending) → Y 의 embed 가 429 → Y 결과 `"yielded"` (B done) → 가짜 시계로 A 를 영구 오류(ClientError 400)로 처리 → `"failed"`. 이때 `index_counts == (0, 1)`. 이어서 댓글 → `(1, 0)`. 모든 기다림 10초 상한.
  - `test_index_counts_edge_cases` 마지막 블록 `(0, 1)` 로 교정.
- [ ] **Step 2: 구현** — 위대로.
- [ ] **Step 3: 통과 확인** — Task 6 Step 3 과 같음.
- [ ] **Step 4: 커밋** (Claude) — `fix: 색인 실패 판정을 작업 id 순서와 무관하게 (살아 있는 작업 없음 + 실패 작업 있음)`
