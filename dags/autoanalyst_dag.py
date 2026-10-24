"""Airflow DAG: analyse every new file dropped in an inbox folder, then summarise what needs human review.

NOTE: written against the Airflow TaskFlow API (2.x / 3.x) but not executed in this repository's CI;
treat it as a reference implementation and test it in your own Airflow environment.

Environment: AA_INBOX (default /data/inbox), plus the usual AA_* settings and provider API keys.
"""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path

try:  # Airflow 3
    from airflow.sdk import dag, task
except ImportError:  # Airflow 2
    from airflow.decorators import dag, task

INBOX = Path(os.environ.get("AA_INBOX", "/data/inbox"))
SUPPORTED = {".csv", ".tsv", ".parquet"}


@dag(dag_id="autoanalyst_inbox", schedule="@hourly", start_date=datetime(2026, 1, 1), catchup=False,
     max_active_runs=1, tags=["autoanalyst"], default_args={"retries": 1})
def autoanalyst_inbox():
    @task
    def discover() -> list[str]:
        processed = INBOX / "processed"
        processed.mkdir(parents=True, exist_ok=True)
        return sorted(str(p) for p in INBOX.iterdir() if p.is_file() and p.suffix.lower() in SUPPORTED)

    @task(max_active_tis_per_dag=2)
    def analyse(path: str) -> dict:
        from autoanalyst.config import Settings
        from autoanalyst.pipeline import run_pipeline

        run = run_pipeline(path, Settings.from_env())
        Path(path).rename(INBOX / "processed" / Path(path).name)  # idempotent: file leaves the inbox once analysed
        return {"run_id": run["run_id"], "status": run["status"], "score": run["verification"]["score"]}

    @task(trigger_rule="all_done")
    def summarise(results: list[dict]) -> None:
        from autoanalyst import store
        from autoanalyst.config import Settings

        pending = store.pending_reviews(Settings.from_env().db_path)
        print(f"{len(results)} files analysed; {len(pending)} run(s) awaiting human review")
        # Hook point: send Slack/email here with the pending run ids.

    summarise(analyse.expand(path=discover()))


autoanalyst_inbox()
