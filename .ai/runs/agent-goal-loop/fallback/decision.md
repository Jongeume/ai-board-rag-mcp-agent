# 주인 결정 (2026-12-14) — 과제 9절 "최소 1회 호출" 대체 경로

(코디네이터가 전달한 결정문 원문)

과제 9절 "RAG 검색 또는 MCP tool 최소 1회 호출"을 지키도록 대체 경로를 추가한다. 조건: LLM 선택 자체가 실패(모델 없음 · 키 없음 · 모델 예외로 선택을 못 함)해서 이 실행에서 성공 · 실패 포함 tool 호출이 0회일 때만, compose 전에 유형별 기본 tool 하나를 한 번 부른다. 기본 tool 은 rag_qa 면 rag_ask, thread_summary(번호 있음)면 get_post, check_draft · duplicate_check 면 detect_duplicate, writing_help 면 suggest_tags, 그 밖엔 search_posts 를 쓴다. 이 매핑이 설계 1.2 출력 칸과 어긋나면 출력 칸 기준으로 고르고 그 차이를 보고하라. 호출 출처는 상태에 fallback 으로 기록하고, 사용 tool 목록과 실행 로그(JSONL)에 드러나게 한다. 답변에는 "모델을 쓸 수 없어 기본 검색으로 대신했습니다" 같은 안내를 넣는다. 반복 상한 도달 · LLM 이 스스로 끝낸 경우에는 보충하지 않는다(D4 유지). 대체 호출도 같은 호출 차단 · tool 별 상한 · 입력 검증을 그대로 거친다.
