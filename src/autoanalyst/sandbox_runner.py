
"""Executed in a throwaway subprocess (python -I -B). Loads the dataset, then runs LLM-written
analysis code with restricted builtins/imports, resource limits, and a runtime audit hook that
blocks network, process creation, file writes and reads outside an allowlist.

This is defense in depth, NOT a hard security boundary. For untrusted production use, also run
the whole service in a container with no network and a read-only filesystem (see Dockerfile)."""

import io
import json
import math
import os
import sys
import traceback

payload = json.loads(sys.stdin.read())
CODE, DATASET = payload["code"], payload["dataset"]
TIMEOUT_S, MEM_MB = int(payload["timeout_s"]), int(payload["memory_mb"])

ALLOWED_IMPORTS = {"pandas", "numpy", "math", "statistics", "scipy", "datetime", "collections", "itertools", "functools"}
MAX_SCALARS = 200

try:
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (TIMEOUT_S, TIMEOUT_S + 1))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
except Exception:
    resource = None

import builtins  # noqa: E402
import collections  # noqa: E402
import datetime  # noqa: E402
import statistics  # noqa: E402

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import scipy.stats  # noqa: E402,F401

df = pd.read_parquet(DATASET) if DATASET.endswith(".parquet") else pd.read_csv(DATASET)

# Memory cap (Linux): current virtual size + budget. Skipped where /proc is unavailable.
if resource is not None and os.path.exists("/proc/self/statm"):
    try:
        vms = int(open("/proc/self/statm").read().split()[0]) * os.sysconf("SC_PAGE_SIZE")
        cap = vms + MEM_MB * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (cap, cap))
        resource.setrlimit(resource.RLIMIT_FSIZE, (1_000_000, 1_000_000))
    except Exception:
        pass

# ---- runtime audit hook -------------------------------------------------------------------
_PREFIXES = {os.path.realpath(p) for p in {sys.prefix, sys.base_prefix, sys.exec_prefix}}
try:
    import site

    _PREFIXES |= {os.path.realpath(p) for p in site.getsitepackages()}
except Exception:
    pass

# UPDATED: Allow the authorized dataset, not its entire directory.
_READ_FILES = {
    os.path.realpath(DATASET),
    "/etc/localtime",
    "/etc/ld.so.cache",
    "/proc/cpuinfo",
    "/proc/meminfo",
    "/dev/urandom",
    "/dev/null",
}

_READ_DIRS = tuple(_PREFIXES) + (
    "/usr",
    "/lib",
    "/lib64",
    "/proc/self",
    "/sys/devices/system/cpu",
    "/System",
    "/Library",
    "/private/var/db/timezone",
)


# NEW: Check complete path boundaries instead of string prefixes.
def _read_allowed(path):
    if path in _READ_FILES:
        return True

    for root in _READ_DIRS:
        try:
            if os.path.commonpath((root, path)) == root:
                return True
        except ValueError:
            pass

    return False


_BLOCKED_PREFIXES = (
    "socket.", "subprocess.", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.fork", "os.forkpty",
    "os.remove", "os.rename", "os.rmdir", "os.mkdir", "os.chmod", "os.chown", "os.link", "os.symlink",
    "os.truncate", "os.putenv", "ctypes.", "shutil.", "pty.", "urllib.Request", "http.client.", "smtplib.",
    "ftplib.", "pickle.find_class", "webbrowser.", "sqlite3.connect",
)
_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND
_ARMED = False


def _hook(event, args):
    if not _ARMED:
        return
    if event.startswith(_BLOCKED_PREFIXES):
        raise PermissionError(f"sandbox blocked: {event}")
    if event == "open":
        path, mode, flags = args
        if isinstance(flags, int) and flags & _WRITE_FLAGS:
            raise PermissionError("sandbox blocked: file write")
        if isinstance(path, (str, bytes, os.PathLike)):
            real = os.path.realpath(os.fsdecode(path))
            # UPDATED: Check against the new file/directory allowlist.
            if not _read_allowed(real):
                raise PermissionError(f"sandbox blocked: read of {real}")


sys.addaudithook(_hook)

# ---- restricted execution namespace -------------------------------------------------------
_real_import = builtins.__import__


def _safe_import(name, globals=None, locals=None, fromlist=(), level=0):
    if name.split(".")[0] not in ALLOWED_IMPORTS:
        raise ImportError(f"import of '{name}' is not allowed")
    return _real_import(name, globals, locals, fromlist, level)


_SAFE_NAMES = (
    "abs all any bool dict divmod enumerate filter float frozenset int isinstance issubclass len list map max min "
    "pow print range repr reversed round set slice sorted str sum tuple zip Exception ValueError KeyError "
    "TypeError ZeroDivisionError IndexError ArithmeticError StopIteration True False None"
).split()
SAFE_BUILTINS = {n: getattr(builtins, n) for n in _SAFE_NAMES if hasattr(builtins, n)}
SAFE_BUILTINS["__import__"] = _safe_import


def _scalar(v):
    if isinstance(v, (np.generic,)):
        v = v.item()
    if isinstance(v, pd.Timestamp):
        return str(v)
    if isinstance(v, bool) or v is None or isinstance(v, str):
        return v
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    raise TypeError(f"unsupported value type {type(v).__name__}")


def _normalise_result(res):
    if not isinstance(res, dict) or not res:
        raise TypeError("RESULT must be a non-empty dict")
    out, count = {}, 0
    for k, v in res.items():
        k = str(k)
        if isinstance(v, pd.Series):
            v = v.to_dict()
        if isinstance(v, dict):
            out[k] = {str(a): _scalar(b) for a, b in v.items()}
            count += len(v)
        elif isinstance(v, (list, tuple)):
            out[k] = [_scalar(b) for b in v]
            count += len(v)
        else:
            out[k] = _scalar(v)
            count += 1
        if count > MAX_SCALARS:
            raise ValueError(f"RESULT too large (>{MAX_SCALARS} values); aggregate further")
    return out


def _normalise_chart(ch):
    if ch is None:
        return None
    if not isinstance(ch, dict) or ch.get("kind") not in {"bar", "line"}:
        raise TypeError("CHART must be a dict with kind 'bar' or 'line'")
    labels = [str(x) for x in list(ch.get("labels", []))][:60]
    values = [_scalar(x) for x in list(ch.get("values", []))][:60]
    if len(labels) != len(values) or not labels:
        raise ValueError("CHART labels and values must be equal-length and non-empty")
    return {"kind": ch["kind"], "title": str(ch.get("title", ""))[:120], "labels": labels, "values": values,
            "x_label": str(ch.get("x_label", ""))[:60], "y_label": str(ch.get("y_label", ""))[:60]}


def main():
    global _ARMED
    real_stdout = sys.__stdout__
    sys.stdout = io.StringIO()
    g = {"__builtins__": SAFE_BUILTINS, "pd": pd, "np": np, "math": math, "statistics": statistics,
         "datetime": datetime, "collections": collections, "stats": scipy.stats, "df": df.copy()}
    phase = "analysis_code"
    try:
        compiled = compile(CODE, "<analysis>", "exec")
        _ARMED = True
        exec(compiled, g)  # noqa: S102 - the point of this module
        _ARMED = False
        phase = "result_normalization"
        result = _normalise_result(g.get("RESULT"))
        phase = "chart_normalization"
        chart = _normalise_chart(g.get("CHART"))
        out = {"ok": True, "result": result, "chart": chart}
    except BaseException as exc:  # noqa: BLE001
        _ARMED = False
        message = str(exc)
        safe_details = message if message in {
            "RESULT must be a non-empty dict",
        } or message.startswith(("unsupported value type ", "RESULT too large")) else "details redacted to protect dataset values"
        if isinstance(exc, NameError):
            safe_details = f"name '{exc.name}' is not defined"
        elif isinstance(exc, ImportError):
            safe_details = "import not allowed by sandbox"
        elif isinstance(exc, PermissionError):
            if "read of" in message:
                safe_details = "sandbox blocked: read of [path redacted]"
            elif "file write" in message:
                safe_details = "sandbox blocked: file write"
            else:
                safe_details = "sandbox blocked: access denied"
        safe_type = type(exc).__name__
        if not isinstance(safe_type, str) or not safe_type.isidentifier() or not safe_type[:1].isupper():
            safe_type = None
        frames = [frame for frame in traceback.extract_tb(exc.__traceback__) if frame.filename == "<analysis>"]
        analysis_line = frames[-1].lineno if frames else None
        if isinstance(analysis_line, bool) or not isinstance(analysis_line, int) or not 1 <= analysis_line <= 10_000:
            analysis_line = None
        out = {
            "ok": False,
            "error": f"{type(exc).__name__}: {safe_details}",
            "diagnostics": {"safe_exception_type": safe_type, "sandbox_phase": phase,
                            "analysis_line": analysis_line},
        }
    finally:
        sys.stdout = real_stdout
    real_stdout.write("\n__AA_RESULT__" + json.dumps(out) + "\n")
    real_stdout.flush()


main()
