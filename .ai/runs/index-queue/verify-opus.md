# 색인 작업 대기열 — 독립 검증 1차 (opus-critic, 읽기 전용) · 2026-12-14

- 대상 : feat/index-queue 506ccfe..81f7c20, PR #7
- 검증자가 직접 실행
  - ruff → All checks passed, 종료 0
  - pytest -m "not integration" → 138 passed, 276 deselected
  - node --test tests/test_new_check.js → 5 pass
  - collect-only : 414개, A~F 26개 모두 integration
  - full-checks 재실행 (gh run rerun 49259868852, 시도 2, headSha 81f7c20) → success, `414 passed in 31.70s`
    https://github.com/Jongeume/ai-board-rag-mcp-agent/actions/runs/49259868852/attempts/2
- 판정 : merge 가능, 단 중간 2건은 결정 필요

## 발견 (요약)

- 중간 1 : `ON CONFLICT DO NOTHING` 이 pending 행을 잠그지 않음 → 커밋 전 댓글 트랜잭션과 워커 잡기가 겹치면 `updated_at > indexed_at` 인데 pending 작업이 없는 글이 남음 (설계 2.2-4 · D "다시 처리" 보장 깨짐). 추론, 재현 안 함.
- 중간 2 : `updated_at = now()` 는 트랜잭션 시작 시각 → 먼저 시작해 늦게 커밋한 댓글이 updated_at 을 과거로 되돌림 → 다음 색인이 "stale" 로 끝나 그 댓글이 영구히 빠짐. 추론, 재현 안 함.
- 중간 3 : 재시도 횟수 해석 (2.2-3 "최대 5회 (2·4·8·16·32초)" vs 2.3 C "5번 모두 실패"). 구현은 재시도 5번 = 시도 6번. 사용자 확인 필요.
- 낮음 : B1 테스트가 작업 등록 전 실패만 봄 · D1 이 SKIP LOCKED 를 실제로 거치지 않음 · failed 글도 "색인 중" 으로 셈 · httpx(비 httpx2) 예외 분류 · 서버 지연 값 상한 없음 · run_forever 는 psycopg.Error 만 잡음 · subprocess 테스트 마커 · README 121줄 옛 문장 · test_db.py 수정은 계획 목록 밖(필요한 변경, 뜻 유지)

## A~F 대응표

| 시나리오 | 테스트 |
|---|---|
| A | test_create_post_registers_one_job · test_comment_after_done_registers_new_job · test_saved_post_is_indexed_by_one_worker_run · test_ai_check_finds_freshly_indexed_post_as_duplicate · test_comment_replaces_chunks |
| B | test_failed_post_save_leaves_no_job (약함) · test_failed_job_registration_rolls_back_post |
| C | test_retries_429_twice_then_succeeds · test_server_retry_delay_wins · test_gives_up_after_five_retries · test_missing_key_fails_without_retry · test_failure_while_replacing_keeps_previous_chunks |
| D | test_two_workers_take_a_job_once (SKIP LOCKED 미경유) · test_two_workers_drain_many_jobs_without_duplicates · test_web_write_succeeds_while_worker_applies · test_comment_during_embedding_is_reindexed |
| E | test_jobs_pile_up_without_worker_and_catch_up · test_lease_expires_after_worker_dies · test_late_worker_cannot_apply_after_lease_lost |
| F | test_pending_index_count_counts_unindexed_and_stale_posts · test_detect_duplicate_reports_real_pending_count · test_ai_check_shows_pending_index_count · node test_new_check.js |

## 확인하지 못한 범위

- 중간 1 · 2 실제 재현 (로컬 DB 없음) · 실제 Gemini 오류 모양 · 실제 브라우저 흐름 · 다중 호스트 시계 어긋남

## 지휘 결정 (Claude Code)

- 중간 1 · 2 · 낮음(D1 SKIP LOCKED, httpx 분류, README 121줄, subprocess 마커, B 보강) → 계획 Task 5 로 Codex 수정. 설계 변경 아님 (설계 2.2-4 보장을 지키는 수정).
- 중간 3 · failed 글 표시 · 서버 지연 상한 → 주인 확인 항목으로 보고.
