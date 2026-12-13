# Day 3 · RAG 질의응답

[전체 구현 문서](overview.md) · 이전 : [Day 2](day2-llm-rag-prep.md) · 다음 : [Day 4](day4-mcp-tools.md)

## 목표

과제 11절 Day 3 : RAG 질의응답 구현.
완료 기준은 "질문에 관련 게시글과 출처 있는 답변이 나온다" 이다. 과제 7절의 필수 항목(embedding · top-k 검색 · context · 출처 ID 와 제목 · 근거 부족 답변)과 AI 도우미 화면이 여기에 들어간다.

## 구현한 것

- Gemini 임베딩 감싸기 `embed_texts(texts, task)` : 문서는 `RETRIEVAL_DOCUMENT`, 질문은 `RETRIEVAL_QUERY`, 768차원을 요청(`output_dimensionality=768`, 돌려받은 차원은 따로 검사하지 않음), 길이 1로 정규화 (`app/rag/embeddings.py`)
- Chroma 색인 `build_index` 와 검색 `search` (`app/rag/store.py`), 색인 스크립트 `scripts/build_index.py`
- 질의응답 `answer_question` (`app/rag/ask.py`) : 점수 문턱 · context 4,000자 상한 · 출처 · 근거 부족
- `POST /api/rag/ask` (`app/ai_api.py` 의 `rag_ask`)
- AI 도우미 화면 `/assistant` : 질문 입력 · 답변 · 참고 게시글 (`static/assistant.html` · `static/js/assistant.js`)
- 기본 문턱을 실측 점수로 0.67 로 조정 (`MIN_SCORE`)

## 관련 파일

| 파일 | 역할 |
|---|---|
| `app/rag/embeddings.py` | `DEFAULT_EMBED_MODEL = "gemini-embedding-001"`, `MAX_EMBED_CHARS = 2000`, 100개씩 묶어 호출, `embed_texts` |
| `app/rag/store.py` | `build_index` · `search`, 오류 `IndexMissingError` · `IndexMismatchError` |
| `app/rag/ask.py` | `MIN_SCORE = 0.67` · `MAX_CONTEXT_CHARS = 4000` · `INSUFFICIENT_ANSWER` · `answer_question` |
| `app/ai_api.py` | `rag_ask` 입력 검사 · `_min_score` (설정값이 숫자가 아니면 기본값) |
| `scripts/build_index.py` | `--db` · `--out` (기본 `RAG_INDEX_PATH` 또는 `data/chroma`) |
| `static/assistant.html` · `static/js/assistant.js` | `ask-btn` → `/api/rag/ask` → 답변과 `#ID 제목 · 점수` 목록 |
| `tests/fakes.py` | 테스트용 가짜 임베딩 (Gemini 를 부르지 않음) |

## 로직 흐름

### 색인 만들기

```mermaid
flowchart TD
    A["scripts/build_index.py"] --> B{"DB 파일이 있나"}
    B -->|"없음"| X["DB 파일이 없습니다 · 종료 코드 1"]
    B -->|"있음"| C["list_posts_full"]
    C --> D["build_chunks (Day 2 와 같은 함수)"]
    D --> D2{"chunk 가 있나"}
    D2 -->|"없음"| G0["빈 posts 컬렉션만 새로 만들기"]
    G0 --> I
    D2 -->|"있음"| E["embed_texts(texts, 'document')"]
    E --> F{"벡터 개수 · 차원이 맞나"}
    F -->|"아니오"| X2["ValueError → 스크립트가 출력 후 종료 코드 1"]
    F -->|"예"| G["기존 posts 컬렉션 지우고 새로 만들기<br/>cosine · embed_model · dim · built_at"]
    G --> H["collection.add (ids · 벡터 · 문서 · post_id/title/chunk_index, 태그가 있으면 tags)"]
    H -->|"중간 실패"| X3["컬렉션 지우고 예외"]
    H --> I["게시글 N개 → chunk M개 (모델 ...)"]
```

- Chroma 기본 임베딩 함수는 쓰지 않는다 (`embedding_function=None`). Gemini 벡터를 직접 넣는다.
- 색인은 만든 시점의 스냅샷이다. 글이나 댓글을 추가하면 이 스크립트를 다시 돌려야 검색에 반영된다.

### 질문 → 답변

```mermaid
sequenceDiagram
    participant B as assistant.js
    participant A as ai_api.rag_ask
    participant Q as ask.answer_question
    participant E as embed_texts
    participant S as store.search
    participant L as llm.generate
    B->>A: POST /api/rag/ask {question}
    A->>A: 질문 필수 · 500자 이하 · k 는 1~10 정수 (기본 5)
    A->>Q: answer_question(question, index, embed, generate, k, min_score)
    Q->>E: embed_texts([question], "query")
    Q->>S: search(index, vector, k)
    S-->>Q: 글마다 최고 점수 chunk 하나, 최대 k개
    Q->>Q: 문턱 · context 상한으로 근거 고르기
    alt 근거 없음
        Q-->>A: 근거 부족 답변, sources []
    else 근거 있음
        Q->>L: 근거 + 질문 프롬프트
        L-->>Q: 답변
        Q-->>A: answer · sources · insufficient
    end
    A-->>B: JSON (색인 없음 · 벡터 차원 불일치 · LLMError 는 503)
```

### `search` 의 top-k

```mermaid
flowchart TD
    A["search(path, vector, k)"] --> B{"색인 폴더 · 컬렉션이 있나"}
    B -->|"없음"| X1["IndexMissingError"]
    C{"질문 벡터 길이 = 색인 dim 인가"}
    C -->|"아니오"| X2["IndexMismatchError (Chroma 의 InvalidArgumentError 도 같은 오류로 바꿈)"]
    B -->|"있음"| B2{"컬렉션이 비었거나 k <= 0 인가"}
    B2 -->|"예"| Z["[] 반환"]
    B2 -->|"아니오"| C
    C -->|"예"| D["Chroma query : 이웃 min(k*4, 전체) 개"]
    D --> E["거리 오름차순으로 보면서 같은 글의 두 번째 chunk 는 건너뛰기"]
    E --> F["score = 1 - distance, 글 k개가 모이면 멈춤"]
```

- 한 글이 여러 chunk 로 나뉘어도 결과에는 글 하나가 한 번만 나온다. 그래서 이웃을 `k*4` 개 넉넉히 가져온다. 글별 점수는 그 이웃 안에서의 최고 점수다.

### 근거 고르기 (`answer_question`)

```mermaid
flowchart TD
    A["hits 를 점수 순서대로"] --> B{"score < min_score ?"}
    B -->|"예"| C["건너뛰기"]
    B -->|"아니오"| D["블록 = [글 #ID] 제목 + chunk 본문"]
    D --> E{"context 가 4,000자를 넘나"}
    E -->|"예"| F["멈춤"]
    E -->|"아니오"| G["context 에 추가, sources 에 post_id · title · score"]
    C --> A
    G --> A
    F --> H{"context 가 비었나"}
    A -->|"끝"| H
    H -->|"예"| I["LLM 을 부르지 않고 근거 부족 답변"]
    H -->|"아니오"| J["LLM : 근거만 사용 · 문장 끝 (글 #ID) · 못 하면 '근거가 부족합니다' 로 시작"]
    J --> K["insufficient = 답변이 '근거가 부족합니다' 로 시작하는가"]
```

- 출처(`sources`)는 실제로 context 에 넣은 글에서만 만든다. 화면의 참고 글과 LLM 이 본 근거가 같다.
- 문턱은 `RAG_MIN_SCORE` 설정, 비어 있으면 0.67 이다. 실측 기록은 [docs/flow/day3-5.md](../flow/day3-5.md) 의 "실제 실행 기록" 에 있다.

## 실행 · 확인 방법

`.env` 에 `GEMINI_API_KEY` 를 넣고, 글이 들어 있는 DB 를 Day 1 의 `scripts/seed.py` 로 먼저 만든다 (DB 파일이 없으면 `build_index.py` 는 종료 코드 1).

```powershell
.venv/Scripts/python scripts/build_index.py
.venv/Scripts/python run.py
```

- `http://127.0.0.1:5000/assistant` 에서 질문을 넣고 **게시판에 질문** 을 누른다. 답변과 `#ID 제목` · `점수` 목록이 보인다.
- 게시판과 무관한 질문(예 : "오늘 점심 메뉴")은 문턱을 넘는 근거가 없으면 "근거가 부족합니다. 관련 게시글을 찾지 못했습니다." 와 빈 목록이 나온다. 근거가 context 에 들어갔는데 LLM 이 "근거가 부족합니다" 로 시작해 답하면 `insufficient` 는 참이고 `sources` 는 그대로 남는다.
- API 로 직접 확인 (PowerShell 의 `curl` 은 `Invoke-WebRequest` 별칭이라 `Invoke-RestMethod` 를 쓴다)

```powershell
$body = [Text.Encoding]::UTF8.GetBytes('{"question": "프로세스와 스레드의 문맥 교환 비용은 왜 다른가요?"}')
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:5000/api/rag/ask -ContentType "application/json; charset=utf-8" -Body $body
```

- 관련 테스트

```powershell
.venv/Scripts/python -m pytest -q tests/test_embeddings.py tests/test_fakes.py tests/test_store.py tests/test_rag_ask.py
```

## 관련 커밋

| 커밋 | 내용 |
|---|---|
| `ffc31cb` · `6eaccde` · `cf21603` | RAG · MCP · Agent 설계와 구현 계획, 검토 반영, 현업안(Chroma · FastMCP · LangGraph)으로 수정 |
| `5241b67` | Gemini 임베딩 감싸기와 테스트용 가짜 임베딩 |
| `c828986` | Chroma 벡터 색인 저장 · top-k 검색과 색인 스크립트 |
| `eea431f` | 출처가 붙는 RAG 질의응답과 `/api/rag/ask` |
| `af625b7` | AI 도우미 화면 (질문 · 답변 · 참고 게시글) |
| `23ddcc7` | 실측 점수로 RAG 기본 문턱을 0.67 로 조정 |

설계 · 계획 : `docs/superpowers/specs/2026-12-12-rag-mcp-agent-design.md` 3절 · `docs/superpowers/plans/2026-12-12-rag-mcp-agent.md`
