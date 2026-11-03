"""Static screening + subprocess execution of LLM-generated analysis code."""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path

RUNNER = Path(__file__).with_name("sandbox_runner.py")
MARKER = "__AA_RESULT__"

ALLOWED_IMPORTS = {"pandas", "numpy", "math", "statistics", "scipy", "datetime", "collections", "itertools", "functools"}
BANNED_NAMES = {
    "open", "exec", "eval", "compile", "__import__", "input", "getattr", "setattr", "delattr", "globals", "locals",
    "vars", "breakpoint", "help", "exit", "quit", "memoryview", "dir", "type", "object", "super", "classmethod",
}
BANNED_ATTRS = {
    "eval", "query", "format", "format_map", "system", "popen", "plot", "hist", "savefig", "show", "io", "compat",
    "testing", "load", "loads", "save", "savez", "savetxt", "loadtxt", "genfromtxt", "fromfile", "tofile",
    "memmap", "fromregex", "to_csv", "to_pickle", "to_parquet", "to_excel", "to_json", "to_sql", "to_hdf",
    "to_feather", "to_clipboard", "to_html", "to_latex", "to_markdown", "to_xml", "to_stata", "to_orc",
    "to_gbq", "to_records", "mro", "subclasses",
}


def check_code(code: str) -> list[str]:
    """Return a list of violations (empty = acceptable). Cheap early rejection, not the security boundary."""
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return [f"syntax error: {exc.msg} (line {exc.lineno})"]
    problems: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name.split(".")[0] not in ALLOWED_IMPORTS:
                    problems.append(f"import '{a.name}' not allowed")
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[0] not in ALLOWED_IMPORTS or node.level:
                problems.append(f"import from '{node.module}' not allowed")
        elif isinstance(node, ast.Name) and (node.id in BANNED_NAMES or node.id.startswith("__")):
            problems.append(f"name '{node.id}' not allowed")
        elif isinstance(node, ast.Attribute):
            a = node.attr
            if a.startswith("__") or a in BANNED_ATTRS or a.startswith("read_"):
                problems.append(f"attribute '.{a}' not allowed")
        elif isinstance(node, (ast.Global, ast.Nonlocal)):
            problems.append("global/nonlocal not allowed")
    return sorted(set(problems))


@dataclass
class SandboxResult:
    ok: bool
    result: dict | None = None
    chart: dict | None = None
    error: str = ""
    blocked: bool = False
    duration_s: float = 0.0
    meta: dict = field(default_factory=dict)


def run_code(code: str, dataset_path: str | Path, *, timeout_s: int = 20, memory_mb: int = 2048) -> SandboxResult:
    t0 = time.perf_counter()
    violations = check_code(code)
    if violations:
        return SandboxResult(False, error="blocked by static check: " + "; ".join(violations), blocked=True)
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "OMP_NUM_THREADS": "1", "OPENBLAS_NUM_THREADS": "1", "MKL_NUM_THREADS": "1",
        "PYTHONHASHSEED": "0", "HOME": "/nonexistent",
    }
    payload = json.dumps({"code": code, "dataset": str(Path(dataset_path).resolve()),
                          "timeout_s": timeout_s, "memory_mb": memory_mb})
    with tempfile.TemporaryDirectory(prefix="aa_sbx_") as tmp:
        try:
            proc = subprocess.run(
                [sys.executable, "-I", "-B", str(RUNNER)], input=payload, capture_output=True, text=True,
                timeout=timeout_s + 10, env=env, cwd=tmp,
            )
        except subprocess.TimeoutExpired:
            return SandboxResult(False, error=f"timed out after {timeout_s}s", duration_s=time.perf_counter() - t0)
    dur = time.perf_counter() - t0
    out = proc.stdout
    if MARKER not in out:
        if proc.returncode in (-24, -9):
            return SandboxResult(False, error="CPU/memory limit exceeded", duration_s=dur)
        return SandboxResult(False, error=f"sandbox process failed (exit {proc.returncode}; details redacted)",
                             duration_s=dur)
    data = json.loads(out.rsplit(MARKER, 1)[1].strip().splitlines()[0])
    if not data.get("ok"):
        raw_meta = data.get("diagnostics", {})
        meta = {}
        if isinstance(raw_meta, dict):
            safe_type = raw_meta.get("safe_exception_type")
            phase = raw_meta.get("sandbox_phase")
            line = raw_meta.get("analysis_line")
            if isinstance(safe_type, str) and safe_type.isidentifier() and safe_type[:1].isupper():
                meta["safe_exception_type"] = safe_type[:64]
            if phase in {"analysis_code", "result_normalization", "chart_normalization"}:
                meta["sandbox_phase"] = phase
            if isinstance(line, int) and not isinstance(line, bool) and 1 <= line <= 10_000:
                meta["analysis_line"] = line
        return SandboxResult(False, error=data.get("error", "unknown error"), duration_s=dur, meta=meta)
    return SandboxResult(True, result=data["result"], chart=data.get("chart"), duration_s=dur)
