# Day 3~5 · 게시판 AI 처리 흐름

## RAG 질문

```mermaid
flowchart LR
    A["SQLite 게시글과 댓글"] --> B["문서 변환 및 chunk 분할"]
    B --> C["Gemini 문서 임베딩"]
    C --> D["Chroma 색인"]
    E["게시판 질문"] --> F["Gemini 질문 임베딩"]
    F --> G["코사인 유사도 top-k"]
    D --> G
    G --> H["점수 문턱과 context 상한"]
    H --> I["Gemini 답변과 글 출처"]
    H --> J["근거 부족 응답"]
```

`scripts/build_index.py`가 SQLite의 제목·본문·태그·댓글을 읽는다. `app/rag/documents.py`는 본문과 댓글을 기본 길이 500자, 겹침 100자로 나누고 각 chunk에 제목과 태그를 붙인다. 각 chunk는 문서용 임베딩을 받아 Chroma에 저장된다. `POST /api/rag/ask`는 질문용 임베딩을 구하고, `1 - distance`가 큰 순으로 검색해 글마다 최고 점수 chunk 하나를 고른다. 기본 `k`는 5다.

`app/rag/ask.py`는 점수 문턱을 통과한 chunk에 `[글 #ID] 제목`을 붙인다. context는 4,000자 이하다. Gemini에 질문과 context를 함께 전달하고, 실제 포함된 chunk의 글 ID·제목·점수를 출처로 반환한다. context가 비면 답변 생성 호출을 생략하고 근거 부족으로 응답한다.

## MCP 도구

`scripts/mcp_demo.py`는 stdio로 FastMCP 서버를 실행하고, 도구 목록과 검색·조회·잘못된 ID의 응답을 출력한다. 웹 Agent는 같은 FastMCP 서버에 프로세스 내부 메모리 스트림으로 연결한다. 두 연결 모두 `app/mcp/registry.py`를 거쳐 Pydantic 입력 검증, 실행, 성공·실패 응답 조립, JSONL 로그 기록을 한다. Agent 전용 `rag_ask`는 같은 검색·답변 코드를 부르는 로컬 도구다.

## Agent

```mermaid
flowchart TD
    A["classify / 요청 분류"] --> B["select_tool / 도구 선택"]
    B -->|"호출 있음"| C["run_tools / 호출 제한과 실행"]
    C --> D["check_result / 단계와 결과 기록"]
    D -->|"계속"| B
    D -->|"단계 상한"| E["compose / 최종 답변"]
    B -->|"호출 없음"| E
```

`/api/agent/run`은 게시판 질문, 중복 확인, 글쓰기 보조, 댓글 요약을 분류한다. 글쓰기 화면의 `mode: "check"`는 초안 점검으로 바로 분류한다. 도구 선택 실패 시 규칙으로 보충한다. 같은 도구와 인자의 반복, 도구별 세 번을 넘는 실행, 전체 여섯 단계를 넘는 호출을 차단한다. 댓글 요약은 대상 글 번호를 확인한다.

초안 점검은 `detect_duplicate`로 유사 글을 검색하고, 관련 글 중 일부를 `get_post`로 조회해 댓글 수를 채운다. `suggest_tags`로 기존 태그를 추천하고, Gemini 구조화 출력으로 개선 제목과 안내문을 만든다. 글쓰기 화면에서 제안을 적용한 뒤 저장하면 일반 게시글 작성 API가 호출된다.

도구 호출은 `TOOL_LOG_PATH`, Agent 단계는 `AGENT_LOG_PATH`의 JSONL에서 확인한다. Agent 로그는 같은 `run_id`로 묶고 마지막 `kind: "final"`에서 분류 방식, 사용 도구, 실패 이유, 단계 수를 확인한다.

## 실제 실행 기록

2026-12-12에 seed 글 30개를 별도 SQLite 파일에 넣고 `gemini-embedding-001`로 chunk 35개를 색인했다. 답변 생성에 사용한 모델은 `gemini-3.5-flash-lite`였다.

| 확인 항목 | 실제 결과 |
| --- | --- |
| seed 글 제목 RAG 검색 | 문맥 교환 1위 #1(0.836), 임시 DB 1위 #2(0.804), 다익스트라 1위 #3(0.811) |
| 무관한 질문의 점수 | “오늘 점심 메뉴” 최고 0.652, 바질 물주기 최고 0.490 |
| RAG 문턱 조정 | 0.55에서 0.67로 올렸다. 브라우저에서 “오늘 점심 메뉴”가 근거 부족과 빈 출처를 반환했다. |
| 과제 예시 초안 | 본문만으로 #1이 1위, `medium` 0.843. 글쓰기 화면에서 초안 제목을 포함했을 때 `medium` 0.848. |
| 중복 탐지 경계 | #1 본문 그대로 `high` 0.897, 점심 메뉴 질문 `low` 0.638, 바질 물주기 `low` 0.490. 중복 문턱은 0.85/0.70을 사용했다. |
| MCP stdio 시연 | 도구 5개를 조회했다. `search_posts`의 `RAG` 검색은 #5와 #18을 반환했고, `get_post(1)`은 글과 댓글을 반환했다. 문자열 ID는 `invalid_input`이었다. |
| 글쓰기 통합 | 중복 점수와 관련 글의 댓글 수가 표시됐다. Gemini 개선 제목과 태그를 적용한 뒤 저장했고, `/posts/31`에서 제목과 예시 본문을 확인했다. |

브라우저 점검에서 기록된 마지막 Agent 로그 행이다.

```json
{"run_id":"604048bafbed4b298f0be4aeb9710d89","ts":"2026-12-12T19:39:37","node":"compose","kind":"final","intent":"check_draft","route_source":"mode","tools_used":["detect_duplicate","suggest_tags","get_post"],"failures":[],"step_count":4}
```


### Orca 브라우저의 Agent 요청

| 요청 | 브라우저에서 관찰한 결과 |
| --- | --- |
| 게시판 질문 답변 | 넓은 질의는 관련 글 #15·#1을 찾았지만 근거 부족을 표시했다. 문맥 교환 비용으로 범위를 좁힌 재실행에서는 #1을 인용해 답했다. 도구 선택 중 Gemini 503이 나서 규칙으로 `rag_ask`를 호출했다. |
| 중복 글 확인 | `detect_duplicate` 결과로 1번 글에 댓글을 남기라는 제안을 표시했다. 답변 작성 단계의 Gemini 429는 실패에 기록됐고 규칙 안내문이 사용됐다. |
| 글쓰기 보조 | `suggest_tags`로 추천 태그를 가져오고 개선 제목 안내를 표시했다. 도구 선택 단계의 Gemini 429 뒤 규칙 보충이 실행됐다. |
| 댓글 요약 | `get_post`와 `summarize_thread`를 호출해 대상 #1의 질문 요지, 댓글 흐름, 결론을 표시했다. |

할당량이 회복된 뒤 중복 글 확인과 글쓰기 보조를 다시 실행했다. 두 요청 모두 Gemini 답변과 사용 도구를 표시했고 실패 목록은 비어 있었다.
