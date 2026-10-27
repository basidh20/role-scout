"""SQLite history: remembers every job seen, your Y/N decision and what happened."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta

from .config import DB_PATH
from .models import Job

STATUS_NEW = "New"
STATUS_SEEN = "Waiting for your decision"
STATUS_APPLIED = "Applied"
STATUS_MANUAL = "Apply yourself (link)"
STATUS_FAILED = "Failed"
STATUS_SKIPPED = "Skipped (N)"
STATUS_EXPIRED = "Closed"

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    key         TEXT PRIMARY KEY,
    data        TEXT NOT NULL,
    first_seen  TEXT NOT NULL,
    last_seen   TEXT NOT NULL,
    decision    TEXT DEFAULT '',
    status      TEXT DEFAULT 'New',
    status_note TEXT DEFAULT '',
    applied_at  TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS letters (
    key         TEXT PRIMARY KEY,
    fingerprint TEXT NOT NULL,
    paragraphs  TEXT DEFAULT '',
    source      TEXT DEFAULT 'template',
    note        TEXT DEFAULT '',
    model       TEXT DEFAULT '',
    created     TEXT NOT NULL
);
"""


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


class JobDB:
    def __init__(self, path=DB_PATH):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    def close(self):
        self.conn.commit()
        self.conn.close()

    def get(self, key: str):
        return self.conn.execute("SELECT * FROM jobs WHERE key=?", (key,)).fetchone()

    def upsert(self, job: Job) -> bool:
        """Insert or refresh a job. Returns True when the job is new."""
        row = self.get(job.key)
        ts = now()
        if row is None:
            self.conn.execute(
                "INSERT INTO jobs(key,data,first_seen,last_seen,status) VALUES (?,?,?,?,?)",
                (job.key, json.dumps(job.to_dict()), ts, ts, STATUS_NEW),
            )
            return True
        self.conn.execute(
            "UPDATE jobs SET data=?, last_seen=? WHERE key=?",
            (json.dumps(job.to_dict()), ts, job.key),
        )
        return False

    def set_decision(self, key: str, decision: str):
        self.conn.execute("UPDATE jobs SET decision=? WHERE key=?", (decision, key))

    def set_status(self, key: str, status: str, note: str = "", applied: bool = False):
        if applied:
            self.conn.execute(
                "UPDATE jobs SET status=?, status_note=?, applied_at=? WHERE key=?",
                (status, note, now(), key),
            )
        else:
            self.conn.execute(
                "UPDATE jobs SET status=?, status_note=? WHERE key=?", (status, note, key)
            )

    def mark_seen(self, keys: list[str]):
        """After a report is produced, 'New' jobs become 'Waiting for your decision'."""
        for k in keys:
            self.conn.execute(
                "UPDATE jobs SET status=? WHERE key=? AND status=?", (STATUS_SEEN, k, STATUS_NEW)
            )

    def all_rows(self):
        return self.conn.execute("SELECT * FROM jobs").fetchall()

    def forget_old(self, days: int):
        cutoff = (datetime.now() - timedelta(days=days)).strftime("%Y-%m-%d %H:%M")
        self.conn.execute(
            "DELETE FROM jobs WHERE last_seen < ? AND status NOT IN (?, ?)",
            (cutoff, STATUS_APPLIED, STATUS_FAILED),
        )

    # ---------- saved letters (so the preview is exactly what gets sent) ----------
    def get_letter(self, key: str):
        return self.conn.execute("SELECT * FROM letters WHERE key=?", (key,)).fetchone()

    def save_letter(self, key: str, fingerprint: str, paragraphs: str, source: str, note: str, model: str):
        self.conn.execute(
            "INSERT OR REPLACE INTO letters(key,fingerprint,paragraphs,source,note,model,created) "
            "VALUES (?,?,?,?,?,?,?)", (key, fingerprint, paragraphs, source, note, model, now()))

    def commit(self):
        self.conn.commit()

    @staticmethod
    def job_of(row) -> Job:
        return Job.from_dict(json.loads(row["data"]))
