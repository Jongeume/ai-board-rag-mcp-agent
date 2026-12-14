# 실제 Gemini 스모크 — chore/v2-finish (Claude Code 기록, 판정 근거 아님)

- 워크플로 : `.github/workflows/smoke.yml` (PR #8 라벨 `real-smoke`), headSha `325bde0`
- 실행 : https://github.com/Jongeume/ai-board-rag-mcp-agent/actions/runs/49309610417 (시도 1 · 2 모두 success)
- 키 : 저장소 시크릿 `GEMINI_API_KEY` (값은 출력 · 기록하지 않음). 두 시도 모두 "Check logs for the API key" 단계 통과 (로그에 키 없음)
- 색인 : seed 30개 → `build_index.py` → `worker.py --drain` → `Indexed posts: 30, failed index jobs: 0` (두 시도 모두)
- 모델 : 기본값 (`gemini-3.1-flash-lite`, 임베딩 `gemini-embedding-001`)

## 요청별 결과

| 시도 | 요청 | 분류 출처 | 사용 tool (출처) | 반복 | 빈 칸 | 실패 · 오류 |
|---|---|---|---|---|---|---|
| 1 | check_draft | mode | detect_duplicate · suggest_tags · get_post ×2 (모두 llm) | 2 | 0 | 다시 선택 중 `503 UNAVAILABLE` 1번 (칸은 이미 다 채움) |
| 1 | rag_qa | llm | rag_ask (llm) | 1 | 0 | 없음 |
| 1 | thread_summary | llm | get_post 성공 · summarize_thread 실패 (`503`) → 같은 호출 다시 → 차단 | 2 | 1 (글 · 요약 (요약)) | `503 UNAVAILABLE` (Gemini 과부하) |
| 2 | check_draft | mode | detect_duplicate (llm) | 1 | 3 (관련 글 상세 #1 · #15, 추천 태그) | tool 선택 `504 DEADLINE_EXCEEDED`, 다시 알림 뒤 `503 UNAVAILABLE` |
| 2 | rag_qa | llm | rag_ask (llm) | 1 | 0 | 없음 |
| 2 | thread_summary | rules (분류 LLM `503`) | get_post 성공 · summarize_thread 실패 (`503`) → 같은 호출 다시 → 차단 | 2 | 1 (글 · 요약 (요약)) | `503 UNAVAILABLE` |

- 6 실행 모두 반복 8회 안에서 끝남 (최대 2). 빈 칸으로 끝난 실행 : 시도 1 에서 1개, 시도 2 에서 2개. 모두 Gemini 503 · 504 (과부하) 가 원인이고, 빈 칸은 "확인하지 못함" 으로 보고됐다 (D4).
- **thought signature 오류 없음** — 두 시도의 세 로그 파일 어디에도 `signature` 문자열이 없다. 빈 칸 알림 · tool 결과 뒤 다시 선택이 실제 Gemini 에서 받아들여졌다 (시도 1 check_draft 에서 알림 뒤 get_post 2번 선택).
- `error` (요청 예외) 0 건. fallback 출처 0 건 (모델은 만들어졌고, 시도 0회인 실패가 없었음).

## 관찰 (결함 아님, 설계대로)

- 일시 오류(503)로 실패한 `summarize_thread` 를 LLM 이 같은 인자로 다시 부르면 같은 호출 차단에 걸려 그 칸이 "더 시도할 수 없음" 이 된다. 설계 1.3 의 "같은 호출 차단 → 채울 수 없는 칸" 그대로이지만, Gemini 과부하 때는 다시 시도하면 채울 수 있었을 칸이다. → overview 남은 한계 표에 적음.
- Agent 의 LLM 호출(분류 · 선택 · 요약)에는 워커 같은 재시도 · 백오프가 없다. → 같은 표.
