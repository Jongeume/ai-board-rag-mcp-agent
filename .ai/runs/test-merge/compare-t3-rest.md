# 테스트 병합 대조표

원본은 「W16 테스트 분류 · 병합 후보」의 ‘2-1. 추천’ #8, #9, #11, #12, #13, #14, #20, #21, #22, #23이다. 테스트 파일 경로는 `tests/` 기준이다. #9의 `payloadN`은 pytest가 생성한 케이스 ID의 접두사이며, 뒤에 붙는 메시지는 한글로 풀어 적었다.

| 보고서 # | 병합 전 테스트와 케이스 ID | 병합 전 입력과 단언 | 병합 후 위치 | 잃는 검증과 근거 |
|---|---|---|---|---|
| #8 | `test_rag_ask.py::test_api_applies_configured_threshold`의 `[1-True]`, `[bad-False]`, `[ -False]`, `[nan-False]`, `[inf-False]` | 각 값을 `RAG_MIN_SCORE`로 설정하고 실제 색인에 “문맥 교환 비용”을 질문한다. 200과 기대 `insufficient` 값을 단언한다. `True`면 응답 전체가 `{"answer": NO_EVIDENCE, "sources": [], "insufficient": True}`이고 생성을 호출하지 않는다. 나머지는 생성 1회를 단언한다. | 같은 함수의 `[1-True]`, `[bad-False]`, `[nan-False]`. 케이스 −2. | 공백 문자열·양의 무한대를 직접 요청하는 검증을 뺀다. `app/ai_api.py:17–22`에서 공백과 `bad`는 같은 `ValueError` 처리, `inf`와 `nan`은 같은 `math.isfinite` 처리로 기본 점수를 사용한다. |
| #9 | `test_rag_ask.py::test_api_rejects_invalid_json_values`의 `payload0`~`payload10`. 삭제 ID는 `[payload7-k는 1부터 10까지의 정수여야 합니다]`, `[payload9-k는 1부터 10까지의 정수여야 합니다]`. | 순서대로 빈 객체, 공백 질문 `" \t\n"`, 정수 질문 `42`, 501자 질문, “문맥 교환 비용”에 `k=0`, `11`, `True`, `1.0`, `"1"`, `None`, 그리고 JSON 배열 `[]`. 모두 400, 정확한 `{"error": message}`, 임베딩 미호출을 단언한다. 메시지는 순서대로 필수 질문(0~2), 500자 상한(3), 1~10의 정수(4~9), JSON 본문 필요(10)다. | 같은 함수에서 기존 `payload0`~`payload6`이 유지된다. 문자열 `k="1"`은 `payload8 → payload7`, 배열은 `payload10 → payload8`로 바뀐다. 케이스 −2. | 실수 `1.0`과 명시적 JSON `null`을 직접 거절하는 검증을 뺀다. `app/ai_api.py:34–36`의 같은 타입 검사 경로는 문자열과 불리언으로 남고, 정수 범위 검사에는 0과 11이 남는다. |
| #11 | `test_documents.py::test_450_char_paragraphs_still_respect_limit`, `test_no_blank_line_inside_a_paragraph`, `test_single_huge_paragraph_is_split` | 모두 최대 500자·겹침 100자 설정. `"가"*450 + "\n\n" + "나"*450`은 청크 상한 500자, 인접 청크의 앞뒤 100자 겹침, ‘가’·‘나’ 각각 총 450개 이상, 길이 목록 `[450, 500, 152]`를 단언한다. 같은 입력과 `"다"*1300`에서 각 청크에 `"가\n\n가"`, `"나\n\n나"`, `"다\n\n다"`가 없음을 단언한다. `"가"*1300`은 청크 3개 이상과 상한 500자를 단언한다. | `test_documents.py::test_chunking_preserves_paragraphs_with_size_and_overlap_limits` 한 함수에 두 입력과 기존 단언을 모았다. 1300자 입력에도 인접 청크의 겹침을 확인한다. 케이스 −2. | 1300자 반복 문자 ‘가’로 별도 실행하던 경우는 두 번째 입력인 ‘다’에 합쳤다. 보고서가 지정한 대로 길이와 문단 구조가 같은 입력에서 분할 수와 상한을 단언한다. |
| #12 | `test_documents.py::test_short_text_is_one_chunk` | `chunk_text("짧은 글", 500, 100) == ["짧은 글"]`을 단언한다. | `test_documents.py::test_boundary_lengths`가 정확히 500자면 원문 한 청크, 501자면 두 청크, 빈 문자열과 공백뿐인 문자열은 청크 없음으로 검증한다. 케이스 −1. | 상한 미만의 아주 짧은 비어 있지 않은 원문을 직접 검증하는 케이스를 뺀다. 원문 한 청크 보존은 500자 경계에서 단언한다. |
| #13 | `test_llm.py::test_conftest_blocks_real_call`, `test_embeddings.py::test_conftest_blocks_real_embed_call`, `test_agent_intent.py::test_conftest_blocks_chat_model_factory` | `llm._call_gemini("x", "k", "m")`, `embeddings._call_embed(["텍스트"], "RETRIEVAL_DOCUMENT", "k", "model")`, `chat_model.make_chat_model()`이 각각 `pytest.fail.Exception`을 낸다. 뒤 두 호출의 메시지가 각각 “실제 임베딩 호출 금지”와 “실제 채팅 모델 생성 금지”임을 단언한다. | `test_fakes.py::test_conftest_blocks_real_gemini_calls`의 세 독립적인 `pytest.raises` 블록과 메시지 단언. Gemini 호출도 픽스처 메시지 “실제 Gemini 호출 금지”를 확인한다. 케이스 −2. | 기존 입력과 단언을 모두 보존한다. 독립 실행 ID 3개가 1개로 합쳐진다. |
| #14 | `test_fakes.py::test_sample_post_ranking_and_unrelated_query_scores` | `SAMPLE_POSTS` 청크의 가짜 임베딩과 “문맥 교환 비용”, “오늘 점심 메뉴”의 가짜 임베딩을 내적했다. 관련 질문의 1위 글 ID는 1, 1·2위 차이는 0.2 이상, 무관 질문의 최고 점수는 0.3 미만이다. | `test_store.py:149–158`의 `test_sample_post_ranking_thresholds`가 같은 입력으로 세 조건을 실제 Chroma 검색에서 단언한다. `tests/fakes.py:53`의 `SAMPLE_POSTS[0]["id"]`는 1이다. 추가 이관 없이 케이스 −1. | 가짜 임베딩의 청크별 내적만 따로 검사하는 경로를 뺀다. 순위 문제 발생 시 가짜 임베딩과 Chroma 검색을 개별 테스트 결과로 구분하는 검증이 줄어든다. |
| #20 | `test_db.py::test_app_initializes_empty_db_file`, `test_create_app_creates_missing_folder` | 미리 만든 0바이트 `empty.db`와 부모 폴더가 없는 `no/x.db` 각각에 `create_app({"DATABASE": str(path), "TESTING": True})`를 호출한다. 각 DB의 `sqlite_master`에서 `posts` 테이블을 단언한다. | `test_db.py::test_app_initializes_database_from_empty_file_or_missing_folder` 안에서 두 경로를 각각 초기화하고 단언한다. 케이스 −1. | 두 경로와 테이블 단언을 모두 보존한다. |
| #21 | `test_pages.py::test_assistant_page`, `test_assistant_page_has_agent_controls` | `GET /assistant` 응답 200과 `text/html`, 질문 textarea `assistant-question`, “게시판에 질문” 버튼의 `ask-btn`·`type="button"`, 답변 `assistant-answer`, 출처 ul `assistant-sources`, `api.js`·`assistant.js` script 태그와 파일 응답 200을 단언한다. “Agent 에게 맡기기” 버튼의 `agent-btn`·`type="button"`, `agent-post-id`, `agent-draft`, `agent-tools`, `agent-failures`, `agent-steps`, `assistant.js`에 `/api/agent/run`이 포함되는지도 단언한다. | `test_pages.py::test_assistant_page`가 한 번의 `GET /assistant` 결과로 두 화면 검증을 수행한다. 정적 파일 요청과 `assistant.js` 소스 확인도 남는다. 케이스 −1. | 두 번째 독립적인 페이지 요청을 합쳤다. 모든 응답·HTML·스크립트 단언을 보존한다. |
| #22 | `test_summary_api.py::test_prompt_contains_post_and_comments`, `test_prompt_for_post_without_comments` | 첫 글은 제목 `T`, 본문 `B`, 태그 `os`, 작성자 `s2`의 댓글 `C`를 넣고, 이 값들과 “질문 요지”, “댓글 흐름”, “결론”의 포함을 단언한다. 둘째 글은 제목 `T`, 본문 `B`, 빈 태그와 빈 댓글을 넣고, 제목·본문과 “질문 요지”, “댓글 흐름”, “결론 없음”의 포함을 단언한다. | `test_summary_api.py::test_prompt_contains_post_with_or_without_comments`에서 두 글로 `build_summary_prompt`를 각각 호출해 단언한다. 케이스 −1. | 두 호출과 문자열 단언을 모두 보존한다. |
| #23 | `test_llm.py::test_rate_limit_message`, `test_sdk_timeout_exception_is_timeout` | `code=429`인 예외는 “무료 호출 한도를 넘었습니다. 분당 한도면 잠시 후, 일일 한도면 내일 다시 시도하세요”, `httpx2.TimeoutException("t")`는 “Gemini 응답이 30초 안에 오지 않았습니다”를 `llm._classify_error`가 정확히 반환해야 한다. | `test_llm.py::test_classify_error_messages_for_rate_limit_and_sdk_timeout`의 두 호출과 정확한 문자열 비교. 케이스 −1. | 두 예외 입력과 메시지 단언을 모두 보존한다. |

## pytest 수집 결과

지정된 10개 파일을 `--collect-only -q -p no:cacheprovider`로 수집했다.

| 파일 | 병합 전 | 병합 후 | 차이 |
|---|---:|---:|---:|
| `test_rag_ask.py` | 31 | 27 | −4 |
| `test_documents.py` | 11 | 8 | −3 |
| `test_llm.py` | 12 | 10 | −2 |
| `test_embeddings.py` | 12 | 11 | −1 |
| `test_agent_intent.py` | 44 | 43 | −1 |
| `test_fakes.py` | 3 | 3 | 0 |
| `test_store.py` | 15 | 15 | 0 |
| `test_db.py` | 8 | 7 | −1 |
| `test_pages.py` | 10 | 9 | −1 |
| `test_summary_api.py` | 5 | 4 | −1 |
| **합계** | **151** | **137** | **−14** |

병합 후 수집에서 ★! `test_document_has_all_parts`, `test_search_ranks_by_cosine_and_keeps_best_chunk_per_post`, `test_answer_uses_search_hits_as_evidence`를 확인했다.

## 테스트 실행 결과

- 기본 임시 경로에서 실행한 지정 명령은 `79 passed, 58 errors in 14.45s`를 출력했다. 58건은 Windows의 `pytest-of-user` 접근 거부로 인한 `tmp_path` 설정 오류다.
- pytest의 새 임시 폴더에 상위 폴더 권한을 상속하도록 이번 프로세스에서만 조정했다. 지정된 동일 10개 파일을 다시 실행해 `137 passed in 8.62s`를 확인했다.
