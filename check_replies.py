"""Checks Gmail (read-only) for replies to your applications and updates the tracker's Reply column.

Double-click check_replies.bat. Every search run does this too. Nothing in Gmail is changed:
the mailbox is opened read-only, so emails stay unread and in place.
"""
from __future__ import annotations

import sys

from agent import config
from agent.db import REPLY_RANK, JobDB
from agent.inbox import check_replies
from agent.report import write_tracker


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    config.ensure_dirs()
    config.load_env()
    log = config.setup_logging("replies")
    settings = config.load_settings()
    db = JobDB()
    try:
        res = check_replies(db, log)
        if res.get("error"):
            print(f"Could not check replies: {res['error']}")
            return 1
        print(f"Checked {res['checked']} emails since your first application.")
        if res["new"]:
            print("\nNew replies:")
            for kind, job, subject, day in sorted(res["new"], key=lambda t: -REPLY_RANK.get(t[0], 0)):
                print(f"  {kind:12} {day}  {job.company} - {job.title}\n{'':27}{subject}")
        else:
            print("No new replies.")
        rows = [r for r in db.all_rows() if r["reply"]]
        if rows:
            print("\nAll replies so far:")
            for r in sorted(rows, key=lambda r: (-REPLY_RANK.get(r["reply"], 0), r["reply_at"])):
                j = db.job_of(r)
                print(f"  {r['reply']:12} {r['reply_at'][:10]}  {j.company} - {j.title}")
        write_tracker(db, int(settings.get("min_score", 30)))
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
