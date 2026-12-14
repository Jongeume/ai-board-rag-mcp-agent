# Day 2 · LLM API 연결과 RAG 준비

[전체 구현 문서](overview.md) · 이전 : [Day 1](day1-board.md) · 다음 : [Day 3](day3-rag-qa.md)

## 목표

과제 11절 Day 2 : LLM API 연결과 RAG 준비.
완료 기준은 "단순 LLM 호출이 되고, 게시글을 RAG 문서로 변환한다" 이다.

## 구현한 것

- Gemini 호출 감싸기 `generate(prompt)` (`app/llm.py`). 실패는 모두 `LLMError` 하나로 바꾼다.
- 상세 화면의 **AI 요약** 버튼과 `POST /api/posts/<id>/summary` (`app/posts.py` 의 `summary`)
- 요약 프롬프트 `build_summary_prompt` : `질문 요지:` · `댓글 흐름:` · `결론:` 세 줄 형식 (`app/summary.py`)
- 연결 확인 스크립트 `scripts/llm_smoke.py`
- RAG 문서 변환 `post_to_document` 와 chunk 분할 `chunk_text` · `build_chunks` (`app/rag/documents.py`)
- JSONL 내보내기 `export_chunks` (`app/rag/export.py`)와 `scripts/build_docs.py`

## 관련 파일

| 파일 | 역할 |
|---|---|
| `app/llm.py` | `DEFAULT_MODEL = "gemini-3.1-flash-lite"`, `current_model` · `generate` · `_classify_error` · `TIMEOUT_SECONDS = 30` |
| `app/summary.py` | `build_summary_prompt` · `summarize_post` |
| `app/posts.py` | `summary` : 글 조회 → 요약, `LLMError` 면 503 |
| `static/js/post.js` | `summary-btn` 클릭 → "요약 중…" → 결과 또는 오류 문구 |
| `scripts/llm_smoke.py` | 모델 이름 출력 후 `generate("한 문장으로 자기소개해 줘")` |
| `app/rag/documents.py` | `post_to_document` · `chunk_text` · `build_chunks` |
| `app/rag/export.py` | `export_chunks` : DB 의 모든 글 → chunk → JSONL (임시 파일에 쓰고 바꿔치기) |
| `app/repo.py` | `list_posts_full` : 모든 글을 댓글 · 태그까지 읽기 |
| `scripts/build_docs.py` | `--db` · `--out` (기본 `data/rag_docs.jsonl`) · `--size` · `--overlap` |

## 로직 흐름

### AI 요약

```mermaid
sequenceDiagram
    participant B as post.js
    participant P as posts.summary
    participant S as summary.py
    participant L as llm.generate
    participant G as Gemini
    B->>P: POST /api/posts/<id>/summary
    P->>P: get_post (없으면 여기서 404 로 끝)
    P->>S: summarize_post(post)
    S->>S: build_summary_prompt (제목 · 태그 · 본문 · 댓글)
    S->>L: generate(prompt)
    L->>G: generate_content (30초 제한)
    G-->>L: text
    L-->>S: 요약 문자열
    S-->>P: 요약 문자열
    P-->>B: {"summary": ...} (도중 LLMError 면 503 + error)
```

### `generate` 의 분기

```mermaid
flowchart TD
    A["generate(prompt)"] --> B{"GEMINI_API_KEY 가 있나"}
    B -->|"없음"| X1["LLMError : GEMINI_API_KEY가 설정되지 않았습니다"]
    B -->|"있음"| C["_call_gemini(prompt, key, current_model())"]
    C -->|"예외"| D["_classify_error"]
    D --> D1["code 429 : 무료 호출 한도를 넘었습니다 ..."]
    D --> D2["시간 초과 : Gemini 응답이 30초 안에 오지 않았습니다"]
    D --> D3["그 밖 : Gemini 호출 실패: 예외 (200자까지)"]
    C -->|"응답"| E{"빈 응답인가"}
    E -->|"예"| X2["LLMError : Gemini가 빈 응답을 돌려주었습니다"]
    E -->|"아니오"| F["문자열 반환"]
```

- 모델은 `GEMINI_MODEL` 환경 변수, 비어 있으면 `gemini-3.1-flash-lite` 다.
- 요약 API 는 `LLMError` 를 503 + `{"error": 문구}` 로 바꾼다. 화면은 그 문구를 그대로 보여 준다.

### 게시글 → RAG 문서 → chunk

```mermaid
flowchart TD
    A["list_posts_full : 글 + 태그 + 댓글"] --> B["post_to_document"]
    B --> B1["header = 제목 + 태그"]
    B --> B2["content = 본문 + 댓글 목록"]
    B2 --> C["chunk_text(content, size=500, overlap=100)"]
    C --> W{"공백뿐인가"}
    W -->|"예"| W0["[] (chunk 없음)"]
    W -->|"아니오"| D{"content 가 size 이하인가"}
    D -->|"예"| E["chunk 하나"]
    D -->|"아니오"| F["빈 줄로 문단 나누기 → 문단을 size-overlap-2 길이 조각으로"]
    F --> G["조각을 size 까지 이어 붙이기<br/>같은 문단은 구분자 없이, 다른 문단은 빈 줄"]
    G --> H["넘치면 chunk 를 끊고, 앞 chunk 끝 overlap 글자를 다음 chunk 앞에"]
    E --> I["build_chunks : header + 빈 줄 + chunk, id = 글ID-순번"]
    H --> I
    I --> J["export_chunks : JSONL 한 줄에 chunk 하나"]
```

- 제목과 태그는 chunk 마다 앞에 붙는다. 그래서 본문 뒤쪽 chunk 도 어떤 글인지 검색에 드러난다.
- `chunk_text` 는 `overlap` 이 0 이상이고 `size - 2` 보다 작아야 한다. 아니면 `ValueError`.
- 이 chunk 함수는 Day 3 의 색인(`app/rag/store.py` 의 `build_index`)에서도 그대로 쓴다.

## 실행 · 확인 방법

`.env` 에 `GEMINI_API_KEY` 를 넣고, `build_docs.py` 가 읽을 DB 를 Day 1 의 `scripts/seed.py` 로 먼저 만든다 (DB 파일이 없으면 종료 코드 1).

```powershell
.venv/Scripts/python scripts/llm_smoke.py
.venv/Scripts/python scripts/build_docs.py
```

- `llm_smoke.py` : `모델: 이름` 을 출력하고 "한 문장으로 자기소개해 줘" 를 보낸다. 비어 있지 않은 응답이면 출력하고 종료 코드 0, `LLMError` 면 문구와 종료 코드 1 (응답 언어 · 문장 수는 검사하지 않는다).
- `build_docs.py` : `게시글 N개 → chunk M개` 를 출력하고 `data/rag_docs.jsonl` 을 쓴다.
- 브라우저 : 댓글이 있는 글의 상세 화면에서 **AI 요약**. 키가 없으면 "GEMINI_API_KEY가 설정되지 않았습니다" 가 보인다.
- 수동 확인표 B6 · B7 · G1 은 [docs/flow/day1-2.md](../flow/day1-2.md) 에 있다.
- 관련 테스트 (가짜 Gemini 로 돈다)

```powershell
.venv/Scripts/python -m pytest -q tests/test_llm.py tests/test_summary_api.py tests/test_documents.py tests/test_export.py
```

## 관련 커밋

| 커밋 | 내용 |
|---|---|
| `413aa75` | Gemini 연결과 AI 요약 |
| `4d05e64` | RAG 문서 · chunk 와 내보내기, 흐름 설명 (`docs/flow/day1-2.md`) |
| `c7be2d6` | 독립 검증 지적 반영 (스크립트 경로 등, Day 1 과 같은 커밋) |
| `b19e94f` | 스크립트 상대 경로 통합 테스트 (`tests/test_export.py`) |

설계 · 계획 : `docs/superpowers/specs/2026-12-11-board-day1-2-design.md` · `docs/superpowers/plans/2026-12-11-board-day1-2.md`
