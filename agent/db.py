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
STATUS_REPOST = "Already applied (repost)"         # same ad as one you already applied to
STATUS_SUPERSEDED = "Replaced by a newer posting"  # duplicate ad you have not applied to yet

# replies to your applications (filled by agent/inbox.py)
REPLY_RANK = {"Bounced": 1, "Acknowledged": 2, "Replied": 3, "Rejected": 4, "Assessment": 5, "Interview": 6}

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
CREATE TABLE IF NOT EXISTS replies (
    msg_id      TEXT NOT NULL,
    job_key     TEXT NOT NULL,
    kind        TEXT NOT NULL,
    sender      TEXT DEFAULT '',
    subject     TEXT DEFAULT '',
    received    TEXT DEFAULT '',
    snippet     TEXT DEFAULT '',
    PRIMARY KEY (msg_id, job_key)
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
CREATE TABLE IF NOT EXISTS tailored_cvs (
    key         TEXT PRIMARY KEY,
    fingerprint TEXT NOT NULL,
    base_kind   TEXT NOT NULL,
    pdf_path    TEXT NOT NULL,
    source      TEXT DEFAULT 'tailored',
    note        TEXT DEFAULT '',
    model       TEXT DEFAULT '',
    created     TEXT NOT NULL
);
"""


# columns added after the first version (added to old databases automatically)
EXTRA_COLUMNS = {
    "reply": "TEXT DEFAULT ''",        # Interview / Assessment / Rejected / Replied / Acknowledged / Bounced
    "reply_at": "TEXT DEFAULT ''",
    "reply_note": "TEXT DEFAULT ''",
    "followup_at": "TEXT DEFAULT ''",  # when the one follow-up email was sent
    "message_id": "TEXT DEFAULT ''",   # Message-ID of the application email (to spot replies)
}


def now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


class JobDB:
    def __init__(self, path=DB_PATH):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)
        have = {r[1] for r in self.conn.execute("PRAGMA table_info(jobs)")}
        for col, ddl in EXTRA_COLUMNS.items():
            if col not in have:
                self.conn.execute(f"ALTER TABLE jobs ADD COLUMN {col} {ddl}")
        self.conn.commit()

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

    def update_data(self, job: Job):
        """Saves changed job details (e.g. the fit check) without touching status or dates."""
        self.conn.execute("UPDATE jobs SET data=? WHERE key=?", (json.dumps(job.to_dict()), job.key))

    def set_message_id(self, key: str, message_id: str):
        self.conn.execute("UPDATE jobs SET message_id=? WHERE key=?", (message_id or "", key))

    def set_followup(self, key: str):
        self.conn.execute("UPDATE jobs SET followup_at=? WHERE key=?", (now(), key))

    def set_reply(self, key: str, kind: str, at: str, note: str):
        self.conn.execute("UPDATE jobs SET reply=?, reply_at=?, reply_note=? WHERE key=?", (kind, at, note, key))

    def save_reply(self, msg_id: str, key: str, kind: str, sender: str, subject: str, received: str,
                   snippet: str) -> bool:
        """Returns True when this reply was not known before."""
        cur = self.conn.execute(
            "INSERT OR IGNORE INTO replies(msg_id,job_key,kind,sender,subject,received,snippet) "
            "VALUES (?,?,?,?,?,?,?)", (msg_id, key, kind, sender, subject, received, snippet))
        return cur.rowcount > 0

    def replies_for(self, key: str):
        return self.conn.execute("SELECT * FROM replies WHERE job_key=? ORDER BY received", (key,)).fetchall()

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

    # ---------- CVs tailored to each job (generateCV.bat) ----------
    def get_tailored(self, key: str):
        return self.conn.execute("SELECT * FROM tailored_cvs WHERE key=?", (key,)).fetchone()

    def save_tailored(self, key: str, fingerprint: str, base_kind: str, pdf_path: str, source: str, note: str,
                      model: str):
        self.conn.execute(
            "INSERT OR REPLACE INTO tailored_cvs(key,fingerprint,base_kind,pdf_path,source,note,model,created) "
            "VALUES (?,?,?,?,?,?,?,?)", (key, fingerprint, base_kind, pdf_path, source, note, model, now()))

    def commit(self):
        self.conn.commit()

    @staticmethod
    def job_of(row) -> Job:
        return Job.from_dict(json.loads(row["data"]))
