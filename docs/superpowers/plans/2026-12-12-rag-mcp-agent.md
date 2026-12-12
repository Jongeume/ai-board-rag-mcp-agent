# W16 RAG · MCP · Agent Implementation Plan

> **For agentic workers:** 이 프로젝트는 `AI_ROLES.md` 에 따라 Codex 하네스(jungle-study:codex-harness)로 Task 1~11 을 하나씩 실행한다. Task 0 은 하네스 전에 Claude Code 가, Task 12 는 하네스 뒤 Claude Code · 사용자가 한다. 각 Task 는 **테스트 먼저**(실패 확인 → 구현 → 통과).
> **12-12 주인 결정으로 "현업안"(설계 0.2) 기준으로 고쳤다** : Chroma · FastMCP + pydantic · LangGraph StateGraph · LLM 라우터. Task 1 · 3 · 4 · 6 · 11 은 거의 그대로, Task 2 · 5 · 7 · 8 · 9 · 10 이 바뀌었다.

**Goal:** Day 1~2 게시판 위에 Chroma 임베딩 top-k RAG 질의응답, 검증 · 오류 · 로그가 있는 MCP tool 5개(FastMCP 서버), LangGraph 로 그린 Agent(LLM 라우터 · tool calling · 가드레일 · 로그), 글쓰기 화면 "AI로 점검" 을 붙인다.

**Architecture:** 임베딩은 `app/rag/embeddings.py`, 색인 · 검색은 `app/rag/store.py`(Chroma 로컬 영구 저장, 코사인), 질의응답은 `app/rag/ask.py`. tool 은 `app/mcp/registry.py` 의 `call_tool` 하나로만 검증 · 실행 · 로그하고, FastMCP 서버(`app/mcp/server.py`)가 그 위에 데코레이터로 tool 을 정의한다. Agent 는 `app/agent/graph.py` 의 LangGraph `StateGraph`(classify → select_tool → run_tools → check_result → compose)이고 MCP 메모리 연결 + `langchain-mcp-adapters` 로 tool 을 부른다. HTTP 는 새 Blueprint `app/ai_api.py`.

**Tech Stack:** Python 3.13, Flask, sqlite3, google-genai (생성 · 임베딩), chromadb 1.5.9, mcp 1.30.0 (FastMCP), langgraph 1.3.3, langchain-google-genai 4.6.0, langchain-mcp-adapters 0.3.2, pytest, HTML · CSS · 순수 JS

**Spec:** `docs/superpowers/specs/2026-12-12-rag-mcp-agent-design.md` (요구사항 원본 : `D:/ObsidianVaults/크래프톤정글/주차 학습/16주차/W16 과제요구사항.md` 7~10절)

## Global Constraints

- 앞 계획(`docs/superpowers/plans/2026-12-11-board-day1-2.md`) Global Constraints 를 그대로 따른다 (오류 JSON 형식, 스크립트 머리 부분, `textContent`, 오류 문구 전체 일치 확인 등).
- 테스트 명령 (하네스 빠른 묶음) : `.venv/Scripts/python -m pytest -q`
- **테스트는 실제 Gemini 생성 · 임베딩 · 채팅 모델을 부르지 않는다.** `conftest.py` 가 `llm._call_gemini` · `embeddings._call_embed` · `chat_model.make_chat_model`(Task 8 부터) 을 막는다. 가짜는 `tests/fakes.py`.
- 테스트의 DB · Chroma 폴더 · 로그 파일은 `tmp_path` 아래. `data/` · `instance/` 에 쓰지 않는다.
- 패키지는 설치돼 있다 (`requirements.txt` 고정 버전). 새 패키지를 설치하지 않는다.
- `app/repo.py` · `app/posts.py` · `app/rag/documents.py` · `app/summary.py` 는 고치지 않는다 (필요하면 보고에 적고 멈춘다). 기존 화면 파일(`static/*.html` · `static/js/*.js`)은 Task 4 · 11 에 적힌 만큼만 고친다.
- 12-12 opus-critic 검토 반영본이다. 설계 문서의 해당 절이 계획보다 자세하면 설계를 따른다.
- 앱에서 AI 함수는 모듈 속성으로 부른다 (`embeddings.embed_texts(...)`, `llm.generate(...)`) — monkeypatch 가 먹게.
- 새 설정 값 (앱 config 키 = 환경 변수, 빈 값이면 기본) : `RAG_INDEX_PATH`(`data/chroma` 폴더), `TOOL_LOG_PATH`(`data/logs/tool_calls.jsonl`), `AGENT_LOG_PATH`(`data/logs/agent_runs.jsonl`), `GEMINI_EMBED_MODEL`(`gemini-embedding-001`), `RAG_MIN_SCORE`(0.55), `DUP_HIGH`(0.85), `DUP_MEDIUM`(0.70). 상대 경로는 `db.resolve_repo_path` 로 푼다.
- 커밋하지 않는다 (하네스가 한다).

## Review Focus

1. 근거 없는 질문 → LLM 을 부르지 않고 "근거가 부족합니다" + `sources: []` → Task 3
2. `sources` 의 ID · 제목이 검색 결과와 정확히 같다 (LLM 이 지어낸 ID 가 섞이지 않는다) → Task 3
3. tool 에 잘못된 타입 · 모르는 필드 · 범위 밖 값 → 예외 없이 `invalid_input`, 로그 한 줄 → Task 5
4. 같은 tool 을 같은 인자로 반복시키는 결정자 → 차단되고 `max_steps` 안에 끝난다 → Task 9
5. LLM 이 깨진 JSON 이나 오류를 줄 때 → Agent 는 200 으로 끝나고 실패 이유가 답변에 있다 → Task 10 · 11

---

### Task 0: 환경 준비 (Claude Code, 하네스 전) — 12-12 완료

- [x] `.venv/Scripts/python -m pip install mcp` → **mcp 2.3.0**, `requirements.txt` 에 `mcp==2.3.0` 고정
- [x] SDK API 위치 확인 (12-12, scratchpad 시험으로 직접 실행해 확인)
	- 2.x 에서 `mcp.server.fastmcp` 는 없다 (import 하면 "FastMCP was renamed to MCPServer" 오류). 고수준은 `mcp.server.mcpserver.MCPServer` 인데, `add_tool(fn, ...)` 에 입력 스키마를 넘길 칸이 없다 (함수 서명에서 만든다). 레지스트리 스키마를 그대로 쓸 수 없고, 서명 기반 검증이 레지스트리의 `invalid_input` 보다 먼저 걸릴 수 있어 쓰지 않는다.
	- **쓸 것 : 저수준 `mcp.server.lowlevel.Server`**
		- `Server("board", on_list_tools=..., on_call_tool=...)`, 두 콜백은 `async def f(ctx, params)`
		- `on_list_tools` → `types.ListToolsResult(tools=[types.Tool(name=, description=, input_schema=<JSON Schema dict>)])` — 레지스트리 스키마를 그대로 넘길 수 있다
		- `on_call_tool` → `params.name` · `params.arguments` 를 받아 `types.CallToolResult(content=[types.TextContent(type="text", text=json.dumps(결과, ensure_ascii=False))], is_error=not 결과["ok"])`
		- `get_tool_input_schema` 를 주지 않으면 SDK 가 입력을 검증하지 않는다 → `{"post_id": "x"}` 가 그대로 레지스트리까지 온다 (확인함)
	- stdio 서버 : `from mcp.server.stdio import stdio_server` → `async with stdio_server() as (r, w): await server.run(r, w, server.create_initialization_options())`, `anyio.run(main)`
	- 클라이언트 : `mcp.Client(...)` 를 `async with` 로
		- 테스트(프로세스 없이) : `mcp.Client(server)` — 서버 객체를 그대로 넘기면 메모리 안에서 연결된다
		- 데모(stdio) : `mcp.Client(StdioServerParameters(command=sys.executable, args=[서버 스크립트 경로]))` (`from mcp.client.stdio import StdioServerParameters`)
		- `await c.list_tools()` → `.tools[i].name` · `.input_schema`, `await c.call_tool(name, args)` → `.content[0].text` · `.is_error`
	- 이 PC(Windows, Python 3.13)에서 메모리 연결 · stdio 연결 모두 실제로 돌려 확인했다
- [x] `.env.example` 에 `GEMINI_EMBED_MODEL=` · `RAG_INDEX_PATH=` · `RAG_MIN_SCORE=` 추가 (검토 뒤 `DUP_HIGH=` · `DUP_MEDIUM=` · `TOOL_LOG_PATH=` · `AGENT_LOG_PATH=` 도 추가)
- [x] `.ai/project.json` `branch` 는 `feat/day1-2` 그대로 (이 브랜치에서 이어서 작업)
- [x] 커밋 (requirements · .env.example · 계획)

### Task 0b: 현업안 전환 준비 (Claude Code, 하네스 전) — 12-12 완료

- [x] 주인 결정 (설계 0.2) : Chroma · FastMCP + pydantic · LangGraph StateGraph · LLM 라우터
- [x] 설치 · 고정 (`requirements.txt`) : `chromadb==1.5.9`, `langgraph==1.3.3`, `langchain-core==1.9.4`, `langchain-google-genai==4.6.0`, `langchain-mcp-adapters==0.3.2`, `mcp==1.30.0` (adapters 가 `mcp<2` 요구 → Task 0 의 2.3.0 에서 내림. **위 Task 0 의 mcp 2.x API 메모는 더 이상 쓰지 않는다**)
- [x] scratchpad 시험으로 직접 확인한 API (12-12, 이 PC)
	- Chroma : `chromadb.PersistentClient(path=, settings=Settings(anonymized_telemetry=False))`, `get_or_create_collection(name, embedding_function=None, metadata={"hnsw:space": "cosine", ...})`, `add(ids, embeddings, documents, metadatas)` (메타데이터에 문자열 리스트 허용), `query(query_embeddings=[v], n_results=, include=["documents","metadatas","distances"])` → `distances` 는 코사인 거리(같은 벡터 0.0), 차원 다르면 `chromadb.errors.InvalidArgumentError`, 없는 컬렉션 `get_collection` → `NotFoundError`, `delete_collection(name)`. 다시 연 클라이언트에서 영구 저장 확인
	- FastMCP (mcp 1.30.0) : `from mcp.server.fastmcp import FastMCP`; `@srv.tool()` 함수 서명(`Annotated[int, Field(ge=1)]`)이 입력 스키마가 된다. 자체 검증은 `"1"` · `True` 를 1 로 받고 모르는 필드를 버린다 → `class BoardMCP(FastMCP)` 에서 `async def call_tool(self, name, arguments)` 를 덮어써 `CallToolResult(content=[TextContent(type="text", text=...)], isError=...)` 를 돌려주면 그대로 클라이언트에 간다 (확인)
	- 메모리 연결 : `from mcp.shared.memory import create_connected_server_and_client_session` → `async with create_connected_server_and_client_session(srv._mcp_server) as session:` → `await session.list_tools()` (`.tools[i].name` · `.inputSchema`), `await session.call_tool(name, args)` (`.content[0].text` · `.isError`)
	- stdio : 서버 `srv.run("stdio")`, 클라이언트 `from mcp.client.stdio import stdio_client, StdioServerParameters` + `from mcp import ClientSession` → `async with stdio_client(params) as (r, w), ClientSession(r, w) as s: await s.initialize()`
	- langchain-mcp-adapters : `from langchain_mcp_adapters.tools import load_mcp_tools` → `await load_mcp_tools(session)` 가 LangChain tool 목록 (`args_schema` 는 서버 입력 스키마 dict). `ainvoke({"type": "tool_call", "id", "name", "args"})` → `ToolMessage` (`content` 는 `[{"type": "text", "text": ...}]` 목록, 서버가 isError 면 `status="error"`)
	- LangGraph 1.3.3 : `from langgraph.graph import StateGraph, START, END`, `from langgraph.graph.message import add_messages`, `add_conditional_edges(node, fn, {..})`, `compile()`, `ainvoke(state, {"recursion_limit": n})` 초과 시 `langgraph.errors.GraphRecursionError`, `graph.get_graph().draw_mermaid()` (네트워크 없음)
	- 가짜 모델 : `langchain_core.language_models.fake_chat_models.GenericFakeChatModel(messages=iter([...AIMessage(tool_calls=[{"name","args","id"}])]))` 를 상속하고 `bind_tools` 가 자신을 돌려주게 하면 그래프에서 tool 호출 대본이 돈다 (확인)
	- `ChatGoogleGenerativeAI(model=, google_api_key=, max_retries=0, timeout=)` 는 네트워크 없이 만들어지고 `bind_tools` · `with_structured_output` 가 된다 (호출은 안 함)

### Task 1: 임베딩 감싸기와 테스트 가짜

**Files:** Create `app/rag/embeddings.py`, `tests/fakes.py`, `tests/test_embeddings.py`, `tests/test_fakes.py`; Modify `tests/conftest.py`

- [ ] 테스트 먼저 (`tests/test_embeddings.py`)
	- 키 없음 → `LLMError("GEMINI_API_KEY가 설정되지 않았습니다")`, 네트워크 호출 없음
	- `_call_embed` 를 가짜로 바꿔 : task `"document"` → `RETRIEVAL_DOCUMENT`, `"query"` → `RETRIEVAL_QUERY` 로 넘어간다; 모델은 `GEMINI_EMBED_MODEL` 빈 값이면 `gemini-embedding-001`
	- 250개 입력 → `_call_embed` 가 100 · 100 · 50 으로 3번 불린다, 순서 유지
	- 결과 벡터의 L2 노름이 1 (±1e-6)
	- 돌아온 개수가 다르면 `LLMError`; 429 예외 → 기존 한도 문구 (`llm._classify_error` 재사용)
	- 빈 목록 → `[]`, 호출 없음
	- 2000자 넘는 텍스트는 앞 2000자만 `_call_embed` 에 넘어간다
	- `tests/test_fakes.py` : `fake_embed` 같은 입력 같은 벡터, 정규화; `SAMPLE_POSTS` 로 만든 문서 중 "문맥 교환 비용" 질의의 1위가 문맥 교환 글이고 2위와 점수 차가 **0.2 이상**; 주제 밖 질의("오늘 점심 메뉴")의 최고 점수가 **0.3 미만** (이 Task 에서는 `build_chunks` + 내적으로 직접 계산, Chroma 는 Task 2)
- [ ] `conftest.py`
	- autouse 픽스처에 `embeddings._call_embed` 차단 추가 (`pytest.fail("실제 임베딩 호출 금지")`), `RAG_MIN_SCORE` · `DUP_HIGH` · `DUP_MEDIUM` · `GEMINI_EMBED_MODEL` · `RAG_INDEX_PATH` · `TOOL_LOG_PATH` · `AGENT_LOG_PATH` 환경 변수 `delenv`
	- `app` 픽스처가 `RAG_INDEX_PATH`(`tmp_path/"chroma"`) · `TOOL_LOG_PATH` · `AGENT_LOG_PATH` 를 `tmp_path` 아래로 준다 (설정 키는 Task 3 에서 생기지만 지금 넣어 둬도 무해)
- [ ] 구현 : 설계 3.1. 실제 호출 `_call_embed(texts, task_type, api_key, model) -> list[list[float]]` 은 `genai.Client(...).models.embed_content(model=..., contents=texts, config=types.EmbedContentConfig(task_type=..., output_dimensionality=768))` 의 `.embeddings[i].values`, 시간 초과는 `llm._http_options()` 재사용
- [ ] `fakes.py` (설계 3.1 "테스트용 가짜") : `FAKE_VOCAB` 키워드 사전, `fake_embed(texts, task)` (사전 단어 1칸 = 등장 횟수, 사전 밖은 마지막 칸에 0.1, 정규화, 전부 0 이면 마지막 칸 1), `SAMPLE_POSTS` (주제가 다른 손수 만든 글 4~5개, `repo.get_post` 와 같은 dict 형태, 1번은 "프로세스와 스레드 문맥 교환 비용" 주제), `fake_generate_factory(reply)`
- **통과 조건 :** 위 테스트와 기존 테스트 전부 통과, 실제 네트워크 호출 없음
- **테스트 :** `.venv/Scripts/python -m pytest -q`
- 커밋 `feat: Gemini 임베딩 감싸기와 테스트용 가짜 임베딩`

### Task 2: Chroma 색인 · top-k 검색 · 색인 스크립트

**Files:** Create `app/rag/store.py`, `scripts/build_index.py`, `tests/test_store.py`; Modify `tests/fakes.py` (`make_index(posts, path)`, `seed_sample_posts(db_path)`)

- [ ] 테스트 먼저 (Chroma 폴더는 모두 `tmp_path` 아래)
	- `build_index(posts, fake_embed, path)` : 반환 `{posts, chunks, model, dim}`, chunk 수 = `build_chunks(posts)` 수, 컬렉션 count 같음, 컬렉션 메타데이터에 `dim` · `embed_model` · `built_at`
	- 두 번 만들면 이전 내용이 남지 않는다 (글 수를 줄여 다시 만들면 count 도 준다)
	- 클라이언트를 새로 열어도(`_client` 캐시를 비운 뒤) 검색 결과가 같다 (영구 저장)
	- 없는 폴더 · 컬렉션 없음 → `IndexMissingError` 와 설계 3.2 문구 전체 일치, 없는 폴더가 새로 생기지 않는다
	- 질의 벡터 길이가 `dim` 과 다르면 `IndexMismatchError` 와 설계 3.2 문구 전체 일치
	- `search` : score = 1 - distance, 점수 내림차순, 같은 글의 chunk 여러 개 → 그 글은 한 번(최고 점수 chunk), `k` 개까지, hit 키 `{post_id, title, tags, score, chunk_id, text}`, `tags` 는 리스트
	- `SAMPLE_POSTS` 로 만든 색인에서 "문맥 교환 비용" 질의 1위가 문맥 교환 글 (Task 1 의 숫자 기준과 같게)
	- 빈 색인 → `[]`
	- `scripts/build_index.py` 의 `main(["--db", tmp_db, "--out", tmp_dir], embed=fake_embed)` 를 직접 불러 (환경 변수 시험 스위치는 두지 않는다) → stdout(capsys) 에 글 수 · chunk 수, 폴더 생성
	- 상대 `--out` 은 저장소 루트 기준 (`resolve_repo_path` 를 쓰는지 단위 테스트로 확인, 실제 저장소 경로에 쓰지 않는다)
- [ ] 구현 : 설계 3.2 (계획 Task 0b 의 Chroma API).
- [ ] `tests/fakes.py` 에 `make_index(posts, path) -> dict` (fake_embed 로 `build_index`), `seed_sample_posts(db_path)` (`SAMPLE_POSTS` 를 `repo.create_post` · `add_comment` 로 DB 에 넣음)
- **통과 조건 :** 위 테스트 통과, 기존 테스트 통과
- **테스트 :** `.venv/Scripts/python -m pytest -q`
- 커밋 `feat: Chroma 벡터 색인 저장 · top-k 검색과 색인 스크립트`

### Task 3: RAG 질의응답과 `/api/rag/ask`

**Files:** Create `app/rag/ask.py`, `app/ai_api.py`, `tests/test_rag_ask.py`; Modify `app/__init__.py` (Blueprint 등록, 설정 기본값)

- [ ] 테스트 먼저
	- `answer_question(question, index_path, embed, generate, ...)` : 문턱 이상 hit 이 있으면 `generate` 가 1번 불리고, 프롬프트에 질문 · `[글 #ID]` · 제목 · "근거가 부족합니다" 지시가 들어 있다
	- `sources` = context 에 실제로 들어간 hit 의 `[{post_id, title, score}]` (score 소수 3자리), LLM 답에 없는 ID 를 써도 sources 는 검색 결과 그대로
	- 문턱 미만뿐 → `generate` 안 불림, `answer` = `INSUFFICIENT_ANSWER` 전체 일치, `insufficient: true`, `sources: []`
	- LLM 이 "근거가 부족합니다..." 로 답하면 `insufficient: true`
	- context 4000자 상한 (긴 chunk 여러 개 → 프롬프트 context 부분이 상한 이하, 넘쳐서 빠진 hit 는 `sources` 에도 없다)
	- API : 정상 200 형태; 질문 없음 · 공백 · 501자 · `k=0` · `k=11` · JSON 아님 → 400; 색인 없음 → 503 + 문구; 색인 차원 불일치 → 503 + 문구; `LLMError` → 503 + 문구
	- API 테스트는 `app` 픽스처의 `RAG_INDEX_PATH`(tmp) 에 `make_index` 로 색인을 만들고, `embeddings.embed_texts` · `llm.generate` 를 monkeypatch
- [ ] 구현 : 설계 3.3 · 3.4. 설정 기본값 (Global Constraints 의 키, `RAG_INDEX_PATH` 기본은 `data/chroma`). `MIN_SCORE` 는 설정 `RAG_MIN_SCORE` 를 float 로 (잘못된 값이면 기본).
- **통과 조건 :** 위 테스트 통과, Review Focus 1 · 2
- **테스트 :** `.venv/Scripts/python -m pytest -q`
- 커밋 `feat: 출처가 붙는 RAG 질의응답과 /api/rag/ask`

### Task 4: AI 도우미 화면 (RAG 부분)

**Files:** Create `static/assistant.html`, `static/js/assistant.js`; Modify `app/__init__.py` (`/assistant` 라우트), `static/index.html` · `static/post.html` · `static/new.html` (nav 링크), `static/app.css`, `tests/test_pages.py`

- [ ] 테스트 먼저 (`test_pages.py`) : `/assistant` 200 HTML, 질문 입력 · "게시판에 질문" 버튼(`type="button"`) · 답변 영역 · 참고 게시글 목록 요소 id 가 있다, `assistant.js` · `api.js` 를 불러온다, 다른 세 화면에 `/assistant` 링크
- [ ] 구현 : 설계 3.5 중 RAG 부분. 버튼 → `fetchJSON("/api/rag/ask")` → 답변 · 출처 목록(`#ID 제목` 링크 `/posts/ID`, 점수) · 근거 부족 안내 · 오류 문구. 요청 중 버튼 비활성. `textContent` 만. ("Agent 에게 맡기기" 버튼은 Task 11)
- **통과 조건 :** 위 테스트 통과
- **테스트 :** `.venv/Scripts/python -m pytest -q`
- 커밋 `feat: AI 도우미 화면 (질문 · 답변 · 참고 게시글)`

### Task 5: tool 레지스트리 (pydantic 검증 · 오류 · 로그)와 `search_posts` · `get_post`

**Files:** Create `app/mcp/__init__.py`, `app/mcp/registry.py`, `app/mcp/tools.py`, `tests/test_mcp_tools.py`

- [ ] 테스트 먼저
	- 모르는 tool → `{"ok": false, "error": {"code": "unknown_tool", ...}}`
	- 검증 (pydantic strict · extra forbid) : 필수 없음 · 타입 틀림(`post_id: "1"`, `True` 도 정수 아님) · 범위 밖(`limit: 0`, `21`) · 문자열 길이 초과 · 모르는 필드 · args 가 dict 아님 → `invalid_input`, message 에 필드 이름
	- `search_posts` : 키워드(제목 · 본문 부분 일치, 대소문자 무시) · 태그 · 기간(`since` · `until` 포함 범위 — **`until` 당일 `T09:30:00` 글이 포함되는 경계 테스트 필수**, 형식 틀리면 `invalid_input`) · `limit`; 조건 하나도 없으면 `invalid_input`; 결과 최신순 필드 `{id, title, author, tags, created_at}`
	- `get_post` : 있으면 본문 · 댓글, 없으면 `not_found`
	- handler 가 예외를 던지면 `internal_error`, `call_tool` 은 예외를 밖으로 던지지 않는다
	- 로그 : 호출마다(성공 · 실패 · 검증 실패 모두) `TOOL_LOG_PATH` 에 JSON 한 줄, 키 `{ts, caller, tool, args, ok, error_code, duration_ms}`; args 문자열 200자 상한
	- `list_tools()` 가 이름 · 설명 · `input_schema`(= `model.model_json_schema()`, `type: object`, `properties`, `required`, `additionalProperties: false`)를 돌려준다
- [ ] 구현 : 설계 4.1 · 4.2. `ToolSpec(name, description, model, handler)`, `ToolContext` dataclass (문턱 필드 포함). 헬퍼 `context_from_app(app)` · `context_from_env()` 둘 다 둔다 (경로 · 문턱 + `embeddings.embed_texts` · `llm.generate` 를 지연 참조하는 람다). 두 헬퍼가 빈 값일 때 같은 기본값을 내는지 테스트
- **통과 조건 :** 위 테스트 통과, Review Focus 3
- **테스트 :** `.venv/Scripts/python -m pytest -q`
- 커밋 `feat: MCP tool 레지스트리 (pydantic 입력 검증 · 오류 응답 · 호출 로그)와 search_posts · get_post`

### Task 6: `summarize_thread` · `suggest_tags` · `detect_duplicate`

**Files:** Modify `app/mcp/tools.py`, `tests/test_mcp_tools.py`

- [ ] 테스트 먼저 (tmp Chroma 에 `make_index(SAMPLE_POSTS)` + 가짜 generate)
	- `summarize_thread` : `build_summary_prompt` 결과로 **`ctx.generate`** 1번 (`llm.generate` 를 직접 부르지 않는다), 결과 `{post_id, title, summary}`; 없는 글 `not_found`; `LLMError` → `upstream_error` + 그 문구
	- `suggest_tags` : 기존 태그 사전 안에서만, `limit` 개 이하, 중복 없음; 비슷한 글의 태그가 상위; 제목에 기존 태그 이름("RAG")이 있으면 포함; `title` 없음 · 빈 문자열도 정상; 색인 없음 → `upstream_error`
	- `detect_duplicate` : 1번 글 본문을 그대로 넣으면 level `high`, 1번이 candidates 1위; 다른 주제의 짧은 문장 → `low`; 문턱은 `ctx.dup_high` · `ctx.dup_medium` (테스트에서 ctx 값을 바꿔 경계 확인); `title` 있으면 `title + "\n\n" + body` 로 검색; 색인 없음 → `upstream_error`
- [ ] 구현 : 설계 4.2 표 (검색은 `store.search(ctx.index_path, ...)`)
- **통과 조건 :** 위 테스트 통과
- **테스트 :** `.venv/Scripts/python -m pytest -q`
- 커밋 `feat: summarize_thread · suggest_tags · detect_duplicate tool`

### Task 7: FastMCP 서버 · 메모리 클라이언트 · stdio 데모

**Files:** Create `app/mcp/server.py`, `app/mcp/client.py`, `scripts/mcp_server.py`, `scripts/mcp_demo.py`, `tests/test_mcp_server.py`

- [ ] 테스트 먼저 (프로세스 없이, `app.mcp.client.open_session(ctx, caller)` 메모리 연결, `asyncio.run`)
	- 서버 tool 목록 이름 = 레지스트리 이름 5개; 각 tool 입력 스키마의 `properties` 이름 집합 · `required` 가 레지스트리 모델 스키마와 같다 (데코레이터 서명과 pydantic 모델이 어긋나지 않음)
	- 서버 경유 `get_post` 호출 결과 JSON(`content[0].text`) 이 `call_tool` 결과와 같고 `isError` False
	- 잘못된 입력 `{"post_id": "1"}` · `{"post_id": 1, "zz": 2}` → `isError` True 이고 레지스트리와 같은 `invalid_input` JSON (FastMCP 의 느슨한 변환이 끼지 않는다)
	- 로그 caller 가 `open_session` 에 준 값 (`"mcp"` 기본)
	- `langchain_mcp_adapters.tools.load_mcp_tools(session)` 가 tool 5개를 돌려주고, `get_post` tool 을 `ainvoke({"type": "tool_call", ...})` 로 부르면 ToolMessage 본문에 같은 JSON
- [ ] 구현 : 설계 4.3, 계획 Task 0b 의 FastMCP · 메모리 연결 · stdio API. 서버는 `BoardMCP(FastMCP)` + `@server.tool` 데코레이터 5개 + `call_tool` 덮어쓰기. `scripts/mcp_server.py` 는 `context_from_env()` 로 ctx 를 만들어 stdio 로 서버 실행, stdout 출력 금지 (진단은 stderr, 로그 수준 WARNING). `scripts/mcp_demo.py` 는 SDK stdio 클라이언트로 `mcp_server.py` 를 띄워 tool 목록 · `search_posts{keyword}` · `get_post{1}` · `get_post{"x"}` 결과를 출력
- 데모는 `StdioServerParameters(env=...)` 에 `DATABASE_PATH` · `RAG_INDEX_PATH` · `TOOL_LOG_PATH` · `GEMINI_API_KEY` · `GEMINI_MODEL` · `GEMINI_EMBED_MODEL` 을 명시해 넘긴다
- 데모 스크립트 자체는 실제 DB · 색인이 필요해 자동 테스트에 넣지 않는다 (Task 12 수동 확인)
- **통과 조건 :** 위 테스트 통과
- **테스트 :** `.venv/Scripts/python -m pytest -q`
- 커밋 `feat: FastMCP 서버 (레지스트리 검증 경유) · 메모리 클라이언트 · stdio 데모`

### Task 8: Agent 상태 · 요청 분류 (LLM 라우터 + 규칙) · 가짜 채팅 모델

**Files:** Create `app/agent/__init__.py`, `app/agent/state.py`, `app/agent/intent.py`, `app/agent/chat_model.py`, `tests/test_agent_intent.py`; Modify `tests/fakes.py` (`FakeToolModel`), `tests/conftest.py` (`make_chat_model` 차단)

- [ ] 테스트 먼저
	- 규칙 분류 `classify_rules(request, draft, mode, post_id)` : 설계 5.1 순서대로 매개변수 테스트
		- 과제 예시 : "프로세스와 스레드 차이를 설명한 글을 찾아줘" → `rag_qa`, "이 질문을 새 글로 올려도 될까?" → `duplicate_check`, "제목과 태그를 추천해줘" → `writing_help`, "#3 게시글 댓글 흐름을 정리해줘" → `thread_summary` + `post_id=3`, "3번 글 요약해줘" → `thread_summary` + 3, "이 게시글 댓글 흐름을 정리해줘" + `post_id=7` 칸 → `thread_summary` + 7, 칸 없이 → `thread_summary` + `None`, draft 본문 + `mode="check"` → `check_draft`
		- 오분류 방지 : "프로세스 스레드 차이 정리한 글 추천해줘" → `rag_qa`, "제목에 TCP 들어간 글 찾아줘" → `rag_qa`, "TCP 관련 글이 이미 있나요?" → `rag_qa`
		- 결과에 `matched`(맞은 키워드)
	- `extract_keyword(request)` (설계 5.1) : "프로세스와 스레드 차이를 설명한 글을 찾아줘" → "프로세스", 불용어만 있으면 None
	- LLM 라우터 `route(state, model)` (classify 노드 본체)
		- `mode="check"` + draft 본문 → 모델을 부르지 않고 `check_draft`, `route_source="mode"`
		- 가짜 모델이 `RouteDecision(intent="duplicate_check")` 를 주면 그 유형, `route_source="llm"`, 구조화 출력 1회
		- `post_id` 칸이 있으면 LLM 이 준 번호보다 칸이 우선
		- 가짜 모델이 예외를 던지거나 스키마에 안 맞는 값 → 규칙 분류 결과, `route_source="rules"`, `failures` 에 "요청 분류 LLM 실패, 규칙으로 분류: ..."
		- 모델이 None (키 없음) → 규칙 분류 + 같은 실패 기록
	- `FakeToolModel` 자체 : 대본 순서대로 `AIMessage` · 구조화 결과 · 예외를 돌려주고, `bind_tools` 뒤에도 같은 대본, 호출 기록이 남는다
	- `make_chat_model()` : 키 없음 → `LLMError("GEMINI_API_KEY가 설정되지 않았습니다")`; (conftest 차단을 풀고) 키가 있으면 `ChatGoogleGenerativeAI` 인스턴스, 모델 이름은 `llm.current_model()`, `max_retries=0` (네트워크 호출 없음)
- [ ] 구현 : 설계 5.1 · 5.5 (모델 부분). `AgentState` TypedDict (설계 5.1 칸), `RouteDecision` pydantic 모델
- **통과 조건 :** 위 테스트 통과
- **테스트 :** `.venv/Scripts/python -m pytest -q`
- 커밋 `feat: Agent 상태와 요청 분류 (LLM 라우터 · 키워드 대체)`

### Task 9: LangGraph 그래프 — tool 선택 · 가드레일 실행 · 결과 확인 · 로그

**Files:** Create `app/agent/graph.py`, `scripts/agent_graph.py`, `tests/test_agent_graph.py`

- [ ] 테스트 먼저 (가짜 모델 대본 + 실제 MCP 메모리 연결 + tmp DB `seed_sample_posts` + tmp Chroma `make_index(SAMPLE_POSTS)` + 가짜 generate). compose 노드는 이 Task 에서 최소 형태(상태를 그대로 결과로)로 두고 Task 10 에서 채운다
	- 그래프 모양 : 노드 집합 `{classify, select_tool, run_tools, check_result, compose}`, 간선이 설계 5.0 그림과 같다 (`get_graph()` 의 nodes · edges 로 확인); `scripts/agent_graph.py` 의 `main()` 이 mermaid 를 stdout 에 출력 (capsys)
	- 가짜 모델이 `get_post{post_id:1}` 를 부른 뒤 끝 → `tools_used == ["get_post"]`, steps 1개, tool 이 **MCP 를 거쳐** 불림 (tool 로그 caller `"agent"`)
	- Review Focus 4 : 같은 (tool, args) 를 계속 내는 대본 → 두 번째부터 실행 안 됨, `failures` 에 "같은 호출 반복 차단: get_post", 차단도 1 step, `max_steps`(6) 에서 끝나고 "최대 반복(6회)에 도달해 멈췄습니다"
	- 인자를 바꿔 같은 tool 을 4번 → 4번째 차단 ("tool 별 상한(3회) 차단: ...")
	- tool 실패 (`get_post{post_id: 999}`) → `failures` 에 `"get_post: <message>"`, 다음 `select_tool` 에 넘어간 messages 에 그 실패 ToolMessage 가 있다 (가짜 모델 호출 기록으로 확인)
	- 규칙 보충 : 대본이 tool 호출 없이 바로 끝내는 `writing_help` → `suggest_tags` 가 규칙으로 불리고 step 에 `source: "rules"`; `select_tool` 의 모델이 예외 → "tool 선택 LLM 실패: ..." + 규칙 보충; 보충은 한 번만
	- `check_draft` 규칙 보충 : `detect_duplicate` · (min_score 이상 후보) `get_post` · `suggest_tags` 가 불린다
	- `rag_ask` tool : 가짜 모델이 `rag_ask{question}` 을 부르면 `answer_question` 결과 JSON 이 ToolMessage 로 온다
	- `tools_used` 순서 유지 · 중복 없음 · 차단된 호출은 넣지 않음
	- `recursion_limit` 안전망 : 작은 값으로 돌려 `GraphRecursionError` 를 일으켜도 실행 함수가 예외 없이 결과를 돌려주고 `failures` 에 "그래프 반복 상한 초과"
	- 로그 : `AGENT_LOG_PATH`(tmp) 에 노드마다 한 줄 + `kind: "final"` 한 줄, 모두 같은 `run_id`; 5000자 draft 를 넘겨도 로그의 args · 요청은 200자 이하
- [ ] 구현 : 설계 5.0 · 5.2. `build_graph(tools, model, ctx, max_steps=6)` + `async def run_graph(request, draft, mode, post_id, ctx, model, max_steps=6) -> state` (MCP 세션은 `open_session(ctx, caller="agent")` + `load_mcp_tools`, 여기에 `rag_ask` 를 더한다). `create_react_agent` · `ToolNode` 는 쓰지 않는다 (노드를 직접 쓴다)
- **통과 조건 :** 위 테스트 통과, Review Focus 4
- **테스트 :** `.venv/Scripts/python -m pytest -q`
- 커밋 `feat: LangGraph Agent 그래프 (tool 선택 · 반복 차단 · tool 별 상한 · 실패 기록 · 실행 로그)`

### Task 10: 최종 답변 작성과 진입점

**Files:** Create `app/agent/compose.py`, `app/agent/run.py`; Modify `app/agent/graph.py` (compose 노드 연결); Create `tests/test_agent_compose.py`

- [ ] 테스트 먼저 (Task 9 와 같은 준비, 실제 그래프 · 실제 MCP 메모리 연결)
	- 유형 5가지 각각 대본으로 돌려 `result` 형태가 설계 5.3 표와 같다
	- `check_draft` : 기존 글과 거의 같은 초안 → `recommendation: "comment"`, `target_post_id` = 그 글; 새 주제 → `"new_post"`; `related_posts` 에 `min_score` 이상 후보만, 점수 · 제목 · 댓글 수; `suggested_tags`; `improved_title` = 구조화 출력의 값
	- `thread_summary` 에 post_id 없음 → `search_posts(keyword=핵심어)`, 실패 이유 "게시글 번호가 필요합니다" 와 후보 목록이 답변에
	- `rag_qa` 에서 `rag_ask` 실패 (색인 없음) → `search_posts` 결과가 `candidates`, 답변에 실패 이유
	- compose LLM 이 예외 · 스키마에 안 맞는 값 → 대체 제목(초안 제목, 없으면 본문 첫 줄 40자) + `failures` 에 "답변 작성 LLM 실패: ..." (Review Focus 5)
	- 모든 `answer` 끝에 `사용한 tool: ...` 줄, 실패 있으면 `실패한 단계: ...` 줄
	- `result` 의 글 ID 는 tool 결과에서만 온다 (가짜 모델 메시지에 없는 ID 를 섞어도 결과에 안 들어감)
	- `run_request(request, draft, mode, post_id, ctx, model=fake)` 결과 키 `{run_id, intent, route_source, answer, tools_used, failures, steps, result}`; `model=None` 이고 `make_chat_model` 이 `LLMError` 면 규칙 분류 · 규칙 보충 · 대체 답변으로 끝난다 (예외 없음)
- [ ] 구현 : 설계 5.3 · 5.4 · 5.5
- **통과 조건 :** 위 테스트 통과, Review Focus 5
- **테스트 :** `.venv/Scripts/python -m pytest -q`
- 커밋 `feat: Agent 최종 답변 작성 (유형별 결과 · 대체 답변)과 run_request 진입점`

### Task 11: `/api/agent/run` 과 "AI로 점검" · Agent 화면

**Files:** Modify `app/ai_api.py`, `static/new.html`, `static/js/new.js`, `static/assistant.html`, `static/js/assistant.js`, `static/app.css`; Create `tests/test_agent_api.py`; Modify `tests/test_pages.py`

- [ ] 테스트 먼저 (`chat_model.make_chat_model` 을 가짜 모델을 돌려주게 monkeypatch)
	- API : 정상 → 200, 결과 키 설계 5.4; `request` 없음 · 1001자 · draft 가 객체 아님 · mode 가 `"check"` 아닌 값 · `post_id` 가 정수 아님 · 0 → 400; `mode: "check"` 인데 draft 본문 없음 → 400; 모델이 모든 호출에서 예외를 던져도 200 + `failures`; `make_chat_model` 이 `LLMError` 여도 200; 테스트 뒤 저장소 `data/logs/` 에 파일이 생기지 않는다 (로그는 tmp)
	- 과제 예시 입력("프로세스와 스레드 차이를 공부했는데 문맥 교환 비용이 아직 헷갈립니다. 이 질문을 게시판에 올려도 될까요?")을 draft 본문으로 `mode: "check"` → 결과에 `duplicate` · `related_posts` · `recommendation` · `improved_title` · `suggested_tags` · `tools_used` 모두 있음, `related_posts` 1위가 `SAMPLE_POSTS` 의 문맥 교환 글
	- 화면 : `/new` 에 "AI로 점검" 버튼과 결과 패널 · 제목 적용 · 태그 적용 버튼 id, 세 버튼 모두 `type="button"`, 저장 버튼은 `type="submit"`, `new.js` 가 저장 버튼을 `button[type=submit]` 로 고른다 (정적 문자열 확인); `/assistant` 에 "Agent 에게 맡기기" 버튼과 대상 글 번호 · 초안 입력칸 · tool 목록 · 실패 영역 id
- [ ] 구현 : 설계 5.6 · 3.5 Agent 부분 (`post_id` 칸 포함). 점검 요청의 `request` 는 화면이 "이 초안을 점검해줘" 로 채운다. 요청 중 버튼 비활성, 오류 문구 표시, `textContent` 만
- **통과 조건 :** 위 테스트 통과
- **테스트 :** `.venv/Scripts/python -m pytest -q`
- 커밋 `feat: /api/agent/run 과 글쓰기 화면 AI로 점검`

### Task 12: 실제 키로 확인 · 문턱 맞추기 · 흐름 설명 (하네스 뒤, Claude Code · 사용자)

- [ ] `scripts/build_index.py` 실행 (실제 임베딩, 호출 1~2번)
- [ ] 문턱 확인 : seed 글 제목 몇 개로 `/api/rag/ask` · `detect_duplicate` 점수를 보고, 무관한 질문("오늘 점심 메뉴")이 근거 부족, 과제 예시 초안이 1번 글과 high/medium, **다른 주제 초안 1~2개는 low** 가 되도록 `RAG_MIN_SCORE` · `DUP_HIGH` · `DUP_MEDIUM` 기본값을 정한다 (바꾸면 한 줄 수정 + 커밋). 같은 글 본문이 high 에 못 닿으면 설계 0.1 Q1+ 를 사용자에게 올린다
- [ ] `scripts/mcp_demo.py` 실행 결과 확인
- [ ] 브라우저 : AI 도우미 질문 2개, Agent 요청 4유형, 글쓰기 "AI로 점검" 시나리오 (과제 10절 예시)
- [ ] `docs/flow/day3-5.md` 흐름 설명 (질문 → 임베딩 → top-k → context → 답 / tool 호출 길 / Agent 단계 로그 예시) 와 README 실행 방법 · 환경 변수 추가
- [ ] 독립 검증 (AI_ROLES : 구현이 Codex → opus-critic 또는 새 Codex 스레드), 전체 테스트는 검증자가 한 번

### Task 13: README 마무리 (자리만, 과제 4 · 12절)

- 테스트 질문 5개와 실행 결과, 통합 시나리오 결과, RAG · MCP · Agent 설명, 배운 점 · 한계. 범위는 Task 12 뒤 따로 정한다.

## 예상 순서와 의존

`0 → 1 → 2 → 3 → 4` (RAG), `5 → 6 → 7` (MCP, 6 은 2 필요), `8 → 9 → 10 → 11` (Agent, 9 는 3 · 7, 10 은 6 필요), `12`.
하네스는 1 → 11 을 번호 순으로 돌린다 (11개 Task).
