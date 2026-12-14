# Day 1 · 게시판 웹앱 기본 구현

[전체 구현 문서](overview.md) · 다음 : [Day 2](day2-llm-rag-prep.md)

## 목표

과제 11절 Day 1 : 게시판 웹앱 기본 구현.
완료 기준은 "목록 · 상세 · 작성 · 댓글 API 와 화면이 동작한다" 이다.

## 구현한 것

- SQLite 스키마 : `posts` · `comments` · `tags` · `post_tags` 네 테이블 (`app/db.py` 의 `_recreate_tables`)
- 게시글 · 댓글 저장소 함수 : `create_post` · `add_comment` · `list_posts` · `get_post` (`app/repo.py`)
- 게시판 API (`app/posts.py`, Blueprint `posts`, 접두어 `/api/posts`)

| 메서드와 경로 | 함수 | 성공 | 실패 |
|---|---|---|---|
| `GET /api/posts` | `index` | `{"posts": [...]}` (글마다 `comment_count` 포함) | — |
| `GET /api/posts/<id>` | `detail` | 글 + `tags` + `comments` | 404 "게시글을 찾을 수 없습니다" |
| `POST /api/posts` | `create` | 201 + 저장된 글 | 400 : JSON 객체 아님 · "제목과 본문은 필수입니다" · 작성자 타입 · 태그 형식 |
| `POST /api/posts/<id>/comments` | `create_comment` | 201 + 댓글 | 404 (글 없음, JSON 을 읽기 전에 검사) · 400 : JSON 객체 아님 · "댓글 내용은 필수입니다" · 작성자 타입 |

- 화면 4개를 정적 파일로 제공 (`app/__init__.py` 의 `create_app`) : `/` · `/posts/<id>` · `/new` (+ Day 3 에 `/assistant`)
- seed 데이터 : `seed/posts.json` 에 글 30개 · 댓글 22개. `app/seed.py` 의 `load_seed_file` 이 형식을 검사하고 `seed_database` 가 넣는다
- `/api` 아래 404 · 405 · 500 은 JSON `{"error": ...}` 로 바꿔 돌려준다 (`handle_http_error` · `handle_unexpected_error`)

## 관련 파일

| 파일 | 역할 |
|---|---|
| `app/__init__.py` | `create_app` : 설정 · DB 준비 · Blueprint 등록 · 화면 경로 · API 오류 처리 |
| `app/db.py` | `connect` · `init_db` · `get_db` · `default_db_path` · `resolve_repo_path` |
| `app/repo.py` | `normalize_tags` · `create_post` · `add_comment` · `list_posts` · `get_post` · `list_posts_full` |
| `app/posts.py` | 게시판 API, 입력 검사 `read_json_object` · `require_text` · `read_author` |
| `app/seed.py` · `scripts/seed.py` | seed 파일 검사와 DB 넣기 (`--reset` · `--today` · `--db`) |
| `static/index.html` · `static/js/list.js` | 목록 화면 |
| `static/post.html` · `static/js/post.js` | 상세 · 댓글 화면 |
| `static/new.html` · `static/js/new.js` | 작성 화면 |
| `static/js/api.js` | `fetchJSON` : fetch 후 JSON 을 읽는다. HTTP 실패면 서버의 `error` 문구로 예외, 연결 실패 · JSON 파싱 실패 · (HTTP 실패인데) `error` 키 없음은 자체 문구("서버에 연결할 수 없습니다" · "서버 응답을 읽을 수 없습니다 (HTTP 상태)") |
| `run.py` | `create_app().run(debug=False)` |

## 로직 흐름

### 앱 시작

```mermaid
flowchart TD
    A["run.py"] --> B["create_app"]
    B --> C["load_dotenv · 설정 읽기"]
    C --> D{"posts 테이블이 있나"}
    D -->|"없음"| E["init_db : 테이블 4개 만들기"]
    D -->|"있음"| F["그대로 사용"]
    E --> G["Blueprint 등록 · 화면 경로 · 오류 처리"]
    F --> G
```

- DB 경로는 `DATABASE_PATH` 환경 변수, 비어 있으면 `instance/board.db` 다. 상대 경로는 저장소 루트 기준으로 푼다 (`resolve_repo_path`).
- 테이블 확인과 생성은 `BEGIN IMMEDIATE` 트랜잭션 안에서 해, 동시에 앱을 켜도 서로 지우지 않는다.

### 화면 → API → DB

```mermaid
sequenceDiagram
    participant B as 브라우저 (list.js · post.js · new.js)
    participant P as app/posts.py
    participant R as app/repo.py
    participant D as SQLite
    B->>P: fetchJSON("/api/posts...")
    P->>R: list_posts / get_post<br/>작성은 create_post 뒤 get_post<br/>댓글은 먼저 get_post 로 글 확인 뒤 add_comment
    R->>D: SQL
    D-->>R: 행
    R-->>P: 글 목록 · 글 dict · 새 ID (없는 글이면 get_post 가 None)
    P-->>B: JSON (None 이면 404, 실패면 {"error": ...})
    B->>B: textContent 로 화면에 표시
```

- 화면은 글 제목 · 작성자 · 태그 · 본문 · 댓글을 `textContent` 로 넣는다 (`innerHTML` 을 쓰지 않는다). 그래서 제목이 `<script>` 여도 글자 그대로 보인다. 글 ID 는 링크 주소에 들어간다.
- 작성 화면은 저장에 성공하면 `/posts/<새 id>` 로 이동하고, 실패하면 서버 문구를 `post-error` 에 표시한다.
- 상세 화면은 댓글 등록에 성공하면 받은 댓글을 목록에 붙여 다시 그린다.

### 글 작성 검사 (`create`)

```mermaid
flowchart TD
    A["POST /api/posts"] --> B{"JSON 객체인가"}
    B -->|"아님"| X1["400 JSON 본문이 필요합니다"]
    B -->|"맞음"| C{"제목 · 본문이 공백 아닌 문자열인가"}
    C -->|"아님"| X2["400 제목과 본문은 필수입니다"]
    C -->|"맞음"| AU{"author 가 없음 · null · 문자열인가"}
    AU -->|"아님"| X4["400 작성자는 문자열이어야 합니다"]
    AU -->|"맞음"| D{"tags 가 없음 · null · 문자열 · 문자열 목록인가"}
    D -->|"아님"| X3["400 태그는 문자열이어야 합니다"]
    D -->|"맞음"| E["normalize_tags : 문자열이면 쉼표로 나누고, 공백 · 빈 값 · 중복 제거"]
    E --> F["create_post : posts · tags · post_tags 한 트랜잭션"]
    F --> G["201 + get_post 결과"]
```

- 작성자가 없거나 공백이면 `anonymous` 를 쓴다 (`read_author`).
- `get_post` 는 SQLite 정수 범위(부호 있는 64비트) 밖의 ID 면 조회하지 않고 `None` 을 돌려준다.

### seed

```mermaid
flowchart TD
    A["scripts/seed.py"] --> B["load_seed_file : 필드 · 태그 · days_ago 1~20 · time HH:MM · 댓글 시각 검사"]
    B --> C{"글이 이미 있고 --reset 이 없나"}
    C -->|"예"| X["SeedError : --reset 을 붙이세요"]
    C -->|"아니오"| D["init_db 로 테이블 다시 만들기"]
    D --> E["글 작성 시각 = 오늘 - days_ago + time"]
    E --> F["댓글 시각 = 글 시각 + minutes_after"]
```

## 실행 · 확인 방법

```powershell
.venv/Scripts/python scripts/seed.py
.venv/Scripts/python run.py
```

- `http://127.0.0.1:5000` 에서 목록 → 제목 클릭 → 댓글 등록 → `글 작성` 순서로 확인한다.
- 수동 확인표 B1~B5 는 [docs/flow/day1-2.md](../flow/day1-2.md) 의 "확인 기록" 에 있다.
- 관련 테스트

```powershell
.venv/Scripts/python -m pytest -q tests/test_db.py tests/test_repo.py tests/test_posts_api.py tests/test_comments_api.py tests/test_seed.py tests/test_pages.py
```

## 관련 커밋

| 커밋 | 내용 |
|---|---|
| `69d34b8` | Task 0 환경 준비 (의존성 고정, 하네스 설정) |
| `e8dfe0d` | 앱 뼈대와 DB 스키마 |
| `ff18200` | 게시글 저장소 함수와 게시글 API |
| `c4cbe53` | 댓글 API |
| `8b0cf29` | seed 데이터와 seed 스크립트 |
| `6953e05` | 목록 · 상세 · 작성 화면 |
| `c7be2d6` | 독립 검증 지적 반영 (테스트 경로 · 스크립트 경로 · `/api` 오류 · debug · 화면 오류 문구) |
| `b19e94f` | 스크립트 상대 경로를 저장소 루트 기준으로 푸는지 통합 테스트 |

설계 · 계획 : `docs/superpowers/specs/2026-12-11-board-day1-2-design.md` · `docs/superpowers/plans/2026-12-11-board-day1-2.md`
