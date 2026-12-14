# Agent 테스트 병합 대조표

원본은 `W16 테스트 분류 · 병합 후보.md`의 ‘2-1. 추천’ #2, #3, #4, #7, #10, #15, #16, #17, #18, #19다. 대괄호는 해당 시점의 pytest 케이스 ID이며 한글 이스케이프는 읽기 쉽게 풀었다. #2에서 `가×40`은 ID에 포함된 `가` 40글자의 축약이다.

## 파라미터 케이스

아래 공통 단언은 각 행의 병합 전·후 케이스에 모두 적용된다.

- **#2** `writing_help`에서 답변 작성 모델의 응답을 실패 값으로 바꾼다. `improved_title == expected_title`, 마지막 실패가 `답변 작성 LLM 실패: `로 시작, 답변 마지막 줄이 전체 실패 목록을 표시, 답변에 `사용한 tool: suggest_tags` 포함을 단언한다. `draft0`은 제목 `초안 제목`과 본문 `본문 첫 줄\n둘째 줄`로 제목을 기대한다. `draft1`은 제목 없이 본문 `"가" * 60 + "\n둘째 줄"`로 `"가" * 40`을 기대한다.
- **#3** 명시적 `post_id` 없이 요청 문장을 보내고 HTTP 200, 표에 적힌 intent, 라우터 프롬프트의 `대상 글 번호: 없음\n`, 모든 step의 args에 `post_id`가 없음을 단언한다.
- **#4** `rag_qa`의 가짜 모델이 지정된 tool과 args를 반환할 때 HTTP 200, 동일한 tool과 args 조합이 실행 단계에 없음, 해당 tool 이름과 `정수 범위`가 포함된 선택 실패를 단언한다.
- **#7** `"/api/agent/run"`에 요청 `#1 댓글을 요약해줘`와 명시적 `post_id`를 보낸다. HTTP 400과 정확한 JSON `{"error": "post_id는 1부터 9223372036854775807까지의 정수여야 합니다"}`를 단언한다.
- **#10** `rag_qa`에서 정상 호출 `get_post {"post_id": 1}`을 담은 AIMessage에 별도 필드를 넣고, 전체 실행 후 해당 tool과 args를 가진 step이 존재함을 단언한다.

| 보고서 # | 병합 전 테스트와 케이스 ID | 병합 전 입력과 단언 | 병합 후 테스트와 케이스 ID | 사라지는 검증과 근거 |
|---|---|---|---|---|
| 2 | `test_agent_compose::test_compose_llm_failure_uses_fallback_title`의 `[draft0-초안 제목-broken0]`, `[draft1-가×40-broken0]` | `RuntimeError("가짜 모델 오류")`와 두 초안. #2 공통 단언. | 같은 함수의 `[broken0-draft_case0]`에서 제목 있는 초안. | 이 예외와 제목 없는 초안의 조합. 본문으로 대체하는 규칙은 `draft_case1`과 `draft_case3`에 남고, 이 예외의 실패 표시는 이 행에 남는다. |
| 2 | 같은 함수의 `[draft0-초안 제목-깨진 값]`, `[draft1-가×40-깨진 값]` | 문자열 `깨진 값`과 두 초안. #2 공통 단언. | `[깨진 값-draft_case1]`에서 제목 없는 초안. | 이 문자열 응답과 제목 있는 초안의 조합. 제목으로 대체하는 규칙은 `draft_case0`, `draft_case2`, `draft_case4`에 남는다. |
| 2 | 같은 함수의 `[draft0-초안 제목-broken2]`, `[draft1-가×40-broken2]` | `{"improved_title": 5, "message": "x"}`와 두 초안. #2 공통 단언. | `[broken2-draft_case2]`에서 제목 있는 초안. | 정수 제목 응답과 제목 없는 초안의 조합. 본문 대체 규칙은 `draft_case1`과 `draft_case3`에 남는다. |
| 2 | 같은 함수의 `[draft0-초안 제목-broken3]`, `[draft1-가×40-broken3]` | `{"improved_title": "  ", "message": "x"}`와 두 초안. #2 공통 단언. | `[broken3-draft_case3]`에서 제목 없는 초안. | 공백 제목 응답과 제목 있는 초안의 조합. 제목 대체 규칙은 `draft_case0`, `draft_case2`, `draft_case4`에 남는다. |
| 2 | 같은 함수의 `[draft0-초안 제목-broken4]`, `[draft1-가×40-broken4]` | `{"message": "제목 없음"}`과 두 초안. #2 공통 단언. | `[broken4-draft_case4]`에서 제목 있는 초안. | 제목 필드가 없는 응답과 제목 없는 초안의 조합. 본문 대체 규칙은 `draft_case1`과 `draft_case3`에 남는다. |
| 3 | `test_agent_api::test_agent_run_ignores_out_of_range_post_numbers_in_request_text`의 `[#18446744073709551616 TCP 관련 글 찾아줘-rag_qa]`, `[#0 #18446744073709551616 댓글 요약해줘-thread_summary]`, `[18446744073709551616번 글 댓글 요약해줘-thread_summary]`, `[18446744073709551616 번 글 댓글 요약해줘-thread_summary]` | ID에 표시된 문장과 intent. #3 공통 단언. | 같은 함수의 네 ID 그대로. | 없음. |
| 3 | 같은 함수의 `[#0 프로세스 글 찾아줘-rag_qa]`, `[이슈 #0 관련 글 찾아줘-rag_qa]` | 제목 검색 문장에 `#0` 하나. #3 공통 단언. | `[#18446744073709551616 TCP 관련 글 찾아줘-rag_qa]`에서 같은 intent의 공통 단언. `[#0 #18446744073709551616 댓글 요약해줘-thread_summary]`의 API 요청에도 `#0`이 포함된다. | `rag_qa` API에서 단독 `#0`의 두 문장 형태를 직접 검사하는 검증. `test_agent_intent::test_extract_post_id[#0 #5-5]`에서 0을 건너뛰는 규칙을 확인한다. |
| 3 | 같은 함수의 `[#0 댓글 요약해줘-thread_summary]`, `[#18446744073709551616 댓글 요약해줘-thread_summary]` | 댓글 요약 문장에 범위 밖 ID 하나. #3 공통 단언. | `[#0 #18446744073709551616 댓글 요약해줘-thread_summary]`에서 두 번호를 한 요청에 넣어 같은 단언. | 댓글 요약 API에서 각 ID가 단독으로 등장하는 형태. `test_agent_intent::test_extract_post_id[#0 #5-5]`와 `[#18446744073709551616 #7-7]`가 각 번호를 개별적으로 건너뛰는 규칙을 검사한다. |
| 4 | `test_agent_api::test_agent_run_rejects_llm_tool_args_outside_int64_without_500`의 `[get_post-args0]`, `[get_post-args1]`, `[dict-key]`, `[set]` | 각각 `{"post_id": 2**64}`, `{"post_id": -(2**63) - 1}`, `{"post_id": 1, "nested": {2**64: "v"}}`, `{"post_id": 1, "s": {2**64}}`. 모두 `get_post`와 #4 공통 단언. | 같은 함수의 네 ID 그대로. | 없음. |
| 4 | 같은 함수의 `[search_posts-args2]` | `search_posts {"keyword": "RAG", "limit": 2**64}`. #4 공통 단언. | `[get_post-args0]`에서 같은 상한 초과와 공통 단언. | `search_posts.limit`에 대한 직접 회귀 검증. `app/agent/graph.py`의 `_out_of_int64`는 도구 이름과 무관하게 args의 값을 검사한다. |
| 4 | 같은 함수의 `[detect_duplicate-args3]` | `detect_duplicate {"body": "초안", "k": 10**30}`. #4 공통 단언. | `[get_post-args0]`에서 같은 상한 초과와 공통 단언. | `detect_duplicate.k`의 값 `10**30`에 대한 직접 회귀 검증. 동일한 정수 상한 검사를 지난다. |
| 4 | 같은 함수의 `[frozenset]` | `get_post {"post_id": 1, "s": frozenset({2**64})}`. #4 공통 단언. | `[set]`에서 같은 원소와 공통 단언. | 도구 인자에서의 `frozenset` 직접 검증. `_out_of_int64`에서 `set`과 같은 분기로 순회한다. |
| 7 | `test_agent_api::test_agent_run_rejects_ids_outside_positive_sqlite_range`의 `[0]`, `[9223372036854775808]`, `[-9223372036854775808]`, `[18446744073709551616]` | 각각 `0`, `2**63`, `-(2**63)`, `2**64`와 #7 공통 단언. | 같은 함수의 `[0]`이 0과 음수에 해당하는 하한 거부, `[9223372036854775808]`이 두 양수에 해당하는 상한 거부를 검사한다. | 두 극단값의 직접 API 호출. `app/ai_api.py`의 `1 <= post_id <= MAX_POST_ID`와 오류 응답은 같은 범위 검사에서 유지된다. |
| 10 | `test_agent_graph::test_selection_with_huge_int_outside_tool_args_does_not_crash`의 `[extra0]`, `[extra1]` | `content=[{"type": "text", "text": "x", "n": 2**64}]`, `additional_kwargs={"n": 2**64}`. #10 공통 단언. | 같은 함수의 두 ID 그대로. | 없음. |
| 10 | 같은 함수의 `[extra2]` | `response_metadata={"n": 2**64}`. #10 공통 단언. | `test_agent_api::test_agent_run_reports_unserializable_selection_fields[nested-response]`가 `response_metadata={"nested": [{"n": 2**64}]}`에서 HTTP 200, `get_post` 성공, 해당 필드를 버렸다는 실패 문구를 단언한다. | 평평한 메타데이터 모양의 직접 검증. 같은 필드를 중첩한 값으로 실행 성공과 필드 제거를 확인한다. |
| 10 | 같은 함수의 `[extra3]` | `usage_metadata={"input_tokens": 2**64, "output_tokens": 1, "total_tokens": 2**64}`. #10 공통 단언. | `test_agent_graph::test_selection_preserves_serializable_fields_and_thought_signature[usage_metadata-value0]`가 같은 값으로 체크포인트의 `kept.usage_metadata is None`을 검사한다. `test_agent_api::test_agent_run_reports_unserializable_selection_fields[usage]`는 같은 값으로 HTTP 200, `get_post` 성공, 필드 제거 문구를 단언한다. | 별도의 그래프 step 비교가 빠진다. 체크포인트와 API 테스트에서 동일 입력으로 필드 제거와 유효 호출 성공이 남는다. |

## 삭제한 함수의 단언 대응

| 보고서 # | 병합 전 테스트 | 병합 전 입력과 단언 | 병합 후 테스트와 대응 단언 | 사라지는 검증과 근거 |
|---|---|---|---|---|
| 15 | `test_agent_api::test_agent_run_returns_result_keys` | 가짜 모델이 `rag_qa`로 분류하는 요청 `프로세스 스레드 문맥 교환 비용`. ① `response.status_code == 200` ② `set(response.get_json()) == RESULT_KEYS`. | `test_agent_api::test_agent_run_without_chat_model_still_200`의 두 케이스 모두 ① `response.status_code == 200` ② `set(data) == RESULT_KEYS`를 검사한다. ②는 모델을 전달하는 `test_agent_compose::test_run_request_returns_the_documented_keys`의 `set(result)`에도 남는다. | 해당 문장을 모델로 `rag_qa` 분류한 뒤 HTTP 상태와 키를 함께 보는 검증. `app/agent/run.py::run_request`는 모델 상태에 관계없이 같은 키 집합을 반환한다. |
| 16 | `test_agent_compose::test_check_draft_retries_invalid_duplicate_check_with_rules` | 글 1 본문을 점검하며 `detect_duplicate {"title": "x"}`를 호출. ① `duplicate is not None` ② 첫 관련 글 `comment_count == 1` ③ `detect_duplicate` 시도 순서 `[("llm", False), ("rules", True)]`. | `test_agent_compose::test_check_draft_reserves_retries_and_details_when_model_fills_budget`에 같은 초안과 잘못된 호출이 있다. ①과 ②의 단언이 그대로 있으며, ③은 `detect_duplicate`와 `suggest_tags`를 함께 비교한 목록의 첫째와 셋째 항목에 대응한다. | 세 단언 모두 남는다. 잘못된 중복 검사 호출만 있는 입력은 예산을 채우는 입력과 통합했다. |
| 17 | `test_agent_compose::test_writing_help_retries_invalid_tags_with_rules` | 글 2 본문으로 글쓰기 도움을 요청하며 `suggest_tags {"title": "x"}`를 호출. ① `"RAG" in suggested_tags` ② 전체 step 목록이 `[("suggest_tags", "llm", False), ("suggest_tags", "rules", True)]`와 같음. | `test_agent_compose::test_writing_help_reserves_retry_when_model_fills_budget`에 같은 초안과 잘못된 호출이 있다. ①은 원래 단언 그대로이고, ②의 태그 호출 횟수·순서·출처·성공 여부는 `step["tool"] == "suggest_tags"`로 거른 목록을 `[("llm", False), ("rules", True)]`와 비교한다. | ②에서 다른 도구가 한 번도 호출되지 않는다는 부분. 원본 #17에 명시된 손실로, 남는 테스트는 의도적으로 검색 호출을 함께 입력한다. |
| 18 | `test_agent_compose::test_result_post_ids_come_only_from_tool_results` | `dup_high=0.5`, 글 1 본문으로 중복 검사. 모델 제목 `#99 글`, 메시지 `#99 글에 댓글을 남기세요.`. ① `target_post_id == 1` ② 관련 글 ID 목록에 99 없음 ③ 직렬화한 결과에 `"99"` 없음. | `test_agent_compose::test_duplicate_check_recommends_comment_on_the_same_post`가 같은 모델 제목과 메시지를 받는다. ①은 `(recommendation, target_post_id) == ("comment", 1)`의 두 번째 항목에 대응한다. ②와 ③을 그대로 추가했다. | 세 단언 모두 남는다. 병합 후 도구 인자에는 기존 추천 테스트의 글 1 제목도 포함된다. |
| 18 | `test_agent_compose::test_duplicate_check_recommends_comment_on_the_same_post` | `dup_high=0.5`, 글 1 제목과 본문으로 중복 검사, 모델 답변 `이미 같은 글이 있습니다.`. 결과 키 4개, 중복 수준 `high`, `("comment", 1)`, 첫 관련 글의 ID·제목·최소 점수, 답변 접두사, 마지막 줄 `사용한 tool: detect_duplicate`를 단언. | 같은 함수의 기존 단언을 유지한다. 답변 접두사의 기대값은 새 모델 메시지 `#99 글에 댓글을 남기세요.`에 맞췄다. | 이전 메시지 문구의 직접 비교. 모델 메시지가 답변에 들어가는지는 새 문구로 확인한다. |
| 19 | `test_agent_graph::test_rag_ask_returns_answer_question_json` | `rag_qa`, 글 1 본문을 `rag_ask` 질문으로 전달. ① `tools_used == ["rag_ask"]` ② `tool_result` 안의 `isinstance(message, ToolMessage)` ③ `json.loads(message.text) == {"ok": True, "result": expected}` ④ `message.tool_call_id == "ask"`. `expected`는 `answer_question` 직접 반환값. | `test_agent_compose::test_rag_qa_result_is_the_rag_ask_result`에 ①~④를 그대로 추가했다. 기존과 같은 `model.calls[2]["input"][-1]`를 읽는다. 최종 결과와 답변의 원래 단언도 유지했다. | 네 단언 모두 남는다. 그래프 테스트의 기본 요청 문구 `게시판 요청` 대신 기존 compose 테스트처럼 글 1 본문을 요청에도 사용한다. tool 질문은 양쪽 모두 같은 본문이다. |

## 수집 결과

| 파일 | 병합 전 | 병합 후 |
|---|---:|---:|
| `test_agent_intent.py` | 44 | 44 |
| `test_agent_graph.py` | 35 | 32 |
| `test_agent_compose.py` | 30 | 22 |
| `test_agent_api.py` | 57 | 47 |
| 합계 | 166 | 145 |

감소분은 #2 −5, #3 −4, #4 −3, #7 −2, #10 −2, #15~#19 각각 −1이다. 표 1의 ★! 테스트인 `get_post_runs_over_mcp`, `repeat_calls_are_blocked_and_count_toward_six_steps`, `agent_log_has_one_line_per_node_and_final`, `check_draft_result_has_every_field`, `agent_run_check_example`, `classify_rules`는 모두 수집된다.
