"""SQLite run registry, human-review queue and append-only audit trail."""

from __future__ import annotations

import json
import sqlite3
import time
from contextlib import closing
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  run_id TEXT PRIMARY KEY, created_at REAL, dataset TEXT, provider TEXT, model TEXT, status TEXT,
  score REAL, needs_review INTEGER, cost_usd REAL, tokens_in INTEGER, tokens_out INTEGER,
  latency_s REAL, report_path TEXT, meta_json TEXT
);
CREATE TABLE IF NOT EXISTS reviews (
  run_id TEXT PRIMARY KEY, status TEXT, reviewer TEXT, comment TEXT, updated_at REAL
);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT, ts REAL, actor TEXT, action TEXT, detail TEXT
);
"""


class ReviewConflict(ValueError):
    """The run no longer has a pending review decision to make."""


def _connect(db: Path) -> sqlite3.Connection:
    db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db, timeout=10)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def add_audit(db: Path, run_id: str, actor: str, action: str, detail: str = "") -> None:
    with closing(_connect(db)) as con, con:
        con.execute("INSERT INTO audit(run_id, ts, actor, action, detail) VALUES (?,?,?,?,?)",
                    (run_id, time.time(), actor, action, detail))


def save_run(db: Path, rec: dict) -> None:
    cols = ["run_id", "created_at", "dataset", "provider", "model", "status", "score", "needs_review",
            "cost_usd", "tokens_in", "tokens_out", "latency_s", "report_path"]
    vals = [rec.get(c) for c in cols] + [json.dumps(rec.get("meta", {}), default=str)]
    with closing(_connect(db)) as con, con:
        con.execute(f"INSERT OR REPLACE INTO runs({','.join(cols)},meta_json) VALUES ({','.join('?' * (len(cols) + 1))})", vals)
        if rec.get("needs_review"):
            con.execute("INSERT OR IGNORE INTO reviews(run_id, status, updated_at) VALUES (?, 'pending', ?)",
                        (rec["run_id"], time.time()))


def list_runs(db: Path, limit: int = 50) -> list[dict]:
    with closing(_connect(db)) as con:
        rows = con.execute("SELECT * FROM runs ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_run(db: Path, run_id: str) -> dict | None:
    with closing(_connect(db)) as con:
        row = con.execute("SELECT * FROM runs WHERE run_id=?", (run_id,)).fetchone()
    return dict(row) if row else None


def get_review(db: Path, run_id: str) -> dict | None:
    with closing(_connect(db)) as con:
        row = con.execute("SELECT * FROM reviews WHERE run_id=?", (run_id,)).fetchone()
    return dict(row) if row else None


def pending_reviews(db: Path) -> list[dict]:
    with closing(_connect(db)) as con:
        rows = con.execute(
            "SELECT r.*, v.status AS review_status FROM runs r JOIN reviews v USING(run_id) "
            "WHERE v.status='pending' AND r.status='pending_review' ORDER BY r.created_at").fetchall()
    return [dict(r) for r in rows]


def decide(db: Path, run_id: str, decision: str, reviewer: str, comment: str = "") -> None:
    if decision not in ("approved", "rejected"):
        raise ValueError("decision must be 'approved' or 'rejected'")
    if not reviewer.strip():
        raise ValueError("reviewer name is required for the audit trail")
    with closing(_connect(db)) as con, con:
        con.execute("BEGIN IMMEDIATE")
        row = con.execute(
            "SELECT r.status, v.status AS review_status FROM runs r "
            "LEFT JOIN reviews v USING(run_id) WHERE r.run_id=?", (run_id,)).fetchone()
        if row is None:
            raise KeyError(run_id)
        if row["status"] != "pending_review" or row["review_status"] != "pending":
            raise ReviewConflict("run is not pending review")
        now = time.time()
        cur = con.execute(
            "UPDATE reviews SET status=?, reviewer=?, comment=?, updated_at=? "
            "WHERE run_id=? AND status='pending'", (decision, reviewer, comment, now, run_id))
        if cur.rowcount != 1:
            raise ReviewConflict("run is not pending review")
        cur = con.execute("UPDATE runs SET status=? WHERE run_id=? AND status='pending_review'", (decision, run_id))
        if cur.rowcount != 1:
            raise ReviewConflict("run is not pending review")
        con.execute("INSERT INTO audit(run_id, ts, actor, action, detail) VALUES (?,?,?,?,?)",
                    (run_id, now, reviewer, decision, comment))


def get_audit(db: Path, run_id: str) -> list[dict]:
    with closing(_connect(db)) as con:
        rows = con.execute("SELECT * FROM audit WHERE run_id=? ORDER BY id", (run_id,)).fetchall()
    return [dict(r) for r in rows]
