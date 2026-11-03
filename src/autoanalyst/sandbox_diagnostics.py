"""Opt-in local capture and offline replay for frozen synthetic sales failures."""

from __future__ import annotations

import ast
import csv
import hashlib
import json
import os
import re
import stat
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from .sandbox import check_code, run_code

PROJECT_ROOT = Path(__file__).resolve().parents[2]
FROZEN_SALES = PROJECT_ROOT / "eval" / "frozen" / "seed0-v1" / "sales.csv"
MANIFEST = FROZEN_SALES.parent / "manifest.json"
DEFAULT_CAPTURE_DIR = PROJECT_ROOT / "eval" / "results" / ".failed-code-captures"
_SENSITIVE = re.compile(
    r"(?:[\w.+-]+@[\w.-]+\.[A-Z]{2,}|AIza[\w-]{20,}|sk-[A-Za-z0-9]{16,}|"
    r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|\bBearer\s+\S+|"
    r"\b\d{3}-\d{2}-\d{4}\b|(?<!\d)(?:\+?1[-. ]?)?\(?\d{3}\)?[-. ]\d{3}[-. ]\d{4}(?!\d)|"
    r"\b(?:api[_-]?key|password|passwd|secret|credential|auth[_-]?token)\b|"
    r"(?:/Users/|/home/|[A-Z]:\\|\b\d{10,}\b))", re.IGNORECASE
)
_DIAGNOSTIC_FIELDS = {
    "step_id", "error_category", "safe_exception_type", "sandbox_blocked",
    "repair_attempted", "provider_repair_failed", "sandbox_phase", "analysis_line",
    "analysis_code_sha256",
}
_ERROR_CATEGORIES = {"sandbox_blocked", "sandbox_timeout", "invalid_generated_code", "sandbox_execution_failure"}
_SANDBOX_PHASES = {"analysis_code", "result_normalization", "chart_normalization"}


def _frozen_digest() -> str:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    return manifest["datasets"]["sales"]["sha256"]


def _safe_to_retain(code: str, dataset_path: str | Path) -> bool:
    source = Path(dataset_path).resolve()
    if source != FROZEN_SALES.resolve() or hashlib.sha256(source.read_bytes()).hexdigest() != _frozen_digest():
        return False
    if not isinstance(code, str) or not code.strip() or _SENSITIVE.search(code) or check_code(code):
        return False
    try:
        tree = ast.parse(code)
        with source.open(newline="", encoding="utf-8") as handle:
            rows = list(csv.reader(handle))
        dataset_strings = {value for row in rows[1:] for value in row if value}
        dataset_strings -= set(rows[0])
        dataset_numbers = set()
        for row in rows[1:]:
            for value in row:
                try:
                    dataset_numbers.add(float(value))
                except ValueError:
                    pass
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant):
                if isinstance(node.value, str) and node.value in dataset_strings:
                    return False
                if isinstance(node.value, str) and (
                    len(node.value) > 80
                    or re.search(r"(?i)\b(?:system prompt|user prompt|user request|instructions|you are|analyze the dataset)\b",
                                 node.value)
                ):
                    return False
                if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
                    if float(node.value) in dataset_numbers:
                        return False
    except (OSError, ValueError, SyntaxError, csv.Error):
        return False
    return True


def _sanitize_diagnostics(diagnostics: dict | None) -> dict:
    if not isinstance(diagnostics, dict):
        return {}
    clean = {key: diagnostics[key] for key in _DIAGNOSTIC_FIELDS if key in diagnostics}
    if not isinstance(clean.get("step_id"), str) or not re.fullmatch(r"S\d{1,2}", clean["step_id"]):
        clean.pop("step_id", None)
    if "safe_exception_type" in clean and (
        not isinstance(clean["safe_exception_type"], str)
        or not re.fullmatch(r"[A-Z][A-Za-z0-9_]{0,63}", clean["safe_exception_type"])
    ):
        clean.pop("safe_exception_type", None)
    if "analysis_line" in clean and (
        not isinstance(clean["analysis_line"], int) or isinstance(clean["analysis_line"], bool)
        or not 1 <= clean["analysis_line"] <= 10_000
    ):
        clean.pop("analysis_line", None)
    if clean.get("error_category") not in _ERROR_CATEGORIES:
        clean.pop("error_category", None)
    if clean.get("sandbox_phase") not in _SANDBOX_PHASES:
        clean.pop("sandbox_phase", None)
    for key in ("sandbox_blocked", "repair_attempted", "provider_repair_failed"):
        if key in clean and not isinstance(clean[key], bool):
            clean.pop(key, None)
    if "analysis_code_sha256" in clean and (
        not isinstance(clean["analysis_code_sha256"], str)
        or not re.fullmatch(r"[0-9a-f]{64}", clean["analysis_code_sha256"])
    ):
        clean.pop("analysis_code_sha256", None)
    return clean


def _open_capture_dir(*, create: bool) -> int:
    directory = DEFAULT_CAPTURE_DIR
    eval_root = PROJECT_ROOT / "eval"
    expected_parent = eval_root / "results"
    if (directory.parent.resolve() != expected_parent.resolve() or eval_root.is_symlink()
            or expected_parent.is_symlink() or expected_parent.resolve() != expected_parent):
        raise OSError("capture directory is outside its designated root")
    if create:
        directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(directory, flags)
    mode = stat.S_IMODE(os.fstat(fd).st_mode)
    if create:
        os.fchmod(fd, 0o700)
    elif mode & 0o077:
        os.close(fd)
        raise PermissionError("capture directory permissions are too broad")
    return fd


def capture_failed_code(code: str, dataset_path: str | Path, *, diagnostics: dict | None = None) -> Path | None:
    """Persist approved failed code only; no prompts, rows, outputs, or raw errors are written."""
    if not _safe_to_retain(code, dataset_path):
        return None
    code_hash = hashlib.sha256(code.encode("utf-8")).hexdigest()
    artifact = {
        "schema_version": 1,
        "dataset": "sales",
        "freeze_id": "seed0-v1",
        "dataset_sha256": _frozen_digest(),
        "code_sha256": code_hash,
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "diagnostics": _sanitize_diagnostics(diagnostics),
        "code": code,
    }
    filename = f"{code_hash}.json"
    dir_fd = None
    fd = None
    try:
        dir_fd = _open_capture_dir(create=True)
        fd = os.open(filename, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
                     0o600, dir_fd=dir_fd)
        os.fchmod(fd, 0o600)
    except (FileExistsError, OSError):
        if dir_fd is not None:
            os.close(dir_fd)
        return None
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(artifact, handle, indent=2)
            handle.write("\n")
    except Exception:
        os.unlink(filename, dir_fd=dir_fd)
        raise
    finally:
        if dir_fd is not None:
            os.close(dir_fd)
    return DEFAULT_CAPTURE_DIR / filename


def classify_replay_code(code: str, dataset_path: str | Path) -> dict:
    """Execute through the production sandbox and return only sanitized outcome metadata."""
    violations = check_code(code)
    if violations:
        category = "invalid_generated_code" if any(v.startswith("syntax error:") for v in violations) else "sandbox_policy_rejection"
        safe = {"status": "failed", "failure_category": category,
                "sandbox_blocked": category == "sandbox_policy_rejection"}
        if category == "invalid_generated_code":
            match = re.search(r"\(line (\d+)\)$", violations[0])
            if match:
                safe["analysis_line"] = int(match.group(1))
        return safe
    result = run_code(code, dataset_path)
    if result.ok:
        return {"status": "completed", "failure_category": None, "sandbox_blocked": False}
    phase = result.meta.get("sandbox_phase")
    if phase in {"result_normalization", "chart_normalization"}:
        category = "output_normalization_failure"
    else:
        category = "runtime_execution_failure"
    safe = {"status": "failed", "failure_category": category, "sandbox_blocked": result.blocked}
    if result.meta.get("safe_exception_type"):
        safe["safe_exception_type"] = result.meta["safe_exception_type"]
    if phase:
        safe["sandbox_phase"] = phase
    line = result.meta.get("analysis_line")
    if isinstance(line, int):
        safe["analysis_line"] = line
    return safe


def replay_captured_code(artifact_path: str | Path) -> dict:
    """Replay an intact capture using frozen sales preprocessing and the normal sandbox."""
    from .pipeline import read_table
    from .profiling import clean_dataframe, profile

    try:
        path = Path(artifact_path)
        if (not re.fullmatch(r"[0-9a-f]{64}\.json", path.name)
                or path.parent.resolve() != DEFAULT_CAPTURE_DIR.resolve()):
            return {"status": "rejected", "failure_category": "capture_integrity_or_safety_check_failed"}
        dir_fd = _open_capture_dir(create=False)
        try:
            artifact_fd = os.open(path.name, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0), dir_fd=dir_fd)
            if stat.S_IMODE(os.fstat(artifact_fd).st_mode) & 0o077:
                os.close(artifact_fd)
                return {"status": "rejected", "failure_category": "capture_integrity_or_safety_check_failed"}
            with os.fdopen(artifact_fd, "r", encoding="utf-8") as handle:
                artifact = json.load(handle)
        finally:
            os.close(dir_fd)
        code = artifact["code"]
        if (artifact.get("schema_version") != 1 or artifact.get("dataset") != "sales"
                or artifact.get("freeze_id") != "seed0-v1"
                or artifact.get("dataset_sha256") != _frozen_digest()
                or artifact.get("code_sha256") != hashlib.sha256(code.encode("utf-8")).hexdigest()
                or not _safe_to_retain(code, FROZEN_SALES)):
            return {"status": "rejected", "failure_category": "capture_integrity_or_safety_check_failed"}
        with tempfile.TemporaryDirectory(prefix="aa-replay-") as temp:
            raw = read_table(FROZEN_SALES)
            clean, _ = clean_dataframe(raw)
            prof = profile(clean)
            pii = [column["name"] for column in prof["columns"] if column["pii_suspected"]]
            data_path = Path(temp) / "sales-analysis.parquet"
            clean.drop(columns=pii, errors="ignore").to_parquet(data_path, index=False)
            return classify_replay_code(code, data_path)
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return {"status": "rejected", "failure_category": "capture_integrity_or_safety_check_failed"}
