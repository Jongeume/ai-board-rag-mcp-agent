`ci/quick-checks`에 `dev` 대상 PR용 `quick-checks` 워크플로를 추가하고 pytest에 `integration` 마커를 등록했습니다. Python 테스트 **324개**가 단위 **144개**와 통합 **180개**로 나뉘며, 세 실행 모두 통과했습니다. 커밋은 하지 않았습니다.

### 바꾼 파일

- [.github/workflows/quick-checks.yml](/D:/KraftonJungle/week16/.github/workflows/quick-checks.yml) — Ubuntu에서 Python 3.13과 Node LTS로 Ruff → 단위 pytest → Node 테스트를 실행합니다. `requirements.txt` 기준 pip 캐시, 같은 PR의 이전 실행 취소, `contents: read`를 설정했습니다. [setup-python](https://github.com/actions/setup-python), [setup-node](https://github.com/actions/setup-node)
- [pytest.ini](/D:/KraftonJungle/week16/pytest.ini) — `integration` 마커를 등록했습니다.
- [ruff.toml](/D:/KraftonJungle/week16/ruff.toml) — 기본 규칙과 요청한 제외 경로를 설정했습니다.
- `tests/` 아래 14개 파일 — 아래 목록에 마커를 추가했습니다. 테스트 본문과 단언에는 변경이 없습니다.

### 직접 실행 결과

| 검사 | 실제 출력 |
|---|---|
| `pytest -q -m "not integration"` | `144 passed, 180 deselected in 5.91s` |
| `pytest -q -m integration` | `180 passed, 144 deselected in 81.39s (0:01:21)` |
| `pytest -q` | `324 passed in 87.27s (0:01:27)` |
| `node --test tests/test_new_check.js` | `# pass 0`, `# fail 1` (`spawn EPERM`) |
| Node 테스트 재실행 | `# pass 2`, `# fail 0` |
| `ruff check .` | `All checks passed!` |

pytest 세 실행은 `.venv`의 Python으로 직접 실행했습니다. Windows 샌드박스의 임시 디렉터리 권한 오류를 해결하기 위해 검증 프로세스에서만 시스템 임시 경로의 디렉터리 생성 모드를 조정했습니다. 세 실행 모두 `GEMINI_API_KEY`를 비웠고, 자동 적용 fixture가 실제 생성·임베딩 호출과 채팅 모델 생성을 차단하는 것을 확인했습니다. Node 재실행에는 `--experimental-test-isolation=none`을 추가했습니다. Ubuntu 워크플로의 실제 실행은 확인하지 못했습니다. [tests/conftest.py](/D:/KraftonJungle/week16/tests/conftest.py:9)

### 통합으로 표시한 테스트

| 파일 | 적용 범위 |
|---|---|
| `test_agent_api.py`, `test_agent_compose.py`, `test_agent_graph.py`, `test_comments_api.py`, `test_export.py`, `test_mcp_server.py`, `test_posts_api.py`, `test_seed.py`, `test_store.py` | 모듈 전체 |
| `test_llm.py` | `test_smoke_script_without_key` |
| `test_mcp_tools.py` | `test_suggest_tags_ranks_similar_posts_with_optional_title`, `test_suggest_tags_boosts_existing_names_in_draft`, `test_detect_duplicate_ranks_identical_body_first`, `test_detect_duplicate_rates_unrelated_body_low`, `test_detect_duplicate_rates_empty_index_low` |
| `test_pages.py` | `test_assistant_page`, `test_board_pages_link_to_assistant`, `test_pages_have_fixed_ids`, `test_new_page_has_ai_check_controls` |
| `test_rag_ask.py` | `test_api_*` 8개와 `test_app_settings_defaults_and_relative_paths` |
| `test_summary_api.py` | `test_summary_ok`, `test_summary_llm_failure_is_503`, `test_summary_missing_post_404` |

노트의 화면 행은 실제 HTTP 요청을 하는 4개만 통합으로 분류했습니다. 소스 문자열만 검사하는 5개는 빠른 묶음에 남겼습니다. 반대로 노트에서 단위로 묶인 MCP 도구 동작 중 실제 Chroma 색인을 만드는 5개는 통합으로 분류했습니다. 병합된 테스트는 현재 함수에 적용했습니다. 예를 들어 Agent 화면 검사는 `test_assistant_page`에, MCP `get_post` 응답 검사는 `test_server_logs_default_and_explicit_caller`에 들어 있습니다.

### Ruff 설정과 계획 차이

기본 규칙 `E4`, `E7`, `E9`, `F`로 직접 실행했을 때 **`E702` 1건, `E731` 1건**이 나왔습니다. 기존 테스트 본문을 보존하기 위해 `E702`는 `test_db.py`에만, `E731`은 `test_export.py`에만 예외를 적용했습니다. 기본 규칙 집합은 유지했습니다. Ruff는 pip의 로컬 캐시에서 `.venv`에 설치했으며, 최종 검사에서는 접근 권한 경고와 함께 종료 코드 `0`을 확인했습니다. 접근 권한 때문에 설치 중 생성된 임시 디렉터리 3개가 작업 폴더에 남아 있습니다.
