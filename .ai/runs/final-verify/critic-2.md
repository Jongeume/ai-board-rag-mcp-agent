# 독립 검증 보고 (critic-2) — feat/day1-2 @ a351318

## 판정 : PASS-조건부

- critic-1 의 지적 1~4 는 모두 코드와 직접 실행으로 고쳐진 것을 확인했다.
- 새 회귀 테스트 15개는 고치기 전 코드(a351318~1, 별도 작업트리)에서 15개 모두 실패했다. 회귀 테스트로 의미가 있다.
- 전체 테스트 : `.venv/Scripts/python -m pytest -q` → `303 passed in 46.47s`. `node --test tests/test_new_check.js` → `tests 1, pass 1, fail 0`.
- 조건 1 (중간) : graph.py:193 이 LLM 메시지를 새 AIMessage 로 다시 만들면서 `additional_kwargs` · `response_metadata` · `id` 를 버린다. 큰 정수가 없는 정상 호출에서도 매번 버린다. Gemini 3 의 함수 호출 thought signature 가 여기에 들어 있다.
- 조건 2 (낮음) : 고친 범위가 `tool_calls[*].args` 뿐이다. 메시지 content 에 범위 밖 정수가 있으면 아직 500 이 난다 (가짜 모델로만 재현했고, 실제 Gemini 가 이런 응답을 내는지는 모른다).
- 실제 Gemini 는 호출하지 않았다. 아래 결과는 모두 FakeToolModel 과 라이브러리 내부 함수로 확인한 것이다.

## 1. 지적별 표

| 지적 | 판정 | 근거 |
|---|---|---|
| 1 높음 : LLM tool 인자의 int64 밖 정수 → 500 | 됨 | graph.py:107-116 `_out_of_int64` (bool 제외, dict·list 재귀), graph.py:187-193 저장 전에 거름. 스크래치 테스트 `test_only_big` 24건 통과 (값 2^64 · -(2^63)-1 · 10^30 · 2^63 × rag_ask(중첩 `{"extra":{"n":[big]}}`) · search_posts.limit · summarize_thread · get_post · suggest_tags.limit · detect_duplicate.k). 모두 200, failures 에 "인자 정수가 64비트 정수 범위를 벗어났습니다", 규칙 보충 단계(`source: rules`)가 이어짐 |
| 1 : 한 메시지에 정상 + 범위 밖 호출 | 됨 | `test_mixed` rag_qa · thread_summary, `test_check_mixed` check_draft 2건. 정상 호출은 `source: llm` 으로 실행되고, 범위 밖 호출만 빠진다. 예: thread_summary → `[('get_post', {'post_id': 1}, True, 'llm'), ('summarize_thread', {'post_id': 1}, True, 'rules')]` |
| 1 : 범위 밖 호출만 냈을 때 규칙 보충 | 됨 | 위 24건 모두 rules 단계가 있음. 두 번째 select_tool 에서 큰 수를 낸 경우(`test_later_step_big`)도 200, summarize_thread 를 규칙으로 보충 |
| 1 : 메시지의 다른 곳에 큰 정수 | 안 됨 (일부) | content 블록 `{"type":"text","text":"x","n":2**64}` → **500** (`TypeError: Type is not msgpack serializable: AIMessage`). additional_kwargs 에 큰 정수가 있으면 200 이지만, 그 이유는 graph.py:193 이 additional_kwargs 를 통째로 버리기 때문이다 |
| 2 중간 : "#0" → 400 | 됨 | intent.py:38 `int(...) or None`. "이슈 #0 관련 글 찾아줘", "#0 댓글 요약해줘", "#00 …", "0번 글 …" 모두 200 |
| 2 : "N 번 글"(공백) 우회 | 됨 | intent.py:24 `\b([0-9]+)\s*번\s*글`. 신규 테스트 `test_agent_run_rejects_oversized_id_with_space_before_beon` 이 고치기 전 코드에서 실패하고 지금은 통과 |
| 2 : "#큰수" 를 넣은 일반 질문 → 400 | 애매함 | `#18446744073709551616 TCP 관련 글 찾아줘` → 여전히 400. critic-1 은 "무시" 를 선택지로 제안했고, 커밋은 400 을 유지하기로 정했다 (intent.py:37 주석). 정책 선택으로 보이며, 사용자 승인이 필요하다 |
| 3 중간 : MCP post_id 상한, title·tag 길이 | 됨 | tools.py:19-22, 56, 62 · server.py:34, 44, 48, 54, 62. MCP 세션을 거쳐 직접 호출 : summarize_thread 2^64 · get_post 2^63 → invalid_input "less than or equal to 9223372036854775807". tag 51자 · suggest_tags/detect_duplicate title 201자 → invalid_input. summarize_thread 2^63-1 → not_found (경계 정상) |
| 4 낮음 : 같은 실패 문구 중복 | 됨 | graph.py:212-213. 모델 없음 + check · "#1 댓글 요약해줘" · rag_qa 에서 중복 없음. 추가로 10개 조합(색인 있음·없음 × 핵심어 없는 요청 등)에서도 중복 없음 |
| 4 낮음 : README 시연 모델 | 됨 | README.md:69 "`.env`의 `GEMINI_MODEL=gemini-3.5-flash-lite` … (기본값 `gemini-3.1-flash-lite`가 아님)". app/llm.py:18 과 맞음 |
| 회귀 테스트가 고치기 전에 실패하는가 | 됨 | `git worktree add <scratchpad>/wt a351318~1` 에 a351318 의 테스트 파일 3개만 덮어써 실행 → `15 failed, 84 passed`. 실패 15개가 정확히 이번에 추가된 테스트(agent 8, mcp_server 1, mcp_tools 6). 고치기 전 출력 : `assert 500 == 200` 4건, `assert 400 == 200` 2건, 중복 `assert 3 == 2`, MCP 는 `not_found` / `ok: True` 로 실패. 작업트리는 `git worktree remove --force` 로 지웠다 |
| 순환 import | 문제 없음 | intent.py 가 app.mcp.tools 를 import 한다. 새 인터프리터에서 `app.agent.intent`, `app.mcp.tools`, `app.agent.graph`, `app.mcp.server`, `app.ai_api`, `app` 를 각각 먼저 import 해도 모두 ok |
| 전체 테스트 | 통과 | `303 passed in 46.47s` / node `# tests 1 # pass 1 # fail 0` |

## 2. 새 지적

### 중간 — LLM 응답의 메타데이터를 매번 버린다 (Gemini thought signature 포함)
- 위치 : graph.py:193 `selection = AIMessage(content=selection.content, tool_calls=kept)`. 이전에는 graph.py:211 의 `model_copy` 가 이 값들을 지켰다.
- 큰 정수가 없는 정상 호출에서도 매번 실행된다.
- 재현 : FakeToolModel 이 `AIMessage(additional_kwargs={"__gemini_function_call_thought_signatures__": {"a": "c2ln"}}, id="run-xyz", response_metadata={...}, tool_calls=[search_posts])` 를 낸다. 다음 LLM 호출에 다시 보내진 AIMessage 는 `additional_kwargs={}, response_metadata={}, id='lc_…'` 이다.
- 라이브러리 확인 : `langchain_google_genai.chat_models._parse_chat_history(..., model="gemini-3.1-flash-lite")` 로 대화 기록을 변환했다. 원래 메시지는 `thought_signature=b'sig'` 이고, 다시 만든 메시지는 `thought_signature=skip_thought_signature_validator` 이다. langchain-google-genai 4.6.0 은 서명이 없으면 검증을 건너뛰는 값을 채운다. 그래서 400 은 나지 않을 가능성이 크지만, 실제 API 로 확인하지는 않았다.
- 영향 : Gemini 3 의 여러 단계 tool 선택에서 이전 추론 맥락이 빠진다. 품질이 떨어질 수 있는지는 검증하지 않았다.
- 기대 : 걸러낸 tool_calls 만 바꾸고 나머지는 지킨다 (예: `selection.model_copy(update={"tool_calls": kept})`). 단, 이렇게 하면 content · additional_kwargs 에 있는 큰 정수는 다시 500 경로가 된다. 아래 "낮음" 지적과 함께 정해야 한다.

### 낮음 — content 에 범위 밖 정수가 있으면 아직 500
- 재현 : `AIMessage(content=[{"type":"text","text":"x","n":2**64}], tool_calls=[search_posts RAG])`, 요청 "프로세스 스레드 글 찾아줘".
- 기대 : 200. 실제 : 500, `TypeError: Type is not msgpack serializable: AIMessage` (InMemorySaver 저장 중).
- 실제 Gemini 가 content 블록에 이런 정수를 넣는지는 모른다. 지금으로서는 이론적인 경로다.
- 더 넓게 막으려면 run_graph 에서 직렬화 실패(TypeError)를 잡아 200 으로 마무리하는 안전망을 두거나, 저장 전에 메시지 전체를 검사할 수 있다.

### 낮음 — "#0" 무시 때문에 그 뒤의 진짜 글 번호도 사라진다
- intent.py:24, 38 의 `search` 는 첫 번째 매치만 본다. "#0" 이 먼저 나오면 None 을 돌려주고 끝난다.
- 재현 : `{"request":"#0 3번 글 댓글 요약해줘"}` → 200, steps `[('search_posts', {'keyword': '#0'})]`. 3번 글을 요약하지 않고, 핵심어도 "#0" 이 된다.
- 이전(a351318~1)에는 400 이었다. 지금은 조용히 다른 결과를 낸다.
- 기대 : 0 은 건너뛰고 다음 매치(3)를 쓴다 (`finditer`).

### 낮음 — 걸러낸 호출이 LLM 에게 알려지지 않는다
- 걸러낸 호출은 messages 에 ToolMessage 가 없다. 그래서 다음 select_tool 에서 LLM 은 자신이 그 호출을 했다는 것도, 실패했다는 것도 모른다.
- 같은 큰 인자를 다시 내면 실패 문구가 중복 제거되고 (graph.py:213), 이미 보충했다면 바로 compose 로 간다. 500 은 아니지만 LLM 이 스스로 고칠 기회는 없다.
- steps 에도 남지 않고 failures 에만 남는다. 화면의 단계 목록에서는 보이지 않는다.

### 낮음 (기존, 이번 범위 밖) — 글 번호 표기 일부가 잡히지 않는다
- "12번 게시글 댓글 요약해줘", "제12번 글 …" ("제" 와 숫자 사이에 `\b` 가 없음), "#３"(전각) → post_id 없음, search_posts 로 처리. 400 은 아니다.

## 3. 고칠 것 목록

- 중간 : graph.py:193 에서 additional_kwargs · response_metadata · id 를 지킨다. 걸러낸 호출만 빼고, 걸러낸 호출의 thought signature 항목만 지운다.
- 낮음 : 직렬화 안전망 (content 등 args 밖의 큰 정수). 예 : run_graph 에서 checkpoint 저장 TypeError 를 잡아 200 + 실패 이유로 끝낸다.
- 낮음 : extract_post_id 가 0 을 건너뛰고 다음 매치를 보게 한다. "#0 3번 글" 테스트를 추가한다.
- 낮음 : "#큰수" 를 넣은 일반 질문을 400 으로 둘지 사용자가 결정한다 (critic-1 의 선택지 가운데 하나만 반영됨).
- 낮음 : 걸러낸 호출을 steps 에 `ok: false` 로 남길지 결정한다 (화면의 단계 목록에 보이게 할지).

## 4. 확인하지 못한 범위

- 실제 Gemini 호출 (금지 조건). Gemini 가 큰 정수를 int 로 주는지, thought signature 가 빠졌을 때 실제 API 가 받아들이는지, 품질이 떨어지는지 모른다.
- MCP stdio 프로세스 경로(scripts/mcp_demo.py). 메모리 세션(create_connected_server_and_client_session)으로만 확인했다.
- 브라우저 화면의 failures 표시.
- JS 테스트는 1개뿐이다. 이번 커밋은 JS 를 바꾸지 않았다.

## 5. 실행한 것

- 스크래치 테스트 (저장소 밖, scratchpad/t) : test_critic2.py 44건 (41 통과, 3 실패 : content 500 · 메타데이터 손실 · check_draft 혼합 테스트의 가짜 응답 순서를 내가 잘못 짠 것). 순서를 고친 test_c2b.py 2건은 통과. MCP 세션 test_mcp_c2.py 7건 통과. 중복 탐색 test_c2c.py 10건 통과 (중복 없음).
- `PYTHONDONTWRITEBYTECODE=1`, `-p no:cacheprovider` 로 실행했다. 실행 전후 `git status --short` 는 깨끗했다. 이 파일은 .gitignore 의 `.ai/runs/` 아래에 있다.
