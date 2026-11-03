
import json
import os
import subprocess
import sys

import numpy as np
import pandas as pd
import pytest

from autoanalyst.sandbox import MARKER, RUNNER, check_code, run_code


@pytest.fixture
def dataset(tmp_path):
    df = pd.DataFrame({"g": np.tile(["a", "b"], 50), "v": np.arange(100, dtype=float)})
    p = tmp_path / "d.parquet"
    df.to_parquet(p)
    return str(p)


def test_good_code_returns_result_and_chart(dataset):
    code = ("RESULT = {'by_g': df.groupby('g')['v'].mean().to_dict(), 'p': float(stats.pearsonr(df.v, df.v).statistic)}\n"
            "CHART = {'kind': 'bar', 'title': 't', 'labels': ['a', 'b'], 'values': [1, 2]}")
    r = run_code(code, dataset)
    assert r.ok and r.result["by_g"]["a"] == pytest.approx(49.0) and r.chart["kind"] == "bar"


@pytest.mark.parametrize("code", [
    "import os\nRESULT={'a':1}",
    "RESULT={'a':open('/etc/passwd').read()}",
    "RESULT={'a':df.__class__.__name__}",
    "RESULT={'a':len(pd.read_csv('/etc/passwd'))}",
    "df.to_csv('/tmp/x.csv'); RESULT={'a':1}",
    "RESULT={'a':'{0.__class__}'.format(df)}",
    "RESULT={'a':len(df.query('v>1'))}",
    "RESULT={'a':eval('1+1')}",
    "from subprocess import run\nRESULT={'a':1}",
    "RESULT={'a':getattr(df,'shape')}",
])
def test_static_check_blocks_dangerous_code(code, dataset):
    assert check_code(code)
    r = run_code(code, dataset)
    assert not r.ok and r.blocked


def _raw(code, dataset, tmp_path):
    """Run the runner directly, bypassing the static check, to test the runtime layer alone."""
    payload = json.dumps({"code": code, "dataset": dataset, "timeout_s": 5, "memory_mb": 1024})
    p = subprocess.run([sys.executable, "-I", "-B", str(RUNNER)], input=payload, capture_output=True, text=True,
                       cwd=tmp_path, env={"PATH": os.environ["PATH"]}, timeout=40)
    return json.loads(p.stdout.rsplit(MARKER, 1)[1].strip().splitlines()[0])


@pytest.mark.parametrize("code,needle", [
    ("RESULT={'a':len(open('/etc/passwd').read())}", "open"),
    ("RESULT={'a':__import__('os').getcwd()}", "not allowed"),
    ("RESULT={'a':len(pd.read_csv('/etc/passwd', sep=':', header=None))}", "sandbox blocked"),
    ("df.to_csv('/tmp/aa_should_not_exist.csv'); RESULT={'a':1}", "sandbox blocked"),
    ("RESULT={'a':len(pd.read_csv('http://example.com/x.csv'))}", "sandbox blocked"),
    ("p=[c for c in ().__class__.__base__.__subclasses__() if c.__name__=='Popen'][0]\nRESULT={'a':str(p(['id']))}",
     "sandbox blocked"),
])
def test_runtime_layer_blocks_even_if_static_check_is_bypassed(code, needle, dataset, tmp_path):
    out = _raw(code, dataset, tmp_path)
    assert out["ok"] is False and needle in out["error"]
    assert not os.path.exists("/tmp/aa_should_not_exist.csv")


def test_timeout_and_oversized_results_fail_cleanly(dataset):
    assert not run_code("while True:\n    pass\nRESULT={'a':1}", dataset, timeout_s=2).ok
    r = run_code("RESULT={'a': list(range(500))}", dataset)
    assert not r.ok and "too large" in r.error


def test_result_must_be_serialisable(dataset):
    r = run_code("RESULT={'a': df}", dataset)
    assert not r.ok and "unsupported value type" in r.error


def test_sandbox_error_redacts_dataset_values(tmp_path):
    path = tmp_path / "private.csv"
    pd.DataFrame({"private_col": ["person@example.test"]}).to_csv(path, index=False)
    result = run_code("raise ValueError(str(df['private_col'].iloc[0]))", path)

    assert not result.ok
    assert "ValueError" in result.error
    assert "person@example.test" not in result.error


@pytest.mark.parametrize(("code", "phase", "line"), [
    ("raise TypeError('SENSITIVE_EXCEPTION_TEXT')", "analysis_code", 1),
    ("RESULT={'ok': 1}\nCHART=[]", "chart_normalization", None),
])
def test_runtime_error_exposes_only_exception_type_phase_and_generated_line(dataset, code, phase, line):
    result = run_code(code, dataset)

    assert not result.ok and not result.blocked
    assert result.meta == {
        "safe_exception_type": "TypeError", "sandbox_phase": phase,
        **({"analysis_line": line} if line is not None else {}),
    }
    assert "SENSITIVE_EXCEPTION_TEXT" not in result.error + json.dumps(result.meta)
    assert "SENSITIVE_EXCEPTION_TEXT" not in result.error


# NEW: Ensure the sandbox cannot read other files beside the dataset.
def test_runtime_blocks_sibling_dataset_files(dataset, tmp_path):
    """Generated code must not read neighboring files in the dataset directory."""

    other_path = os.path.join(os.path.dirname(dataset), "other.csv")

    with open(other_path, "w") as f:
        f.write("v\n999\n")

    code = (
        f"RESULT = {{'leaked': "
        f"int(pd.read_csv({other_path!r})['v'].iloc[0])}}"
    )

    # Bypass static screening to test the runtime security layer.
    out = _raw(code, dataset, tmp_path)

    assert out["ok"] is False
    assert "sandbox blocked: read of" in out["error"]
