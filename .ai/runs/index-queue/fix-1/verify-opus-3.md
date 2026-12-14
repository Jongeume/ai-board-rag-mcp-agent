# fix-1 독립 검증 3차 (opus-critic 새 맥락, 읽기 전용) · 2026-12-14

- 대상 : 3d62c14..4be3206 (Task 6 · 7 · 8)
- 직접 실행 : ruff 통과 · pytest -m "not integration" 145 passed, 290 deselected · node 9 pass
- full-checks 재실행 : run 49271404456 시도 2, headSha 4be3206, `435 passed in 68.08s`, skip 0
  https://github.com/Jongeume/ai-board-rag-mcp-agent/actions/runs/49271404456/attempts/2
- 판정 : merge 가능 — 높음 · 중간 없음

## 결정문 대조
- (1) 실패 글 분리 · detect_duplicate · Agent · 화면 · 댓글로 복귀 : 됨. 정의는 결정문 원문 "최신 작업이 failed" 와 의도적으로 다름 (재시도 · 넘김 반례에서 원문 정의는 틀림), test_retry_and_yield_then_failure_counts_as_failed 가 실제 워커 둘로 재현.
- "다시 저장" : 글 수정 기능이 없어 댓글 또는 build_index.py 재실행 — 설계 1.3 에 적었으나 주인 확인 기록 없음 (애매함).
- (2) 300초 상한 · 재예약 (sleep 없음, locked_until NULL) : 됨.
- (3) 재시도 5번 = 시도 6번, 설계 2.3 C 일치 : 됨.

## 낮음 (처리)
- 설계 1.3 본문과 하위 줄 정의 충돌 → 본문을 "정의는 아래 구현 정리 줄" 로 고침 (Claude, 문서)
- 계획 Task 6 Interfaces 가 옛 정의 → Task 7 · 8 로 대체됐다는 표시 (Claude, 문서)
- README : build_index.py 재실행 = 전체 재색인 비용 한 줄 (Claude, 문서)
- 예전 failed 뒤 done 으로 색인된 뒤 살아 있는 작업 없이 낡은 글 → 실패로 셀 수 있으나 정상 경로로는 생기지 않음 (추론) — 남김
