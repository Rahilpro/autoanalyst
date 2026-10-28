"""Offline tests for DAG configuration and task behavior without Apache Airflow."""

import importlib.util
import json
import sys
import types
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest


def load_dag(monkeypatch):
    tasks = {}
    context = {
        "logical_date": datetime(2026, 10, 25, tzinfo=timezone.utc),
        "dag_run": SimpleNamespace(run_id="scheduled__2026-10-25", logical_date=None),
        "ti": SimpleNamespace(map_index=0),
    }

    class TaskStub:
        def __init__(self, func, options):
            self.func = func
            self.options = options

        def __call__(self, *_args, **_kwargs):
            return "task-result"

        def expand(self, **_kwargs):
            return "mapped-task-result"

    def task(func=None, **options):
        def decorate(fn):
            wrapped = TaskStub(fn, options)
            tasks[fn.__name__] = wrapped
            return wrapped
        return decorate(func) if func else decorate

    def dag(**options):
        def decorate(fn):
            def build():
                fn()
            build.dag_options = options
            return build
        return decorate

    airflow = types.ModuleType("airflow")
    airflow.__path__ = []
    sdk = types.ModuleType("airflow.sdk")
    sdk.dag, sdk.task = dag, task
    sdk.get_current_context = lambda: context
    monkeypatch.setitem(sys.modules, "airflow", airflow)
    monkeypatch.setitem(sys.modules, "airflow.sdk", sdk)
    monkeypatch.delitem(sys.modules, "airflow.decorators", raising=False)

    spec = importlib.util.spec_from_file_location(
        "autoanalyst_test_dag", "dags/autoanalyst_dag.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module, tasks, context


def test_dag_schedule_and_task_concurrency_are_configured(monkeypatch):
    dag, tasks, _ = load_dag(monkeypatch)

    assert dag.autoanalyst_inbox.dag_options["schedule"] == "@hourly"
    assert dag.autoanalyst_inbox.dag_options["catchup"] is False
    assert dag.autoanalyst_inbox.dag_options["max_active_runs"] == 1
    assert dag.autoanalyst_inbox.dag_options["default_args"]["retries"] == 1
    assert tasks["analyse"].options["max_active_tis_per_dag"] == 2
    assert tasks["analyse"].options["execution_timeout"].total_seconds() == 1800
    assert tasks["summarise"].options.get("trigger_rule", "all_success") == "all_success"


def test_discover_sorts_only_supported_top_level_inputs(monkeypatch, tmp_path):
    dag, tasks, _ = load_dag(monkeypatch)
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    (inbox / "z.csv").write_text("x\n1\n")
    (inbox / "a.tsv").write_text("x\n1\n")
    (inbox / "ignored.json").write_text("{}")
    (inbox / "nested").mkdir()
    dag.INBOX = inbox

    assert tasks["discover"].func() == [str(inbox / "a.tsv"), str(inbox / "z.csv")]
    assert (inbox / "processed").is_dir()


def test_discover_requires_an_existing_inbox(monkeypatch, tmp_path):
    dag, tasks, _ = load_dag(monkeypatch)
    dag.INBOX = tmp_path / "missing-inbox"

    with pytest.raises(FileNotFoundError, match="inbox"):
        tasks["discover"].func()

    assert not dag.INBOX.exists()


@pytest.mark.parametrize("missing", ["AA_PROVIDER", "AA_DATA_DIR"])
def test_analysis_requires_explicit_provider_and_output_directory(monkeypatch, tmp_path, missing):
    dag, tasks, _ = load_dag(monkeypatch)
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    source = inbox / "sales.csv"
    source.write_text("region,revenue\nEast,10\n")
    dag.INBOX = inbox
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AA_PROVIDER", "mock")
    monkeypatch.setenv("AA_DATA_DIR", str(tmp_path / "lake"))
    monkeypatch.delenv(missing, raising=False)
    (inbox / "processed").mkdir()

    from autoanalyst import pipeline
    monkeypatch.setattr(pipeline, "run_pipeline", lambda *_args, **_kwargs: pytest.fail("pipeline must not run"))

    with pytest.raises(RuntimeError, match=missing):
        tasks["analyse"].func(str(source))


def test_pipeline_run_id_is_retry_stable_but_unique_to_airflow_run(monkeypatch, tmp_path):
    dag, _, context = load_dag(monkeypatch)
    source = tmp_path / "sales.csv"

    first = dag._task_run_id(str(source))
    assert dag._task_run_id(str(source)) == first
    context["dag_run"].run_id = "manual__2026-10-25T01:00:00+00:00"
    assert dag._task_run_id(str(source)) != first


def test_analysis_reuses_same_dag_task_run_after_successful_archive(monkeypatch, tmp_path):
    dag, tasks, _ = load_dag(monkeypatch)
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    source = inbox / "sales.csv"
    source.write_text("region,revenue\nEast,10\n")
    dag.INBOX = inbox
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("AA_PROVIDER", "mock")
    monkeypatch.setenv("AA_DATA_DIR", str(tmp_path / "lake"))

    from autoanalyst import store
    from autoanalyst.pipeline import run_dir

    calls = []

    def fake_pipeline(path, settings, *, run_id):
        calls.append((path, run_id))
        run = {"run_id": run_id, "status": "completed", "verification": {"score": 1.0}}
        target = run_dir(settings, run_id)
        target.mkdir(parents=True, exist_ok=True)
        (target / "run.json").write_text(json.dumps(run))
        store.save_run(settings.db_path, {"run_id": run_id, "created_at": 1, "dataset": "sales.csv",
                                          "status": "completed", "needs_review": 0})
        return run

    import autoanalyst.pipeline as pipeline
    monkeypatch.setattr(pipeline, "run_pipeline", fake_pipeline)

    first = tasks["analyse"].func(str(source))
    retry = tasks["analyse"].func(str(source))

    assert len(calls) == 1
    assert calls[0][1] == first["run_id"] == retry["run_id"]
    assert first["status"] == retry["status"] == "completed"
    assert list((inbox / "processed").iterdir()) == [inbox / "processed" / f"{first['run_id']}--sales.csv"]
