# CI 빠른 묶음 (PR #3, HEAD `2c08ee7`) 독립 검증 — opus-critic

- 검증자 : opus-critic (구현 Codex 와 다른 실행 맥락, 읽기 전용) · 2026-12-14
- 넘긴 것 : 설계 문서 3장 위치 · 테스트 분류 노트 위치 · 작업 제약 · 실행 방법 (구현자 결론은 넘기지 않음)

## 결론

- 판정 : **조건부 통과.** 저장소 변경은 요구사항을 채운다. 단 설계 표의 "필수 검사 : dev" 가 GitHub 설정에 아직 없다 (merge 뒤 추가 예정 단계).
- 단위 144 + 통합 180 = 전체 324. 네트워크 차단 플러그인으로 돌려 외부 호출 시도 0건. 제품 코드 변경 없음. 테스트 diff 는 추가 104줄 · 삭제 0줄 (marker 만).

## 직접 실행한 결과 (Windows, Python 3.13.14, node 22.16.0, GEMINI_API_KEY 비움)

| 명령 | 실제 |
|---|---|
| `pytest --collect-only -q` | 324 collected |
| `pytest -q -m "not integration"` | 144 passed in 7.26s (가장 느린 것 1.22s) |
| `pytest -q -m integration` | 180 passed in 66.88s |
| `pytest -q` | 324 passed in 61.76s |
| 단위 · 통합 묶음 + 소켓 차단 플러그인 | NETWORK ATTEMPTS: [] (둘 다) |
| `ruff check .` (0.17.7) | All checks passed! |
| `ruff check --isolated --select E4,E7,E9,F .` | 2 errors (test_db E702, test_export E731) — per-file-ignores 로 처리됨 |
| `node --test tests/test_new_check.js` | tests 2, pass 2, fail 0 |
| CI 실행 49213986290 | ruff 통과 · 144 passed, 180 deselected · node 2 pass |

## 분류 대조

- 파일 전체 통합 : test_posts_api · test_comments_api · test_seed · test_export · test_store · test_mcp_server · test_agent_graph · test_agent_compose · test_agent_api — 노트와 일치
- 함수별 : test_pages(client 쓰는 4개) · test_summary_api(통합 3, 단위 1 — 병합 #22 로 단위 1개) · test_llm::test_smoke_script_without_key · test_rag_ask(API 9개) · test_mcp_tools(실제 Chroma 쓰는 5개) — 일치
- 단위 묶음 함수 전체를 `client|make_index|indexed_ctx|subprocess` 로 grep → 걸린 것 없음
- 애매 1 : `test_rag_ask::test_app_settings_defaults_and_relative_paths` 는 노트 표 B 를 따라 통합이지만 20행 정의로는 단위. 사용자가 노트 쪽을 정할 일.
- 애매 2 : test_db (실제 SQLite, 단위) vs test_seed (통합(DB)) — 노트 자체의 구분. 빠른 묶음에 해 없음.

## 위험 · 고칠 것

| 심각도 | 내용 |
|---|---|
| 높음 | dev 보호에 required status check `quick-checks` 없음 → 빨간불이어도 merge 가능 (설정 작업) |
| 중간 | `pytest.ini` 에 `--strict-markers` 없음 → marker 오타 시 통합 테스트가 빠른 묶음에 조용히 섞임 |
| 낮음 | `pip install ruff` 버전 미고정 |
| 낮음 | `node-version: lts/*` (CI 26.13.1, 로컬 22.16.0) |
| 낮음 | ruff select 는 기본 규칙과 같음 — "줄였다" 가 아니라 "기본 + 기존 위반 2건 파일별 예외" |

## 확인하지 못한 것

- pip 캐시 복원 hit (실행 1회라 저장만 확인), concurrency 취소 실제 동작, subprocess 자식 프로세스의 네트워크 (빠른 묶음 밖), Linux 에서 통합 묶음 (dev → main 워크플로 몫)
