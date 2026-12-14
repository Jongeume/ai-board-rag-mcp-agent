작업 : CI 빠른 묶음 + pytest integration marker (저장소 D:/KraftonJungle/week16, 현재 브랜치 ci/quick-checks). 이 작업 하나만 한다. 커밋하지 않는다.

설계 문서 (직접 읽을 것)
- D:/ObsidianVaults/크래프톤정글/주차 학습/16주차/W16 2차 개선 설계 (초안).md — "3. 저장소 · 브랜치 · CI (D8)" 절의 표 첫 줄(feat/* → dev PR 빠른 묶음)과 그 아래 두 줄
- 단위/통합 구분 원본 : D:/ObsidianVaults/크래프톤정글/주차 학습/16주차/W16 테스트 분류 · 병합 후보.md — 각 표의 "단위/통합" 열

범위
1. `.github/workflows/quick-checks.yml` 새로 만들기
   - 트리거 : `pull_request` 에서 base 가 `dev` 일 때. (`workflow_dispatch` 추가는 괜찮다)
   - job 하나, job id 와 name 은 `quick-checks` (나중에 dev 보호의 필수 검사 이름으로 쓴다)
   - ubuntu-latest, Python 3.13 (actions/setup-python, `cache: pip`, requirements.txt 기준), Node LTS
   - 단계 : `pip install -r requirements.txt` + ruff 설치 → `ruff check .` → `python -m pytest -q -m "not integration"` → `node --test tests/test_new_check.js`
   - `concurrency` : 같은 PR 의 이전 실행 취소 (group 에 workflow · ref, cancel-in-progress: true)
   - `permissions: contents: read`
   - 실제 Gemini 키 없이 돌아야 한다. 시크릿을 쓰지 않는다. 테스트가 키가 없을 때 이미 가짜를 쓰는지 tests/conftest.py 를 보고 확인한다.
2. pytest marker
   - pytest.ini 에 `markers = integration: ...` 등록. `--strict-markers` 를 추가해도 된다.
   - 테스트 분류 노트에서 "통합" 으로 분류된 테스트(통합(Flask) · 통합(MCP) · 통합(그래프) · 통합(Chroma) · 통합(DB) · 통합(프로세스) · 그 조합)에 `@pytest.mark.integration` 을 단다. 파일 전체가 통합이면 모듈 수준 `pytestmark` 를 써도 된다. "단위 2 + 통합 3" 처럼 섞인 행은 함수별로 나눈다. 노트와 실제 테스트 이름이 다르면(병합으로 이름이 바뀐 경우) 실제 코드가 하는 일(client 로 HTTP, 실제 MCP 세션, 그래프 끝까지, 실제 Chroma, subprocess)로 판단하고 보고에 적는다.
   - 테스트 본문 · 단언은 바꾸지 않는다. 데코레이터 · pytestmark · import 만 추가.
3. ruff
   - 설정 파일 `ruff.toml` (또는 pyproject 가 없으므로 ruff.toml) 을 만든다. 먼저 기본 규칙(E4, E7, E9, F)으로 `ruff check .` 를 돌려 본다.
   - 기존 제품 코드(app/, scripts/, run.py)에서 오류가 많으면 규칙을 줄이거나 특정 규칙만 ignore 해 통과시킨다. 제품 코드 대량 수정 금지. 제품 코드는 원칙적으로 고치지 않는다.
   - `.venv`, `data`, `instance`, `pytest-cache-files-*` 는 제외.
   - 어떤 규칙을 왜 뺐는지 보고에 적는다 (규칙별 오류 수).

하지 않을 것 : 제품 코드(app/ scripts/ static/ run.py seed/) 동작 변경, requirements.txt 의 기존 버전 변경, 커밋, 다른 작업.

통과 조건 (직접 실행해서 실제 출력을 보고)
- `.venv/Scripts/python -m pytest -q -m "not integration"` 통과 (GEMINI_API_KEY 없이 : PowerShell 이면 `$env:GEMINI_API_KEY=''` 후)
- `.venv/Scripts/python -m pytest -q -m integration` 통과
- 두 실행의 수를 합치면 `.venv/Scripts/python -m pytest -q` 전체 수와 같다
- `node --test tests/test_new_check.js` 통과
- ruff 는 .venv 에 없으면 `.venv/Scripts/python -m pip install ruff` 로 설치해 `ruff check .` 통과 (requirements.txt 에는 넣지 않는다. CI 워크플로에서 따로 설치)

보고 형식
- 바꾼 파일 목록
- 위 네 명령의 실제 출력 마지막 줄 (통과 · 실패 수)
- 통합으로 표시한 테스트 목록(파일 · 함수 또는 모듈 단위)과 노트와 다르게 판단한 것
- ruff 설정 선택과 이유 (규칙별 오류 수)
- 계획과 다른 점
