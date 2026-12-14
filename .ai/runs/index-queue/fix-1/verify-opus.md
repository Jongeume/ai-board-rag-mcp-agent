# fix-1 독립 검증 1차 (opus-critic 새 맥락, 읽기 전용) · 2026-12-14

- 대상 : 3d62c14..9f6b898 (Task 6)
- 직접 실행 : ruff 통과 · pytest -m "not integration" 141 passed, 286 deselected · node 9 pass
- full-checks 재실행 : https://github.com/Jongeume/ai-board-rag-mcp-agent/actions/runs/49267331439 시도 2, headSha 9f6b898, `427 passed in 38.86s`
- 판정 : merge 가능 (결정문 1~3 충족), 단 중간 1건

## 발견

- 중간 : `jobs.index_counts` 의 "최신 작업(id 최대) = failed" 정의는 재시도가 같은 행을 pending 으로 되돌리므로, 워커 2대 경쟁에서 id 가 작은 작업이 살아 있는데도 "색인 실패"로 셈. 그 상태에서 댓글은 살아 있는 pending 과 충돌해 새 작업이 안 생겨 "색인 중"으로 돌아가지 않음. 고칠 방향 : "pending · running 작업이 없고 최신 작업이 failed".
- 낮음 : build_index.py 의 "색인 실패 N개" 는 enqueue 뒤에 세어 사실상 항상 0 · index_counts 가 index_jobs 전체 DISTINCT ON (규모상 문제 없음) · 큰 글은 embed 시간이 임대 300초를 넘을 수 있음 (원래 위험) · 테스트 빈틈 (작업 없는 낡은 글, 옛 색인 + 최신 failed, yielded, 낡지 않은 글의 failed, compose 의 failed_index_count None 단언, 300초 경계값) · "다시 저장" 경로가 앱에 없음 (글 수정 기능 없음, 댓글 · build_index 로만 복귀)

## 결정문 대조

- (1) 실패 글 분리 · detect_duplicate · Agent · 화면 표시 · 댓글로 복귀 : 됨 (경쟁 빈틈은 위 중간)
- (2) 300초 상한 · next_run_at 재예약이라 임대와 겹치지 않음 : 됨 (worker.py:123, sleep 은 run_forever idle 폴링에서만)
- (3) 재시도 5번 = 시도 6번, spec 2.3 C 일치 : 됨

## 지휘 결정

- 중간 → 계획 Task 7 로 Codex 수정 (결정문의 "실패" 를 "살아 있는 작업이 없고 최신이 failed" 로 좁힘, 결정 취지 안).
- 낮음 중 build_index 출력(enqueue 전 실패 수) · 테스트 빈틈 · README 에 "다시 저장 = 댓글 또는 build_index" 한 줄 → Task 7 에 포함.
