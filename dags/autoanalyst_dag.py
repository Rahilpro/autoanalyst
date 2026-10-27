"""Airflow DAG: analyse every new file dropped in an inbox folder, then summarise what needs human review.

NOTE: written against the Airflow TaskFlow API (2.x / 3.x) but not executed in this repository's CI;
treat it as a reference implementation and test it in your own Airflow environment.

Environment: AA_INBOX (default /data/inbox), plus the usual AA_* settings and provider API keys.
"""

from __future__ import annotations

import os
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path

try:  # Airflow 3
    from airflow.sdk import dag, task
except ImportError:  # Airflow 2
    from airflow.decorators import dag, task

INBOX = Path(os.environ.get("AA_INBOX", "/data/inbox"))
SUPPORTED = {".csv", ".tsv", ".parquet"}


def _settings():
    from autoanalyst.config import Settings

    settings = Settings.from_env()
    missing = [key for key in ("AA_PROVIDER", "AA_DATA_DIR") if not os.environ.get(key, "").strip()]
    if missing:
        raise RuntimeError("Airflow requires explicit configuration for " + ", ".join(missing))
    return settings


def _task_run_id(path: str) -> str:
    """Return one stable pipeline id per Airflow logical run and mapped input task."""
    try:
        from airflow.sdk import get_current_context
    except ImportError:  # Airflow 2
        from airflow.operators.python import get_current_context

    context = get_current_context()
    dag_run = context.get("dag_run")
    logical_date = context.get("logical_date") or context.get("execution_date")
    if logical_date is None and dag_run is not None:
        logical_date = getattr(dag_run, "logical_date", None)
    if logical_date is None or dag_run is None:
        raise RuntimeError("Airflow task context is missing dag_run or logical_date")
    task_instance = context.get("ti") or context.get("task_instance")
    map_index = getattr(task_instance, "map_index", 0)
    identity = f"{dag_run.run_id}:{map_index}:{Path(path).resolve()}"
    suffix = sha256(identity.encode("utf-8")).hexdigest()[:6]
    return f"{logical_date.strftime('%Y%m%d-%H%M%S')}-{suffix}"


@dag(dag_id="autoanalyst_inbox", schedule="@hourly", start_date=datetime(2026, 1, 1), catchup=False,
     max_active_runs=1, tags=["autoanalyst"], default_args={"retries": 1})
def autoanalyst_inbox():
    @task
    def discover() -> list[str]:
        if not INBOX.is_dir():
            raise FileNotFoundError(f"AutoAnalyst inbox does not exist or is not a directory: {INBOX}")
        processed = INBOX / "processed"
        processed.mkdir(parents=True, exist_ok=True)
        return sorted(str(p) for p in INBOX.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED)

    @task(max_active_tis_per_dag=2, execution_timeout=timedelta(minutes=30))
    def analyse(path: str) -> dict:
        from autoanalyst import store
        from autoanalyst.pipeline import load_run, run_pipeline

        settings = _settings()
        run_id = _task_run_id(path)
        source = Path(path)
        archived = INBOX / "processed" / f"{run_id}--{source.name}"
        existing = store.get_run(settings.db_path, run_id)
        if existing and existing["status"] != "failed":
            run = load_run(settings, run_id)
            if run is None:
                raise RuntimeError(f"Run {run_id} exists but its run.json artifact is missing; refusing to overwrite it")
        else:
            if not source.is_file():
                raise FileNotFoundError(f"Input dataset is unavailable for this Airflow task: {source}")
            run = run_pipeline(path, settings, run_id=run_id)
        archived.parent.mkdir(parents=True, exist_ok=True)
        if source.exists():
            if archived.exists():
                raise FileExistsError(f"Processed destination already exists; refusing to overwrite: {archived}")
            source.rename(archived)
        elif not archived.is_file():
            raise FileNotFoundError(f"Input and expected processed copy are both unavailable: {source}")
        return {"run_id": run["run_id"], "status": run["status"], "score": run["verification"]["score"]}

    @task(trigger_rule="all_done")
    def summarise(results: list[dict]) -> None:
        from autoanalyst import store

        settings = _settings()
        pending = store.pending_reviews(settings.db_path)
        print(f"{len(results)} successful task result(s); {len(pending)} run(s) awaiting human review")
        # Hook point: send Slack/email here with the pending run ids.

    summarise(analyse.expand(path=discover()))


autoanalyst_inbox()
