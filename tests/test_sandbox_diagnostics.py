import json
import stat
from dataclasses import replace
from pathlib import Path

import pytest

from autoanalyst.sandbox_diagnostics import capture_failed_code, replay_captured_code

FROZEN = Path(__file__).parents[1] / "eval" / "frozen" / "seed0-v1" / "sales.csv"


def _private_test_capture_dir(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    parent = root / "eval" / "results"
    parent.mkdir(parents=True)
    monkeypatch.setattr("autoanalyst.sandbox_diagnostics.PROJECT_ROOT", root)
    monkeypatch.setattr("autoanalyst.sandbox_diagnostics.DEFAULT_CAPTURE_DIR",
                        parent / ".failed-code-captures")
    return parent / ".failed-code-captures"


def test_capture_requires_exact_frozen_sales_input_and_private_files(tmp_path, monkeypatch):
    capture_dir = _private_test_capture_dir(tmp_path, monkeypatch)
    artifact = capture_failed_code(
        "RESULT={'revenue_total': float(df['revenue'].sum())}", FROZEN,
        diagnostics={"step_id": "S4", "safe_exception_type": "TypeError"},
    )
    assert artifact is not None
    assert artifact.parent == capture_dir
    assert stat.S_IMODE(artifact.parent.stat().st_mode) == 0o700
    assert stat.S_IMODE(artifact.stat().st_mode) == 0o600
    payload = json.loads(artifact.read_text())
    assert payload["dataset_sha256"]
    assert payload["code"] == "RESULT={'revenue_total': float(df['revenue'].sum())}"
    assert "prompt" not in payload and "rows" not in payload
    assert capture_failed_code("RESULT={'x':1}", tmp_path / "other.csv") is None


@pytest.mark.parametrize("code", [
    "import os\nRESULT={'x':1}",
    "RESULT={'contact':'person@example.test'}",
    "RESULT={'credential':'AIzaSyDUMMYSECRET000000000000000000000'}",
    "RESULT={'order_id': 100000000001}",
    "RESULT={'region':'West'}",
    "RESULT={'note':'You are an assistant; analyze the dataset'}",
])
def test_capture_refuses_unsafe_or_sensitive_code(tmp_path, monkeypatch, code):
    private_dir = _private_test_capture_dir(tmp_path, monkeypatch)
    assert capture_failed_code(code, FROZEN) is None
    assert list(private_dir.glob("*.json")) == []


def test_capture_refuses_dataset_hash_mismatch(tmp_path, monkeypatch):
    private_dir = _private_test_capture_dir(tmp_path, monkeypatch)
    changed = tmp_path / "sales.csv"
    changed.write_bytes(FROZEN.read_bytes() + b"\n")
    assert capture_failed_code("RESULT={'x': float(df['revenue'].sum())}", changed) is None
    assert list(private_dir.glob("*.json")) == []

    monkeypatch.setattr("autoanalyst.sandbox_diagnostics._frozen_digest", lambda: "0" * 64)
    assert capture_failed_code("RESULT={'x': float(df['revenue'].sum())}", FROZEN) is None


def test_capture_refuses_symlink_escape_from_designated_directory(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    parent = root / "eval" / "results"
    parent.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    destination = parent / ".failed-code-captures"
    destination.symlink_to(outside, target_is_directory=True)
    monkeypatch.setattr("autoanalyst.sandbox_diagnostics.PROJECT_ROOT", root)
    monkeypatch.setattr("autoanalyst.sandbox_diagnostics.DEFAULT_CAPTURE_DIR", destination)

    assert capture_failed_code("RESULT={'x': float(df['revenue'].sum())}", FROZEN) is None
    assert list(outside.iterdir()) == []


def test_capture_refuses_symlinked_results_parent(tmp_path, monkeypatch):
    root = tmp_path / "repo"
    outside_eval = tmp_path / "outside" / "eval"
    (outside_eval / "results").mkdir(parents=True)
    root.mkdir()
    (root / "eval").symlink_to(outside_eval, target_is_directory=True)
    monkeypatch.setattr("autoanalyst.sandbox_diagnostics.PROJECT_ROOT", root)
    monkeypatch.setattr("autoanalyst.sandbox_diagnostics.DEFAULT_CAPTURE_DIR",
                        root / "eval" / "results" / ".failed-code-captures")

    assert capture_failed_code("RESULT={'x': float(df['revenue'].sum())}", FROZEN) is None
    assert list((outside_eval / "results").iterdir()) == []


def test_pipeline_code_capture_is_opt_in_and_failure_only(tmp_path, monkeypatch, settings):
    from autoanalyst.analysis import execute_steps
    from autoanalyst.facts import FactLedger
    from autoanalyst.sandbox import SandboxResult

    capture_dir = tmp_path / "private"
    capture_dir = _private_test_capture_dir(tmp_path, monkeypatch)
    monkeypatch.setattr("autoanalyst.analysis.run_code", lambda *_a, **_k: SandboxResult(
        False, error="TypeError: details redacted", meta={"safe_exception_type": "TypeError"}))
    code = "RESULT={'revenue_total': float(df['revenue'].sum())}"
    step = [{"id": "S4", "title": "Sales total", "code": code}]

    no_repair = replace(settings, max_step_repairs=0)
    default = execute_steps(step, FROZEN, FactLedger(), object(), {}, no_repair)[0]
    assert default.diagnostics.get("code_capture_status") is None
    assert not capture_dir.exists()

    opted_in = execute_steps(step, FROZEN, FactLedger(), object(), {}, no_repair,
                             capture_failed_analysis_code=True, capture_source_path=FROZEN)[0]
    assert opted_in.diagnostics["code_capture_status"] == "captured"
    artifacts = list(capture_dir.glob("*.json"))
    assert len(artifacts) == 1
    saved = json.loads(artifacts[0].read_text())
    assert saved["code"] == code
    assert "details redacted" not in artifacts[0].read_text()


@pytest.mark.parametrize(("code", "expected"), [
    ("RESULT = {", "invalid_generated_code"),
    ("import os\nRESULT={'x':1}", "sandbox_policy_rejection"),
    ("raise TypeError('private details')", "runtime_execution_failure"),
    ("RESULT={'ok':1}\nCHART=[]", "output_normalization_failure"),
])
def test_offline_replay_classifies_failure_without_returning_result(tmp_path, monkeypatch, code, expected):
    # Capture only approved code; replay classification also accepts test-only synthetic payloads
    # through the lower-level classifier when capture correctly refuses unsafe input.
    _private_test_capture_dir(tmp_path, monkeypatch)
    artifact = capture_failed_code("RESULT={'x': float(df['revenue'].sum())}", FROZEN)
    assert artifact is not None
    from autoanalyst.sandbox_diagnostics import classify_replay_code

    replay = classify_replay_code(code, FROZEN)
    assert replay["failure_category"] == expected
    assert "result" not in replay and "code" not in replay
    if expected == "invalid_generated_code":
        assert replay["analysis_line"] == 1
    if expected == "runtime_execution_failure":
        assert replay["safe_exception_type"] == "TypeError" and replay["analysis_line"] == 1
    if expected == "output_normalization_failure":
        assert replay["sandbox_phase"] == "chart_normalization"


def test_captured_code_replay_checks_hash_and_returns_sanitized_result(tmp_path, monkeypatch):
    _private_test_capture_dir(tmp_path, monkeypatch)
    artifact = capture_failed_code("RESULT={'x': float(df['revenue'].sum())}", FROZEN)
    replay = replay_captured_code(artifact)
    assert replay["status"] == "completed"
    assert replay["failure_category"] is None
    assert "result" not in replay

    payload = json.loads(artifact.read_text())
    payload["code"] += "\n# tampered"
    artifact.write_text(json.dumps(payload))
    assert replay_captured_code(artifact)["status"] == "rejected"


def test_captured_failed_code_replays_in_sandbox_with_sanitized_type_and_line(tmp_path, monkeypatch):
    _private_test_capture_dir(tmp_path, monkeypatch)
    artifact = capture_failed_code("raise TypeError('private details')", FROZEN,
                                   diagnostics={"step_id": "S4", "safe_exception_type": "TypeError",
                                                "sandbox_phase": "analysis_code", "analysis_line": 1,
                                                "repair_attempted": True})

    replay = replay_captured_code(artifact)

    assert replay == {
        "status": "failed", "failure_category": "runtime_execution_failure",
        "sandbox_blocked": False, "safe_exception_type": "TypeError",
        "sandbox_phase": "analysis_code", "analysis_line": 1,
    }
    assert "private details" not in json.dumps(replay)
