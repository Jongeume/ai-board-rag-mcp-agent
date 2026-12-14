# feat/pgvector 독립 검증 (opus-critic, 읽기 전용)

- 대상 : 브랜치 feat/pgvector `b97d00e`, 기준 `64ff453` (fe1904a..b97d00e)
- 근거 : 원본 문서(2차 설계 0장 D6 · 2.1 · 2.3 G · 3장, 과제요구사항 7절, 분류 노트 20행, 계획 Global Constraints)와 직접 읽은 코드, 직접 실행한 결과만 썼다.
- 하네스 기록(.ai/runs/pgvector-impl/, .ai/runs/pgvector/smoke.md)과 커밋 메시지는 근거로 쓰지 않았다.

## 최종 판정

**merge 가능 (→ dev). 승인된 범위를 어긴 곳은 찾지 못했다.**
- 높음 : 없음
- 중간 3건은 merge 를 막지 않지만, 사용자가 받아들일지 정해야 한다 (아래 표)
- GitHub 에서 full-checks 가 실제로 돈 적은 한 번도 없다 (미검증)

## 1. 실행한 명령과 결과

| # | 명령 | 기대 | 실제 |
|---|---|---|---|
| 1 | `.venv/Scripts/python -m pytest -q -p no:cacheprovider` (board-pg 컨테이너 켜짐) | 전부 통과 | **333 passed** (119.8s) |
| 2 | `TEST_DATABASE_URL=…127.0.0.1:1/x DATABASE_URL=…127.0.0.1:1/x pytest -q -m "not integration"` | DB 없이 통과 | **98 passed, 235 deselected** |
| 3 | `pytest -q -m "not integration"` (DB 켜짐) | 2번과 같은 수 | 98 passed, 235 deselected |
| 4 | `DATABASE_URL=…127.0.0.1:1/x pytest -q` (CI 처럼 `board` DB 없는 상태 흉내) | 전부 통과 | **333 passed** (시간이 길었던 건 이 PC 의 import 지연이고, 원인은 아래 참고) |
| 5 | 4번을 돌리는 동안 다른 프로세스에서 `pytest tests/test_store.py tests/test_vector_regression.py tests/test_db.py tests/test_seed.py tests/test_rag_ask.py` 를 함께 실행 (같은 board_test) | 서로 간섭 없음 | **60 passed**, 그리고 4번도 333 passed. 끝난 뒤 `t_%` 스키마 **0개** 남음 |
| 6 | `.venv/Scripts/python -m ruff check .` · `ruff --version` | 통과 · 0.17.7 | All checks passed · 0.17.7 |
| 7 | `node --test tests/test_new_check.js` (node v22.16.0) | 2 pass | tests 2 · pass 2 · fail 0 |
| 8 | 저장소 밖 임시 파일 `@pytest.mark.bogus` 를 `-c pytest.ini` 로 실행 | 수집 오류 | `'bogus' not found in markers` 수집 오류 (--strict-markers 동작함) |
| 9 | `yaml.safe_load` 로 workflow 2개 파싱 | 파싱됨 | full-checks : pull_request · push · workflow_dispatch / quick-checks : pull_request |
| 10 | `git diff --stat 64ff453..HEAD -- app/agent tests/test_agent_*.py docs/impl` | 비어 있음 | 비어 있음 (Agent · docs/impl 수정 없음) |
| 11 | `git ls-tree origin/main -- .github`, `gh repo view`, `gh run list` | — | 기본 브랜치 = main, **main 에 workflow 파일이 없음**, full-checks 실행 기록 0건 |
| 12 | 임시 스키마에서 동작 확인 스크립트 실행 (scratchpad/probe.py, 저장소 밖) | — | 아래 2절의 반례 1 · 2 · 4 · 5 · 6 |

- 4번이 오래 걸린 원인 : `scripts/seed.py --help` 하나에 29s 가 걸렸다. `python -X importtime -c "import app.db"` 를 보면 `app` 패키지 import 에 23.7s, 그중 `google.genai` 가 13.4s 다. 연결 거부 자체는 2.4s 다. 코드 결함이 아니라 이 PC 의 환경 문제로 본다.

## 2. 요구사항별 판정

| 항목 | 판정 | 근거 |
|---|---|---|
| D6 : 게시판과 chunks 를 PostgreSQL 하나로 | 충족 | `app/db.py:73-134`, `app/rag/store.py:68-95` 가 같은 URL 을 쓴다. `rg chroma` 결과 app · scripts · tests · requirements 에 없음 (README 3 · 69행 소개 문장에만 남음) |
| 2.1 posts.updated_at TIMESTAMPTZ NOT NULL · indexed_at | 충족 | `app/db.py:78-86` |
| 2.1 comments · tags · post_tags | 충족 | `app/db.py:87-108` |
| 2.1 chunks (FK ON DELETE CASCADE, vector(768), embed_model, UNIQUE(post_id, chunk_index)) | 충족 | `app/db.py:109-119` |
| 2.1 HNSW vector_cosine_ops | 충족 | `app/db.py:120` |
| 2.1 index_jobs + 같은 글 pending 하나 | 충족 | `app/db.py:121-133`. `test_index_jobs_allows_one_pending_per_post` 통과 |
| 점수 1 - (embedding <=> q) | 충족 | `app/rag/store.py:15-24` |
| 글마다 가장 가까운 chunk 하나 (DISTINCT ON) | **부분 충족** | 후보 k*4 개 안에서만 지켜진다 (`store.py:16-25`). 반례 1 참고. 계획 Review Focus 1 이 알고 받아들인 한계다 |
| HNSW 를 실제로 쓸 수 있는 SQL 모양 | 충족 (seqscan 을 끈 경우) | `test_hnsw_matches_exact_search_on_seed30` 가 EXPLAIN 에서 `Index Scan using chunks_embedding_hnsw` 를 단언하고 통과. ef_search 는 같은 트랜잭션 안에서 설정 (`store.py:126`) |
| 문턱 0.67 · 0.85/0.70 그대로 | 충족 | `app/__init__.py:15-24`, `test_rag_ask` · `test_mcp_tools` 의 문턱 단언값 바뀌지 않음 (diff 로 확인) |
| 색인 없음 / 빈 색인 / 불일치 판정 | 충족 (계획대로) | `store.py:103-123`. 반례 4 · 5 는 범위 밖 동작 |
| embed_model 불일치 감지와 전체 재색인 안내 | 충족 | `store.py:121`, `scripts/build_index.py:32-35`, G2 통과 |
| build_index.py 동기 색인 (작업 대기열 만들지 않음) | 충족 | G3 가 `index_jobs` 0행을 단언, 통과 |
| G1 30개 규모 HNSW = 정확 검색 | 충족 | `tests/test_vector_regression.py:30-65` 통과 |
| G2 모델 불일치 | 충족 | `test_vector_regression.py:68-90` |
| G3 seed 30 초기 적재 | 충족 | `test_vector_regression.py:93-108` |
| G4 기존 RAG 테스트 결과 동일 | 충족 (가짜 임베딩 기준) | `test_store` 의 순위 · 문턱 테스트와 `test_rag_ask` · `test_mcp_tools` 단언값이 diff 에서 바뀌지 않음. 실제 Gemini 로는 **미검증** |
| 트랜잭션 · 롤백 | 충족 | `store.py:91-92`, `test_build_index_rolls_back_failed_insert` · `test_failure_during_load_rolls_back` 통과 |
| 동시 시작 | 충족 | `app/db.py:147-150` advisory lock, `test_concurrent_create_app_initializes_once` 통과 |
| 테스트마다 스키마로 격리 · 정리 | 충족 | `tests/conftest.py:73-90`. 실행 5 에서 두 프로세스를 동시에 돌려도 통과했고, 남은 스키마 0개 |
| DB 가 필요한 테스트 integration 자동 표시 | 충족 | `tests/conftest.py:98-103`. 실행 2 (DB 없음) 98 passed |
| --strict-markers | 충족 | `pytest.ini:4`, 실행 8 |
| test_app_settings_defaults_and_relative_paths 의 단위/통합 표시 | 충족 | `pg_url` (외부 자원)을 쓰므로 분류 노트 정의상 통합. `tests/test_rag_ask.py:242-243` |
| CI dev→main 전체 job (pgvector 서비스, 통합 전부) | 충족 (YAML 만 확인) / GitHub 실행은 **미검증** | `.github/workflows/full-checks.yml`. `-m` 없음, 서비스 이미지 0.8.1-pg17, 헬스 체크 있음 |
| quick-checks 는 DB 없이 초록 | 충족 (로컬 흉내) | 실행 2 |
| ruff · node 버전 고정 | 충족 | `quick-checks.yml` `ruff==0.17.7` · `'22'`, full-checks 도 같음 |
| workflow_dispatch | 형식은 충족, **쓸 수 없음** | 문제 M1 |
| 비밀번호 노출 | 대체로 충족 | `app/db.py:29-48` 로 가림, 스크립트 테스트가 URL 이 출력되지 않음을 단언. 예외는 문제 L2 |
| app/agent/* · tests/test_agent_*.py 수정 없이 통과 | 충족 | 실행 10, 실행 1 |
| 임시 이름 결정 (URL 을 담음, postgresql:// 가 아니면 IndexMissingError, 주석) | 충족 | `app/mcp/registry.py:24`, `app/rag/store.py:104-106` |
| README 실행 절만 수정, docs/impl 그대로 | 충족 | diff 범위 확인. 다만 L3 |
| psycopg[binary]==3.3.10 · pgvector==0.5.1 · chromadb 제거 | 충족 | `requirements.txt` (로컬 .venv 에는 chromadb 1.5.9 가 아직 설치돼 있지만 import 하는 곳 없음) |

## 3. 발견한 문제

### 높음
- 없음

### 중간

**M1. full-checks 는 merge 전에 GitHub 에서 돌려 볼 방법이 없다.**
- 사실 : 기본 브랜치는 `main` 이고, `origin/main` 에 `.github/` 가 없다 (실행 11). GitHub 의 workflow_dispatch 는 workflow 파일이 기본 브랜치에 있어야 실행된다.
- 결과 : 계획 마무리 3단계의 `gh workflow run full-checks.yml --ref feat/pgvector` 는 실패할 것으로 본다 (예상 · 직접 실행하지 않음). 이 브랜치 PR(→ dev)에서는 quick-checks 만 돈다. 서비스 컨테이너 job 은 **dev→main PR 에서 처음** 돈다.
- 할 일 : 이 사실을 받아들이거나, 임시로 `pull_request: branches: [dev]` 처럼 이 PR 에서 한 번 돌릴 방법을 정한다 (사용자 결정).

**M2. 한 글의 chunk 가 후보 k*4 개를 다 차지하면, 문턱을 넘는 다른 글이 결과에서 빠진다.**
- 재현 (probe.py 사례 1) : 글 A 에 질의와 거의 같은 chunk 25개, 글 B 에 점수 0.894 인 chunk 1개를 넣고 `search(url, q, k=5)` 를 부른다.
- 결과 : `[(A, 0.9999)]` 만 나온다. 정확 검색이면 B(0.894, DUP_HIGH 0.85 이상)도 나와야 한다.
- 현실성 : `app/posts.py` 에는 본문 길이 상한이 없다 (초안만 5000자). chunk 크기 500 · 겹침 100 이면 약 8000자를 넘는 글 하나로 k=5 의 후보 20개가 다 찬다.
- Chroma 때와 같은 동작이고, 계획 Review Focus 1 이 알고 받아들인 한계다. 다만 G1 은 seed 데이터에서만 같다는 것을 보이고, 이 경우는 지나가지 않는다.

**M3. build_index 가 임베딩하는 동안 달린 댓글도 "색인됨"으로 표시된다.**
- 재현 (probe.py 사례 2) : `list_posts_full` 뒤, embed 함수 안에서 다른 연결로 `add_comment` 를 한 다음 `build_index` 를 끝낸다.
- 결과 : `indexed_at == updated_at` 가 True 인데, 그 댓글은 chunks 에 0건이다.
- 원인 : `store.py:66` 의 `UPDATE posts SET indexed_at = updated_at` 가 반영 시점의 updated_at 을 쓴다. 설계 2.2-2 는 "기억한 updated_at" 을 쓰라고 한다.
- 계획 Interfaces 가 이 문장 그대로라서 계획 위반은 아니다. 하지만 다음 브랜치의 대기 판정(`updated_at > indexed_at`)과 `pending_index_count` 가 이 값에 기댄다. G3 단언도 지금 동작을 굳힌다.

### 낮음

**L1. DB 가 꺼졌거나 테이블이 없을 때 503 대신 500 / internal_error 가 난다.**
- 재현 (probe.py 사례 4 · 5) : 테이블 없는 스키마 → `psycopg.errors.UndefinedTable`, `127.0.0.1:1` → `psycopg.OperationalError`.
- `app/ai_api.py:47` 와 `app/mcp/registry.py:138` 는 IndexMissing · Mismatch · LLMError 만 잡는다. 그래서 `/api/rag/ask` 는 500 "서버 오류", MCP 는 `internal_error` 가 된다.
- MCP 서버(`context_from_env`)는 `ensure_schema` 를 부르지 않는다. 빈 DB 에서 MCP 만 먼저 띄우면 이렇게 된다.

**L2. `--db` 에 URL 이 아닌 문자열을 주면 비밀번호가 그대로 찍힌다.**
- 재현 : `psycopg.connect("board:secret")` 오류의 첫 줄은 `missing "=" after "board:secret" in connection info string` 이다.
- `scripts/seed.py` · `build_docs.py` · `build_index.py` 가 이 첫 줄을 그대로 출력한다. 잘못 입력했을 때만 생긴다.

**L3. README 안에서 말이 엇갈린다.**
- 3행과 69행은 아직 "SQLite" · "Chroma" 라고 쓴다. 실행 절은 PostgreSQL 이다.
- 범위 제약(실행 절만)을 지킨 결과지만, v2 문서 정리 목록에 넣어야 한다.

**L4. 테스트가 중간에 죽으면 `t_xxx` 스키마가 남는다.**
- 정리는 `finally` 에서만 한다 (`tests/conftest.py:86-89`). 남은 스키마를 치우는 단계는 없다.
- `pg_server` 의 `CREATE EXTENSION` 은 잠금 없이 돈다. 새 DB 에서 pytest 세션 두 개가 동시에 처음 시작하면 경합할 수 있다 (추정 · 재현 안 함).

**L5. 시각 열의 형식이 섞여 있다.**
- `created_at` 은 `TIMESTAMP(0)` (시간대 없음), `updated_at` · `indexed_at` · `index_jobs.*` 는 `TIMESTAMPTZ` 다. 계획 그대로다.
- 두 종류를 비교하는 코드가 생기면 시간대 혼동 위험이 있다.

**L6. 스키마를 고치는 방법이 없다.**
- `ensure_schema` 는 `posts` 가 있으면 아무것도 하지 않는다 (`app/db.py:147-150`).
- 다음 브랜치에서 열 · 인덱스를 추가하면, 이미 있는 DB 에는 반영되지 않는다 (`seed --reset` 이 필요).

## 4. 확인하지 못한 범위
- GitHub Actions 에서 full-checks · quick-checks 를 이 브랜치로 실제 실행한 결과 (M1)
- 실제 Gemini 임베딩으로 1차 Chroma 결과와 순위 · 문턱 판정이 같은지 (G4 의 실제 키 부분). smoke.md 는 읽지 않았고 근거로 쓰지 않았다
- 수천 개 이상 규모에서 seqscan 을 켠 채로 planner 가 HNSW 를 고르는지 (G1 은 seqscan 을 끈 연결에서만 확인)
- pytest-xdist 같은 한 세션 안의 병렬 실행 (설치돼 있지 않음). 확인한 것은 프로세스 두 개를 동시에 돌린 경우뿐
- `feat/agent-goal-loop` 와 합친 상태. 두 브랜치 모두 `tests/test_mcp_tools.py` 를 고쳐서 충돌할 수 있다. 그쪽 테스트는 `replace(ctx, index_path=tmp_path / "missing")` 를 쓰는데, 이건 임시 규칙과 맞는다
- 슈퍼유저가 아닌 DB 사용자에서 `CREATE EXTENSION` 이 되는지
