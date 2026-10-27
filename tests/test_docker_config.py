import tomllib
from pathlib import Path

ROOT = Path(__file__).parents[1]


def test_dockerignore_excludes_secrets_local_data_and_build_artifacts():
    dockerignore = ROOT / ".dockerignore"
    assert dockerignore.is_file(), "Docker build context needs explicit exclusions"
    patterns = set(dockerignore.read_text().splitlines())

    for required in (
        ".env", ".env.*", ".venv/", "data/home-credit-default-risk/", "data_lake/",
        "graphify-out/", ".git/", "__pycache__/", "**/gold/", "**/bronze/", "**/silver/",
    ):
        assert required in patterns


def test_compose_ui_has_its_own_healthcheck_and_local_port_binding():
    compose = (ROOT / "docker-compose.yml").read_text()
    ui = compose.split("\n  ui:\n", 1)[1].split("\nvolumes:", 1)[0]

    assert "healthcheck:" in ui
    assert "8501/_stcore/health" in ui
    assert "127.0.0.1:8501:8501" in ui
    assert "127.0.0.1:8000:8000" in compose


def test_compose_keeps_persistent_data_mount_and_restart_policy():
    compose = (ROOT / "docker-compose.yml").read_text()

    assert 'volumes: ["autoanalyst-data:/data"]' in compose
    assert "restart: unless-stopped" in compose


def test_image_python_and_service_commands_match_project_runtime():
    dockerfile = (ROOT / "Dockerfile").read_text()
    compose = (ROOT / "docker-compose.yml").read_text()
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())

    assert "FROM python:3.12-slim" in dockerfile
    assert project["project"]["requires-python"] == ">=3.11"
    assert 'CMD ["uvicorn", "autoanalyst.api:app"' in dockerfile
    assert 'command: ["streamlit", "run", "app/streamlit_app.py"' in compose


def test_compose_preserves_container_hardening_and_persistent_settings():
    dockerfile = (ROOT / "Dockerfile").read_text()
    compose = (ROOT / "docker-compose.yml").read_text()

    assert "USER app" in dockerfile
    assert "AA_DATA_DIR=/data" in dockerfile
    assert "read_only: true" in compose
    assert 'tmpfs: ["/tmp:size=512m"]' in compose
    assert "cap_drop: [ALL]" in compose
    assert 'security_opt: ["no-new-privileges:true"]' in compose
    assert "mem_limit: 2g" in compose
    assert "pids_limit: 256" in compose
