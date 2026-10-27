from pathlib import Path

WORKFLOW = Path(__file__).parents[1] / ".github" / "workflows" / "ci.yml"


def test_ci_uses_supported_python_matrix_and_push_pr_triggers():
    workflow = WORKFLOW.read_text()

    assert "on: [push, pull_request]" in workflow
    assert 'python-version: ["3.11", "3.12"]' in workflow


def test_ci_installs_tested_sdk_adapters_and_forces_offline_provider():
    workflow = WORKFLOW.read_text()

    assert 'pip install -e ".[llm,api,ui,dev,eval]"' in workflow
    assert "AA_PROVIDER: mock" in workflow


def test_ci_runs_lint_tests_and_compose_validation_with_read_only_token():
    workflow = WORKFLOW.read_text()

    assert "permissions:" in workflow
    assert "contents: read" in workflow
    assert "ruff check ." in workflow
    assert "python -m pytest tests/ -q" in workflow
    assert "docker compose config --quiet" in workflow
    assert "pull_request_target" not in workflow
    assert "secrets." not in workflow
