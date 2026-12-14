# 색인 작업 대기열 — 독립 검증 2차 (opus-critic 새 맥락, 읽기 전용) · 2026-12-14

- 대상 : feat/index-queue HEAD 86b12cd (Task 5), 범위 506ccfe..HEAD
- 검증자가 직접 실행
  - ruff → All checks passed
  - pytest -m "not integration" → 138 passed, 282 deselected
  - node --test tests/test_new_check.js → 5 pass
  - collect-only : 420 (integration 282)
  - full-checks 재실행 (gh run rerun 49262112912, 시도 2, headSha 86b12cd) → success, `420 passed in 45.81s`
    https://github.com/Jongeume/ai-board-rag-mcp-agent/actions/runs/49262112912/attempts/2
- 판정 : merge 가능. 높음 · 중간 없음.

## 1차 지적 대조

- 중간 1 (커밋 전 댓글 · 잡기 겹침) : 해소 — 반영 트랜잭션 끝 posts 행 잠금 재검사 후 다시 등록 (worker.py:97-103). 새 테스트 test_uncommitted_comment_during_claim_is_reindexed 가 경쟁을 타이밍과 무관하게 만든다.
- 중간 2 (updated_at 역행) : 해소 — GREATEST(now(), updated_at + 1µs) (repo.py:83-86). 테스트 test_comment_updated_at_is_monotonic 은 미래 시각으로 흉내 냄 (동시 트랜잭션 재현 아님).
- 중간 3 (재시도 횟수 해석) : 주인 결정 대기.
- SKIP LOCKED 실제 경유 test_claim_skips_row_locked_by_another_transaction · httpx 분류 · README · subprocess 마커 : 해소.
- 잠금 순서 교착 없음 (추론).

## 남은 낮음

- 반복 실패로 failed 가 된 작업에 묶인 댓글은 다음 쓰기 전까지 재처리 안 됨 (설계 C failed 와 같은 결과).
- test_failed_after_enqueue_rolls_back_job 의 enqueue_then_fail 안 assert 는 500 처리기에 삼켜져 드러나지 않음.
- 중간 2 를 겹치는 두 트랜잭션으로 재현하는 테스트 없음.
- store._replace_chunks 가 indexed_at 을 조건 없이 덮어씀 (테스트 전용 경로).
- 1차에서 넘어온 주인 결정 항목 : 재시도 횟수 해석 · failed 글을 색인 대기로 셈 · 서버 지연 값 상한 · run_forever 는 psycopg.Error 만 잡음.

## 확인하지 못한 범위

- 통합 테스트 반복 실행(간헐 실패) · 수정 전 코드에서 새 테스트 실패 여부 · 부하 실측 · 다중 호스트 시계 · 실제 Gemini 오류 모양 · 실제 브라우저 흐름.
