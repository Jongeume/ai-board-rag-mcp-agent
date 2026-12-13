# 독립 검증 보고 (critic-3) — feat/day1-2 @ e6228e0

## 판정 : PASS-조건부

- 두 지적(메타데이터 손실, "#0" 뒤 글 번호)은 코드와 직접 실행으로 고쳐진 것을 확인했다.
- 새 회귀 테스트 4건 중 3건은 고치기 전 코드(e6228e0~1 작업트리)에서 실패한다. 1건(additional_kwargs 큰 정수)은 고치기 전에도 통과한다 (옛 코드가 메타데이터를 통째로 버렸기 때문). 새 코드 경로를 지키는 테스트로는 의미가 있다.
- 조건 (낮음, 이 커밋이 만든 회귀) : `usage_metadata` 에 64비트 밖 정수가 있으면 /api/agent/run 이 500 이다. 고치기 전 코드는 200 이었다. graph.py:195 검사 대상에 usage_metadata 가 빠졌다.
- 전체 테스트 : `.venv/Scripts/python -m pytest -q` → `307 passed in 46.94s`. `node --test tests/test_new_check.js` → `tests 1, pass 1, fail 0`.
- 실제 Gemini 는 호출하지 않았다. 모두 FakeToolModel 과 langchain_google_genai 4.6.0 내부 함수로 확인했다.

## 1. 지적별 표

| 항목 | 판정 | 근거 |
|---|---|---|
| 중간 : 범위 밖 호출 없을 때 메타데이터 보존 | 됨 | graph.py:194 `selection.model_copy(update={"tool_calls": kept})`. 스크래치 `test_metadata_and_sig[clean]` : 저장된 AIMessage `id='run-orig'`, additional_kwargs `{'__gemini_function_call_thought_signatures__': {'a': 'c2ln'}}`, response_metadata 유지. 다음 LLM 호출에 보낸 기록을 `_parse_chat_history(model="gemini-3.1-flash-lite")` 로 변환 → `('search_posts', b'sig')` (진짜 서명이 이어짐) |
| 중간 : 정상 + 범위 밖 호출 섞임 (정상이 먼저) | 됨 | `[mixed_first_ok]` : tool_calls 는 `a` 만 남고 메타데이터 유지, failures `인자 정수가 64비트 정수 범위를 벗어났습니다`, 재전송 서명 `b'sig'` |
| 중간 : 섞임 (범위 밖 호출이 먼저, 서명이 그 호출에 붙음) | 애매함 | `[mixed_first_big]` : 남은 호출에 서명 없음 → 라이브러리가 `skip_thought_signature_validator` 를 채움. 400 은 아닐 가능성이 크나 실제 API 미확인. 서명 맵에 지운 호출 `b` 항목이 남지만, 라이브러리는 id 로만 찾으므로(chat_models.py 2814-2816) 해는 없다 |
| 64비트 밖 정수 : content | 됨 | `/api/agent/run` → 200, failures `응답에 64비트 정수 범위를 벗어난 값이 있어 메타데이터를 버렸습니다`, search_posts(llm) 실행 유지. 고치기 전 코드 → 500 |
| 64비트 밖 정수 : additional_kwargs | 됨 | 200, 같은 실패 문구 |
| 64비트 밖 정수 : response_metadata | 됨 | 200, 같은 실패 문구 (graph.py:195 가 검사) |
| 64비트 밖 정수 : content + 인자 동시 | 됨 | 200, 실패 문구 2개, 정상 호출 실행 |
| 64비트 밖 정수 : usage_metadata | 안 됨 (새 회귀) | 200 기대, 실제 **500** `TypeError: Type is not msgpack serializable: AIMessage` (InMemorySaver 직렬화). 고치기 전 코드에서는 같은 입력이 200 |
| 낮음 : "#0" 뒤 글 번호 | 됨 | intent.py:37-41 `finditer` 로 0 건너뜀. `#0 말고 #1`→1, `#0 3번 글`→3, `#00 #2`→2, `0번 글 말고 3 번 글`→3, `#0, #0, #4`→4, `#0번 글`→None, `#0 댓글`→None, `#012`→12. API(모델 없음) : `#0 3번 글 댓글 요약해줘` → 200, thread_summary, get_post·summarize_thread post_id 3 |
| 회귀 테스트가 고치기 전에 실패하는가 | 대부분 됨 | `git worktree add <scratchpad>/wt e6228e0~1` + e6228e0 의 테스트 파일 2개 덮어쓰기, 새 테스트만 `-k` 실행 → `3 failed, 1 passed`. 실패 : `KeyError: 'post'`(#0), `StopIteration`(메타데이터), content 큰 정수. 통과 1건 = `huge_int_outside[extra1]`(additional_kwargs). 작업트리의 app 이 실제로 import 된 것 확인 후 `git worktree remove --force` 로 지움 |
| 전체 테스트 | 통과 | `307 passed in 46.94s` / node `# tests 1 # pass 1 # fail 0` |

## 2. 새 지적

### 낮음 — usage_metadata 의 64비트 밖 정수로 500 (이 커밋의 회귀)
- 위치 : app/agent/graph.py:195 `(selection.content, selection.additional_kwargs, selection.response_metadata)` — `usage_metadata` 가 빠짐.
- 원인 : 옛 코드는 AIMessage 를 새로 만들어 usage_metadata 까지 버렸다. model_copy 로 바꾸면서 usage_metadata 가 상태에 남는다.
- 재현 : FakeToolModel 이 `AIMessage(content="", tool_calls=[search_posts], usage_metadata={"input_tokens": 2**64, "output_tokens": 1, "total_tokens": 2**64})` 를 내고 `POST /api/agent/run {"request":"프로세스 글 찾아줘"}`.
- 기대 200 + 실패 기록, 실제 500.
- 현실성 : Gemini 토큰 수가 2^63 을 넘을 일은 사실상 없다. 그래서 낮음.
- 더 넓게 : 검사가 필드 목록을 손으로 적는 방식이라, 메시지에 다른 필드가 생기면 또 빠진다. `selection.model_dump()` 전체를 검사하는 편이 안전하다.

### 낮음 — 동작 변화 : "#0 #큰수" 가 이제 400
- `#0 #18446744073709551616 댓글 요약해줘` → extract_post_id 가 큰 수를 돌려줘 ai_api.py:107-110 에서 400. 고치기 전에는 "#0" 에서 멈춰 200 이었다.
- intent.py:36 주석의 정책("큰 번호는 API 가 400")과는 맞는다. 사용자가 이 정책을 승인했는지는 확인 못 했다 (critic-2 의 "애매함" 항목과 같은 문제).

### 낮음 (확인 안 됨) — 옛 형식 서명 사이드카의 위치 밀림
- langchain_google_genai 는 content 안 `{"type":"function_call_signature","index":n}` 블록도 tool_calls 위치로 매칭한다 (chat_models.py:2487-2513, 2815-2816).
- 앞쪽 호출을 걸러내면 위치가 밀려 다른 호출에 서명이 붙을 수 있다.
- 4.6.0 의 응답 파서는 id 기준 맵(chat_models.py:3291-3299)만 만드는 것으로 보여, 실제로 이 형식이 들어올 가능성은 낮다. 재현은 하지 않았다.

## 3. 회귀 점검
- model_copy 로 LLM 메시지 id 가 유지된다. add_messages 는 같은 id 면 덮어쓰지만, 실제 모델 id 는 호출마다 다르므로 문제를 찾지 못했다 (가짜 모델로 같은 id 를 두 번 내는 경우는 보지 않았다).
- API 응답 키와 로그(_log)는 messages 를 직렬화하지 않으므로, 남은 메타데이터가 응답 · 로그를 깨지 않는다 (graph.py:150-160, 252, 279 읽음).
- `record_results` 는 `additional_kwargs.get("source", "llm")` 를 본다. Gemini 가 additional_kwargs 에 "source" 를 넣으면 출처 표시가 바뀌지만, 그런 키를 쓰는 근거는 찾지 못했다.

## 4. 고칠 것
- 낮음 : graph.py:195 검사에 usage_metadata 포함 (또는 model_dump 전체 검사). 회귀 테스트 parametrize 에 usage_metadata 추가.
- 낮음 : "#0 #큰수" → 400 정책을 사용자에게 확인.

## 5. 검증하지 못한 범위
- 실제 Gemini 호출 (금지). skip 서명 값이 실제 API 에서 받아들여지는지, 서명 손실이 품질에 미치는 영향.
- 옛 형식 서명 사이드카 위치 밀림의 실제 재현.
- 과제요구사항 9절 전체와의 대조는 이번 범위(e6228e0 의 두 지적)를 넘어 다시 하지 않았다.

## 사용한 파일
- 재현 스크립트 : C:\Users\user\AppData\Local\Temp\claude\e031f9a55af100aa\cca49416-2785-4a19-a781-9a8f41939f83\scratchpad\v3\test_v3.py (현재 코드 : 20건 중 usage_metadata 1건 실패, 고치기 전 코드 : 11 failed, 9 passed)
