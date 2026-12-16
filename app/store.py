"""SQLite job store. Single file, WAL, no external service."""
import json
import os
import sqlite3
import threading
import time
import uuid
from typing import Any, Dict, List, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    idempotency_key TEXT,
    status TEXT NOT NULL,
    tier TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    request_id TEXT,
    params TEXT,
    result TEXT,
    error TEXT,
    attempts INTEGER DEFAULT 0,
    waiting_until REAL,
    waiting_for TEXT
);
CREATE INDEX IF NOT EXISTS idx_jobs_idem ON jobs(idempotency_key);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
CREATE TABLE IF NOT EXISTS gpu_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ts REAL NOT NULL,
    outcome TEXT,
    detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_gpu_runs_ts ON gpu_runs(ts);
"""

TERMINAL = ("succeeded", "failed", "canceled")


def now_ts() -> float:
    return time.time()


def iso(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


class JobStore:
    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
        self._lock = threading.Lock()
        with self._conn() as conn:
            conn.executescript(SCHEMA)
            cols = {row["name"] for row in conn.execute("PRAGMA table_info(jobs)")}
            for name, kind in (("waiting_until", "REAL"), ("waiting_for", "TEXT")):
                if name not in cols:  # existing databases from an older build
                    conn.execute(f"ALTER TABLE jobs ADD COLUMN {name} {kind}")

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=15)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def create(self, tier: str, params: Dict[str, Any], request_id: str, idempotency_key: Optional[str] = None) -> Dict[str, Any]:
        job_id = "job_" + uuid.uuid4().hex[:16]
        ts = now_ts()
        with self._lock, self._conn() as conn:
            conn.execute(
                "INSERT INTO jobs (id, idempotency_key, status, tier, created_at, updated_at, request_id, params)"
                " VALUES (?,?,?,?,?,?,?,?)",
                (job_id, idempotency_key, "queued", tier, ts, ts, request_id, json.dumps(params)),
            )
        return self.get(job_id)

    def get(self, job_id: str) -> Optional[Dict[str, Any]]:
        with self._conn() as conn:
            row = conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return self._row(row) if row else None

    def find_by_idempotency(self, key: str) -> Optional[Dict[str, Any]]:
        with self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE idempotency_key=? ORDER BY created_at DESC LIMIT 1", (key,)
            ).fetchone()
        return self._row(row) if row else None

    def update(self, job_id: str, **fields: Any) -> None:
        if not fields:
            return
        fields["updated_at"] = now_ts()
        cols = ", ".join(f"{k}=?" for k in fields)
        values: List[Any] = []
        for key, value in fields.items():
            values.append(json.dumps(value) if key in ("result", "error", "params") and value is not None else value)
        values.append(job_id)
        with self._lock, self._conn() as conn:
            conn.execute(f"UPDATE jobs SET {cols} WHERE id=?", values)

    def claim_next(self) -> Optional[Dict[str, Any]]:
        with self._lock, self._conn() as conn:
            row = conn.execute(
                "SELECT * FROM jobs WHERE status='queued' ORDER BY created_at ASC LIMIT 1"
            ).fetchone()
            if not row:
                return None
            conn.execute(
                "UPDATE jobs SET status='running', updated_at=?, attempts=attempts+1 WHERE id=?",
                (now_ts(), row["id"]),
            )
        return self.get(row["id"])

    def count_status(self, status: str) -> int:
        with self._conn() as conn:
            row = conn.execute("SELECT COUNT(*) AS n FROM jobs WHERE status=?", (status,)).fetchone()
        return int(row["n"])

    def count_ready(self, status: str = "queued") -> int:
        """Queued jobs that are actually runnable now, excluding ones parked waiting for the GPU quota."""
        with self._conn() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM jobs WHERE status=? AND (waiting_until IS NULL OR waiting_until <= ?)",
                (status, now_ts()),
            ).fetchone()
        return int(row["n"])

    def mark_waiting(self, job_id: str, waiting_for: str, until_ts: float) -> None:
        """Park a job until a condition clears (used when the GPU quota is exhausted)."""
        with self._lock, self._conn() as conn:
            conn.execute(
                "UPDATE jobs SET status='queued', waiting_for=?, waiting_until=?, updated_at=? WHERE id=?",
                (waiting_for, until_ts, now_ts(), job_id),
            )

    def due_waiting(self, now: float) -> List[str]:
        """Jobs whose wait has expired; clears the wait marker so they can be submitted again."""
        with self._lock, self._conn() as conn:
            rows = conn.execute(
                "SELECT id FROM jobs WHERE status='queued' AND waiting_until IS NOT NULL AND waiting_until <= ?",
                (now,),
            ).fetchall()
            ids = [row["id"] for row in rows]
            for job_id in ids:
                conn.execute(
                    "UPDATE jobs SET waiting_until=NULL, waiting_for=NULL, updated_at=? WHERE id=?",
                    (now_ts(), job_id),
                )
        return ids

    def record_gpu_run(self, outcome: str, detail: str = "") -> None:
        """One row per generative attempt this service started (a ZeroGPU run is spent per attempt)."""
        with self._lock, self._conn() as conn:
            conn.execute(
                "INSERT INTO gpu_runs (ts, outcome, detail) VALUES (?,?,?)",
                (now_ts(), outcome, (detail or "")[:200]),
            )

    def count_gpu_runs_since(self, since_ts: float) -> int:
        """Runs that may have cost something. A 'refused' row is a ZeroGPU quota refusal, which spends nothing."""
        with self._conn() as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM gpu_runs WHERE ts >= ? AND COALESCE(outcome,'') != 'refused'",
                (since_ts,),
            ).fetchone()
        return int(row["n"])

    def requeue_stale_running(self) -> int:
        """On startup, put jobs left in 'running' by a previous process back in the queue."""
        with self._lock, self._conn() as conn:
            cur = conn.execute("UPDATE jobs SET status='queued', updated_at=? WHERE status='running'", (now_ts(),))
            return cur.rowcount or 0

    def prune(self, row_ttl_s: int) -> int:
        cutoff = now_ts() - row_ttl_s
        with self._lock, self._conn() as conn:
            cur = conn.execute("DELETE FROM jobs WHERE created_at < ? AND status IN ('succeeded','failed','canceled')", (cutoff,))
            conn.execute("DELETE FROM gpu_runs WHERE ts < ?", (now_ts() - 7 * 86400,))
            return cur.rowcount or 0

    @staticmethod
    def _row(row: sqlite3.Row) -> Dict[str, Any]:
        return {
            "id": row["id"],
            "idempotency_key": row["idempotency_key"],
            "status": row["status"],
            "tier": row["tier"],
            "created_at": iso(row["created_at"]),
            "updated_at": iso(row["updated_at"]),
            "created_ts": row["created_at"],
            "waiting_for": row["waiting_for"],
            "waiting_until": iso(row["waiting_until"]) if row["waiting_until"] else None,
            "waiting_until_ts": row["waiting_until"],
            "request_id": row["request_id"],
            "params": json.loads(row["params"]) if row["params"] else {},
            "result": json.loads(row["result"]) if row["result"] else None,
            "error": json.loads(row["error"]) if row["error"] else None,
        }
