# fix-1 독립 검증 2차 (opus-critic 새 맥락, 읽기 전용) · 2026-12-14

- 대상 : 3d62c14..fe3a597 (Task 6 · 7)
- 직접 실행 : ruff 통과 · pytest -m "not integration" 145 passed, 289 deselected · node 9 pass
- full-checks 재실행 : run 49269277341 시도 2, headSha fe3a597, `434 passed in 43.32s`
  https://github.com/Jongeume/ai-board-rag-mcp-agent/actions/runs/49269277341/attempts/2
- 판정 : 수정 필요 (중간 1)

## 발견

- 중간 : "최신 작업 = id 최대" 는 재시도가 같은 행을 되살리므로 id 순서가 끝난 순서와 다름. 워커 X·Y, A(id1) running → 댓글로 B(id2) → Y 가 B 를 잡음 → X 429 로 A 재예약 → Y 429 로 B 는 done "새 작업으로 넘김" → A 영구 failed. 결과 A failed · B done · 살아 있는 작업 없음 · 글 낡음인데 index_counts = (1, 0) "색인 중" 에 갇힘. test_index_counts_edge_cases 마지막 블록이 이 상태를 (1, 0) 정답으로 단언 (Task 7 계획의 지휘 실수).
- 낮음 : 작업 없는 낡은 글을 "색인 중"으로 셈 (정상 경로에서는 안 생김) · index_counts 가 index_jobs 전체 DISTINCT ON · MagicMock 만 쓰는 build_index 출력 테스트가 integration 으로 묶임.
- 결정문 (2) · (3) : 됨.

## 지휘 결정

- Task 8 : 실패 정의를 "낡은 글 · 살아 있는(pending/running) 작업 없음 · failed 작업이 하나라도 있음" 으로 (id 순서 무관). 반례 1~6 재현 테스트, 위 단언 교정, MagicMock 테스트 marker 제거, spec 1.3 하위 줄 · README 정리. 작업 없는 낡은 글은 pending 으로 세고 문서에 "build_index.py 로 등록" 한 줄.
