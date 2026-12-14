# 브라우저 통합 시나리오 재확인 (Claude Code · 2026-12-12 20:58)

- 환경: HEAD 691f093, 별도 DB(scratchpad, seed 30글) + build_index (chunk 35, gemini-embedding-001), 실제 GEMINI 키, Flask :5077, Orca 내장 브라우저
- 입력: 과제 원본 10절 예시 본문, 제목 "문맥 교환 비용 질문"
- 1차 "AI로 점검": 중복 medium 0.848, #1(댓글 2) #15(댓글 1) #7 #21, 새 글 제안, 태그 추천, tool detect_duplicate·suggest_tags·get_post. 답변 작성 LLM 503 → 실패 목록에 기록, 규칙 대체 (개선 제목 = 원 제목)
- 2차 "AI로 점검": LLM 정상, 개선 제목 "프로세스와 스레드의 문맥 교환 비용 차이가 헷갈립니다", 실패 없음
- 제목 적용 · 태그 적용 → 폼 값 확인 → 저장 → /posts/31 에서 제목 · 태그 5개 · 본문 확인
- 마지막 agent 로그:
```json
{"run_id": "8e96623961de4f1794cab1a1d7d99c58", "ts": "2026-12-12T20:58:34", "node": "compose", "kind": "final", "intent": "check_draft", "route_source": "mode", "tools_used": ["detect_duplicate", "suggest_tags", "get_post"], "failures": [], "step_count": 4}
```

## 수정 커밋 a351318 뒤 재확인 (서버 재시작 후)
- 같은 입력으로 "AI로 점검": 중복 medium 0.848, #1(댓글 2) #15(댓글 1) #7 #21, 새 글 제안, 개선 제목 "프로세스와 스레드의 문맥 교환(Context Switching) 비용 차이가 헷갈립니다", 태그 5개, tool detect_duplicate·suggest_tags·get_post, 실패 없음
- 제목 · 태그 적용 → 저장 → /posts/32 이동 확인
```json
{"run_id": "e4e5181c3ec446dbbb6d4d77f936f8d9", "ts": "2026-12-12T21:04:28", "node": "compose", "kind": "final", "intent": "check_draft", "route_source": "mode", "tools_used": ["detect_duplicate", "suggest_tags", "get_post"], "failures": [], "step_count": 4}
```

## e6228e0 뒤 재확인 (서버 재시작 후)
- 브라우저 "AI로 점검" → 같은 결과 (medium 0.848, 개선 제목 · 태그 5개, tool 3개, 실패 없음) → 적용 · 저장 → /posts/33
- 실제 Gemini 로 LLM 이 tool 을 고르는 다회 경로 (thought signature 보존 경로) — curl /api/agent/run
  - "#1 댓글 흐름 정리해줘" → thread_summary(llm), get_post · summarize_thread 모두 source=llm 성공, failures []
  - "다익스트라 … 설명한 글 찾아줘" → rag_qa(llm), rag_ask(llm) 성공, 답변에 글 #3 인용, failures []

## 163e478 뒤 재확인 (최종 코드, 서버 재시작 후)
- 브라우저 "AI로 점검" → medium 0.848, 새 글 제안, 개선 제목 "프로세스와 스레드의 문맥 교환 비용 차이가 헷갈립니다", 태그 5개, tool detect_duplicate·suggest_tags·get_post → 적용 · 저장 → /posts/34. 로그 run_id b1056cd237b544f2af7c5d0445c40e50, failures [], step_count 4
- 실제 Gemini "#1 댓글 흐름 정리해줘" → route llm, get_post · summarize_thread 모두 source=llm 성공, failures []

## dbb4c33 뒤 재확인 (최종 결함 수정 뒤, Claude Code · 2026-12-14 00:52)
- 환경: HEAD dbb4c33, 별도 DB(scratchpad, seed 30글) + build_index (chunk 35, gemini-embedding-001), 실제 GEMINI 키(`gemini-3.5-flash-lite`), Flask :5077, Orca 내장 브라우저
- 입력: 과제 원본 10절 예시 본문, 제목 "문맥 교환 비용 질문"
- "AI로 점검": 중복 medium 0.848, #1(댓글 2) #15(댓글 1) #7 #21, "제안 : 새 글로 올려도 됩니다", 개선 제목 "프로세스와 스레드의 문맥 교환 비용 차이가 헷갈립니다", 추천 태그 스레드 · 운영체제 · 프로세스 · 게시판 · 성능 측정, 사용한 tool detect_duplicate · suggest_tags · get_post, 실패 없음
- 제목 적용 · 태그 적용 → 저장 → /posts/31 (제목 · 태그 5개 확인, `GET /api/posts/31`)
```json
{"run_id": "9b45a8512a984717a91dde7120ab1eb2", "ts": "2026-12-14T00:52:33", "node": "compose", "kind": "final", "intent": "check_draft", "route_source": "mode", "tools_used": ["detect_duplicate", "suggest_tags", "get_post"], "failures": [], "step_count": 4}
```
- 실제 키 API (`POST /api/agent/run`)
  - `#18446744073709551616 TCP 관련 글 찾아줘` → 200, rag_qa(llm), rag_ask · search_posts · get_post 성공, failures [] (고치기 전에는 400)
  - `제1번 글 댓글 흐름 정리해줘` → 200, thread_summary(llm), get_post(post_id 1) 성공, summarize_thread 는 Gemini 분당 한도(429)로 실패 → failures 에 기록
  - `#0 프로세스 글 찾아줘` → 200, 분류 LLM 429 → 규칙 rag_qa, rag_ask 429 실패 → search_posts(rules) 후보로 답변, 실패 이유 failures 에 기록

## 0a36c6c 뒤 재확인 (Task 5 반영, 서버 재시작 후, 2026-12-14 01:13)
- 같은 입력으로 "AI로 점검": 중복 medium 0.848, #1(댓글 2) #15(댓글 1) #7 #21, "제안 : 새 글로 올려도 됩니다", 개선 제목 "프로세스와 스레드의 문맥 교환 비용 차이가 궁금합니다", 추천 태그 5개, 사용한 tool detect_duplicate · suggest_tags · get_post, 실패 없음
- 제목 적용 · 태그 적용 → 저장 → /posts/32
```json
{"run_id": "927e12453c6a411899f159b57cf1f49a", "ts": "2026-12-14T01:13:34", "node": "compose", "kind": "final", "intent": "check_draft", "route_source": "mode", "tools_used": ["detect_duplicate", "suggest_tags", "get_post"], "failures": [], "step_count": 4}
```

## 05947b1 (최종 코드) 뒤 재확인 (HEAD 25b70e6 문서 커밋, 서버 재시작 후, 2026-12-14 02:11)
- 같은 입력으로 "AI로 점검": 중복 medium 0.848, #1(댓글 2) #15(댓글 1) #7 #21, "제안 : 새 글로 올려도 됩니다", 개선 제목 "프로세스와 스레드의 문맥 교환 비용 차이가 궁금합니다", 추천 태그 5개, 사용한 tool detect_duplicate · suggest_tags · get_post, 실패 없음
- 제목 적용 · 태그 적용 → 저장 → /posts/33 (`GET /api/posts/33` 로 제목 · 태그 5개 확인)
```json
{"run_id": "1a267ad173f94b6d8dfae74682f3ee9b", "ts": "2026-12-14T02:11:19", "node": "compose", "kind": "final", "intent": "check_draft", "route_source": "mode", "tools_used": ["detect_duplicate", "suggest_tags", "get_post"], "failures": [], "step_count": 4}
```
