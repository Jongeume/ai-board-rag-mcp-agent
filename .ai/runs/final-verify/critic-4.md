# critic-4 : 163e478 검증 (tool 선택 메시지 전체 64비트 검사)

## 판정 : PASS-조건부

- critic-3 의 지적(usage_metadata 의 64비트 밖 정수로 500)은 고쳐졌다. 직접 실행으로 확인했다 (고치기 전 500 → 지금 200 + 실패 기록).
- 정상 응답의 메타데이터(id · additional_kwargs · response_metadata · usage_metadata · content)는 보존된다.
- 새 회귀 테스트 중 usage_metadata 케이스(extra3)는 고치기 전 코드에서 실패한다.
- 전체 테스트 : `.venv/Scripts/python -m pytest -q` → `309 passed in 46.87s`. `node --test tests/test_new_check.js` → `# tests 1 # pass 1 # fail 0`.
- 조건 (낮음, 이번 커밋이 만든 회귀 아님) : `_out_of_int64` 가 dict 키 · set · frozenset 를 보지 않아, 그 안의 64비트 밖 정수는 아직 500 이다. 고치기 전 코드도 똑같이 500 이었다. JSON 에서 온 Gemini 응답에는 나올 수 없는 형태라 현실성은 낮다.
- 실제 Gemini 는 부르지 않았다. 모두 tests/fakes.py 의 FakeToolModel 로 확인했다.

## 1. 항목별 표

| 항목 | 판정 | 근거 |
|---|---|---|
| 검사 범위가 메시지 전체로 넓어졌나 | 됨 | app/agent/graph.py:196 `if _out_of_int64(selection.model_dump()):`. model_copy(194) 뒤에 검사하므로 tool_calls 는 이미 걸러진 것만 본다 |
| /api/agent/run 64비트 밖 정수 : content | 됨 | 200, failures `tool 선택 LLM 실패: 응답에 64비트 정수 범위를 벗어난 값이 있어 메타데이터를 버렸습니다`, steps search_posts(llm) · rag_ask(rules) |
| additional_kwargs | 됨 | 200, 같은 실패 문구 |
| response_metadata (중첩) | 됨 | 200, 같은 실패 문구 |
| usage_metadata (input/total_tokens) | 됨 | 200, 같은 실패 문구. 고치기 전 코드(e6228e0 작업트리) → 500 |
| usage_metadata.input_token_details 중첩 | 됨 | 200. 고치기 전 → 500 |
| example 필드 (AIMessage 가 int 를 검증 없이 받음) | 됨 | 200. 고치기 전 → 500 |
| 정의 밖 추가 필드 (`model_config = {'extra': 'allow'}`, 예: `foo=2**64`) | 됨 | 200. 고치기 전 → 500 |
| additional_kwargs 안 pydantic 모델의 int | 됨 | model_dump 가 dict 로 풀어 검사. 200. 고치기 전 → 500 |
| 경계값 2**63, -(2**63)-1 | 됨 | 둘 다 200 + 실패 기록 |
| 경계 안 2**63-1, -(2**63) | 됨 | 정상 응답 테스트에서 실패 기록 없음, 값 보존 |
| id · name · tool_call id · invalid_tool_calls | 해당 없음 | AIMessage 검증에서 막힘 : name · tool_calls[].id · invalid_tool_calls[].args 에 int → ValidationError. id 는 str 로 바뀜 (`id=2**64` → 200, 실패 없음) |
| dict 키의 64비트 밖 정수 `{2**64: "v"}` | 안 됨 | 500 `TypeError: Type is not msgpack serializable: AIMessage`. 작은 키 `{1: "v"}` 는 200. 고치기 전도 500 |
| set · frozenset 안의 64비트 밖 정수 | 안 됨 | 500 (같은 TypeError). 작은 값 `{1}` 은 200. 고치기 전도 500 |
| 정상 응답 메타데이터 보존 | 됨 | 저장된 AIMessage `id='orig-1'`, additional_kwargs `{'__gemini_function_call_thought_signatures__': {'ok': 'c2ln'}, 'edge': -9223372036854775808}`, response_metadata `{'model_name': 'gemini', 'finish_reason': 'STOP'}`, usage_metadata total 12, content n=2**63-1. 두 번째 LLM 호출 입력에 같은 id 메시지가 들어감. failures `[]` |
| model_dump 성능 | 문제 없음 | 보통 크기 메시지(서명 400자, usage 포함) : 호출당 약 12.8 µs. 아주 큰 메시지(텍스트 10만 자 + 정수 2만 개 + dict 5천 개) : 호출당 약 8.4 ms. select_tool 은 최대 6회 정도라 무시할 수준 |
| model_dump 예외 | 발생 안 함 | 직렬화 불가 객체 · bytes · 순환 참조 dict 모두 model_dump 자체는 예외 없음 (python 모드는 값을 그대로 둠). 직접 확인 |
| 직렬화 불가 객체 (`additional_kwargs={"o": 객체}`) | 안 됨 (이번 범위 밖) | 정수 크기와 상관없이 500 (`ctl_opaque_small` 도 500). 체크포인트(msgpack) 문제. 고치기 전도 500 |
| 순환 참조 dict | 안 됨 (이번 범위 밖) | 500. `_out_of_int64` 가 무한 재귀 → RecursionError 를 except(199) 가 잡지만, selection 은 이미 194 에서 메타데이터를 지닌 채라 체크포인트에서 500. 고치기 전도 500 |
| 회귀 테스트가 고치기 전에 실패하는가 | 됨 (1건) | `git worktree add <scratchpad>/wt4 163e478~1` + 163e478 의 tests/test_agent_graph.py 덮어쓰기. 작업트리 app 이 import 된 것 확인(`...\wt4\app\agent\graph.py`, 소스에 model_dump 없음). `-k "huge_int_outside or keeps_llm_message_metadata"` → `1 failed, 4 passed`. 실패 = `[extra3]`(usage_metadata). 새로 추가된 `[extra2]`(response_metadata)는 고치기 전에도 통과 (원래 검사 대상이었음). 끝나고 `git worktree remove --force` 로 지움 |
| 전체 테스트 | 통과 | `309 passed in 46.87s` / node `# tests 1 # pass 1 # fail 0` |

## 2. 새 지적

### 낮음 — dict 키 · set · frozenset 안의 64비트 밖 정수는 아직 500
- 위치 : app/agent/graph.py:107-116 `_out_of_int64` 는 dict 값 · list · tuple 만 내려간다.
- 재현 : FakeToolModel 이 `AIMessage(content="", tool_calls=[search_posts], additional_kwargs={2**64: "v"})` (또는 `{"s": {2**64}}`) 를 내고 `POST /api/agent/run {"request":"프로세스 글 찾아줘"}` → 500.
- 이번 커밋의 회귀는 아니다 (고치기 전도 500).
- 현실성 : Gemini 응답은 JSON/protobuf 에서 오므로 int 키나 set 이 생길 일은 거의 없다.

### 낮음 — 큰 정수 하나 때문에 thought signature 까지 버린다
- 위치 : graph.py:196-198. usage_metadata 처럼 다음 LLM 호출에 필요 없는 필드에서 걸려도 additional_kwargs(서명)까지 통째로 버린다.
- 결과 : 다음 호출에서 서명이 빠진다. critic-3 에서 라이브러리가 `skip_thought_signature_validator` 를 채우는 것은 봤지만, 실제 Gemini 가 받아 주는지는 확인하지 못했다.
- 현실성 낮음. 문 원칙(500 대신 실패 기록)은 지켜진다.

### 참고 — 64비트와 무관한 체크포인트 직렬화 실패는 여전히 500
- 직렬화 불가 객체 · 순환 참조가 additional_kwargs 에 있으면 500. 이번 커밋 범위 밖이고 고치기 전도 같다.
- select_tool 의 except(199) 는 194 의 model_copy 뒤에 예외가 나면 메타데이터를 지닌 selection 을 그대로 내보낸다. 검사 중 예외가 나면 안전한 쪽(빈 AIMessage)으로 떨어지지 않는다.

## 3. 고칠 것
- 낮음 : `_out_of_int64` 가 dict 키와 set · frozenset 도 보게 하기 (선택).
- 낮음 : 검사(196)에서 예외가 나면 `AIMessage(content="", tool_calls=kept)` 로 떨어지게 하기 (선택).
- 낮음 : 회귀 테스트에 example · 추가 필드 · usage 중첩 케이스를 넣으면 "전체 검사" 의도를 지킨다 (지금 테스트는 usage_metadata 최상위만 본다. 필드를 손으로 하나 더 적는 방식으로 되돌아가도 extra3 은 통과할 수 있다).

## 4. 검증하지 못한 범위
- 실제 Gemini 응답 · 서명이 빠진 기록을 실제 API 가 받는지.
- classify(intent.py:99) · compose(compose.py:103) 의 structured output 경로는 AIMessage 를 상태에 넣지 않아 이번 범위에서 보지 않았다.
- 과제요구사항 전체 대조는 이번 범위(163e478)를 넘어 다시 하지 않았다.

## 사용한 파일
- 재현 스크립트 : C:\Users\user\AppData\Local\Temp\claude\e031f9a55af100aa\cca49416-2785-4a19-a781-9a8f41939f83\scratchpad\v4\test_v4.py
  - 지금 코드 : `6 failed, 16 passed` — 실패 dict_key_bigint · set_bigint · frozenset_bigint · opaque_object · circular · ctl_opaque_small (뒤의 셋은 정수와 무관한 직렬화 문제)
  - 고치기 전 코드 : 11 failed, 11 passed (usage_metadata · usage_details_nested · example_field · extra_field · pydantic_nested 가 추가로 실패)
