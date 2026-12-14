# 테스트 병합 독립 검증 (opus-critic, 읽기 전용)

판정 : 통과. 2-1 표 23행이 모두 추천 조치대로 적용됐고, 2-2 는 건드리지 않았다. 제품 코드 변경 0, pytest 324 passed, node 2 pass. 막아야 할 문제는 없고, 보고서가 적지 않은 작은 검증 손실 3건(낮음)만 있다.

대상 : 711ed17 -> fbc5ae5 (브랜치 test/merge-tests). 711ed17 은 HEAD 의 조상임을 확인 (git merge-base --is-ancestor).

## A. 2-1 표 23행 대조

| # | 판정 | 근거 |
|---|---|---|
| 1 | 됨 | tests/test_mcp_tools.py:64-89. 정확히 5개 삭제 (get_post 2^64, summarize_thread 2^64, summarize_thread True, suggest_tags title 201, detect_duplicate extra). get_post extra 케이스(:71)는 남음 |
| 2 | 됨 | tests/test_agent_compose.py:283-293 zip+cycle -> 5케이스, 초안 2종 번갈아 배정 (1,2,1,2,1) |
| 3 | 됨 | tests/test_agent_api.py:400-405. 지정한 4문장만 남음 |
| 4 | 됨 | tests/test_agent_api.py:313-318. search_posts limit, detect_duplicate k, frozenset 삭제. 위/아래 범위, dict-key, set 남음 |
| 5 | 됨 | tests/test_mcp_server.py:58-75. success 에 content type, json == {"ok": True, "result": SAMPLE_POSTS[0]} 추가. isError False 는 원래 있음 |
| 6 | 됨 | tests/test_mcp_server.py:38-44. zz 케이스만 삭제 |
| 7 | 됨 | tests/test_agent_api.py:124 [0, 2**63] |
| 8 | 됨 | tests/test_rag_ask.py:210-212 ["1","bad","nan"] |
| 9 | 됨 | tests/test_rag_ask.py:149-155. 1.0, None 삭제 |
| 10 | 됨 | tests/test_agent_graph.py:439-442. content, additional_kwargs 남음 |
| 11 | 됨 | tests/test_documents.py:20-35 한 함수. [450,500,152], 가/나 개수, 다*1300 >=3, <=500, 겹침, 문단 내 빈 줄 없음 모두 단언 |
| 12 | 됨 | short_text_is_one_chunk 삭제, boundary_lengths 유지 |
| 13 | 됨 | tests/test_fakes.py:25-36 세 차단 + 메시지 단언 (llm 쪽은 메시지 단언이 새로 생겨 강해짐) |
| 14 | 됨 | test_fakes 의 순위 테스트 삭제, tests/test_store.py:149-158 유지 |
| 15 | 됨 | 삭제. tests/test_agent_api.py:92 set(data) == RESULT_KEYS 남음 |
| 16 | 됨 | 삭제. tests/test_agent_compose.py:43-60 이 duplicate not None, comment_count == 1, (llm,F)->(rules,T) 단언 |
| 17 | 됨 | 삭제. tests/test_agent_compose.py:63-73 |
| 18 | 됨 | tests/test_agent_compose.py:130-148. 메시지 #99, 99 not in ids, "99" not in json.dumps 추가. target_post_id == 1 은 :140 |
| 19 | 됨 | tests/test_agent_compose.py:97-112. tools_used, ToolMessage, json == {"ok":True,"result":expected}, tool_call_id == "ask" 추가 |
| 20 | 됨 | tests/test_db.py:34-42 루프 한 함수 |
| 21 | 됨 | tests/test_pages.py:23-28 assistant_page 에 합침 |
| 22 | 됨 | tests/test_summary_api.py:5-10 |
| 23 | 됨 | tests/test_llm.py:50-57 |

2-2 미적용 확인
- k="1" 남음 : tests/test_rag_ask.py:153
- reports_unserializable_selection_fields 의 set/frozenset : 해당 파라미터 diff 없음
- make_chat_model_requires_key ["", "  "] , classify_rules "3번 글 요약해줘" : test_agent_intent.py diff 는 conftest 차단 함수 삭제뿐
- thread_summary 두 테스트, export 두 테스트 : 그대로

## B. 삭제 · 병합 함수의 단언 보존

- 삭제된 함수 16개 (git diff 로 -def 확인), 새 함수 7개. 함수 수 210 -> 194 (`^def test_` 셈).
- #12 #14 #15 #16 #17 : 대체 테스트가 같은 단언을 가짐 (위 줄 번호).
- #5 #11 #13 #18~#23 : 옛 단언이 모두 병합 후 함수에 있음. 빠진 단언 없음.

보고서가 적지 않은 손실 (모두 낮음)
1. #16 : 지운 테스트는 "잘못된 detect_duplicate 하나만, 예산 압박 없음" 상황이었다. 남은 테스트는 search 4개로 예산을 채운 상황뿐이다. 반례 : 예산이 넉넉할 때만 규칙 재시도를 건너뛰는 회귀는 못 잡는다. 보고서는 "없음" 이라 적었다.
2. #14 : 지운 fakes 테스트는 1·2위 차 >= 0.2 를 chunk 단위로 봤고 (글 1 의 다른 chunk 도 포함), store 테스트는 글 단위 (글마다 최고 chunk 하나)로 본다. 같은 단언이 아니다. 보고서의 "잃을 수 있는 검증" 문구에는 없다.
3. #1 : summarize_thread 를 호출해 입력 검증을 확인하는 케이스가 0개가 됐다 (스키마 동일성 단언만 남음). 보고서가 인정한 손실 범위 안이지만, tool 하나는 호출 기반 검증이 아예 없다는 점은 기록해 둔다.

참고 (손실 아님)
- #18 : 병합 후 detect_duplicate 인자에 title 이 들어간다 (옛 테스트는 body 만).
- #19 : request 문구가 "게시판 요청" 에서 글 1 본문으로 바뀐다. tool_call_id == "ask" 단언이 있으니 모델이 고른 호출임은 확인된다.
- #11 : 1300자 글자가 가 -> 다. 큰 문단에도 겹침 단언이 새로 생겨 오히려 강해졌다.

## C. 과제 7~10절 · ★! 테스트

- ★! 12개 함수 모두 있고 함수 본문은 diff 에 없음 (document_has_all_parts, search_ranks_by_cosine_and_keeps_best_chunk_per_post, answer_uses_search_hits_as_evidence, list_tools_exposes_model_schemas, log_lines_have_metadata_and_truncated_args, langchain_adapter_loads_and_invokes_server_tools, classify_rules, get_post_runs_over_mcp, repeat_calls_are_blocked_and_count_toward_six_steps, agent_log_has_one_line_per_node_and_final, check_draft_result_has_every_field, agent_run_check_example).
- 7절 출처 ID+제목, 근거 부족 / 9절 실패 이유·사용한 tool 목록 / 10절 6개 항목을 지키는 테스트는 지워지지 않았다. 합쳐진 ★ 테스트(#18 #19 #21)도 단언이 남아 있다.

## D. 제품 코드

- `git diff --stat 711ed17 fbc5ae5 -- . ':!tests' ':!.ai'` -> 출력 없음.
- 바뀐 파일은 tests/ 14개 + .ai/runs/test-merge/ 4개 (기록 파일). 하네스 설정 커밋 a0abc7b 는 fbc5ae5 에서 되돌려져 최종 diff 에 남지 않음.
- git status 깨끗.

## E. 직접 실행

- `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider` -> `324 passed in 81.40s (0:01:21)`, 종료 코드 0
- `.venv/Scripts/python.exe -m pytest --collect-only -q -p no:cacheprovider` -> `324 tests collected in 1.23s`
- 병합 전 비교 : 711ed17 의 tests/ 를 scratchpad 로 꺼내 collect -> `366 tests collected`
- `node --test tests/test_new_check.js` -> `# tests 2 / # pass 2 / # fail 0`
- 합계 324 + 2 = 326. 목표 326 과 같음. 함수 194 (pytest) + 2 (node) = 196, 목표와 같음.

## 고칠 것

- 높음 : 없음
- 중간 : 없음
- 낮음 : B 의 1 (#16 예산 압박 없는 재시도 상황), 2 (#14 chunk 단위 간격) 를 보고서의 "잃을 수 있는 검증" 칸에 적어 둘 것. 테스트를 되살릴지는 주인이 판단.

## 확인하지 못한 범위

- 병합 전 366 은 꺼낸 tests 를 지금 저장소의 app/ 로 collect 만 해서 센 것이다. 병합 전 전체 실행은 하지 않았다.
- flaky 여부 (여러 번 반복 실행) 는 보지 않았다. 1회 실행 결과만 있다.
- 대조표 3개는 #1 #3 #6 #14 #18 #19 행만 대조했다. 나머지 행 문구는 읽지 않았다.
