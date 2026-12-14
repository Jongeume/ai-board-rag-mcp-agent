import ast
from configparser import ConfigParser
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"


def test_pytest_uses_strict_markers():
    config = ConfigParser()
    config.read(ROOT / "pytest.ini", encoding="utf-8")

    assert "--strict-markers" in config["pytest"].get("addopts", "").split()


def test_agent_tests_have_no_file_level_integration_mark():
    marked_files = []
    for name in ("test_agent_graph.py", "test_agent_compose.py", "test_agent_api.py"):
        path = ROOT / "tests" / name
        module = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for statement in module.body:
            if isinstance(statement, ast.Assign):
                targets = statement.targets
            elif isinstance(statement, (ast.AnnAssign, ast.AugAssign)):
                targets = [statement.target]
            else:
                continue
            if any(isinstance(target, ast.Name) and target.id == "pytestmark" for target in targets):
                marked_files.append(f"{name}:{statement.lineno}")

    assert not marked_files, f"Module-level pytestmark assignments: {', '.join(marked_files)}"


def test_full_checks_workflow():
    workflow = WORKFLOWS / "full-checks.yml"
    assert workflow.is_file()
    contents = workflow.read_text(encoding="utf-8")

    assert "workflow_dispatch:" in contents
    assert "branches: [main]" in contents
    assert "branches: [main, dev]" in contents
    assert "labeled" in contents
    assert "contains(github.event.pull_request.labels.*.name, 'full-checks')" in contents
    assert "github.base_ref == 'main'" in contents
    assert "group: full-checks-" in contents
    assert "pgvector/pgvector:0.8.1-pg17" in contents
    assert "TEST_DATABASE_URL:" in contents

    pytest_command = "python -m pytest -q"
    pytest_commands = [line for line in contents.splitlines() if pytest_command in line]
    assert pytest_commands
    assert all("-m" not in line.split(pytest_command, 1)[1] for line in pytest_commands)


def test_readme_has_no_sqlite_or_chroma():
    contents = (ROOT / "README.md").read_text(encoding="utf-8")

    assert "SQLite" not in contents
    assert "Chroma" not in contents
    assert "chroma" not in contents


def test_quick_checks_pins_tools():
    contents = (WORKFLOWS / "quick-checks.yml").read_text(encoding="utf-8")

    assert "ruff==0.17.7" in contents
    assert "node-version: '22'" in contents
    assert '-m "not integration"' in contents
    assert "lts/*" not in contents
