"""Remembers what you already applied to - across runs - so a reposted ad is never applied to twice.

topjobs (and other boards) often repost the same internship under a new ID. Each repost
looks like a new job, so this compares company + job title (or application email + title)
with every application already made.

  previous(job)  -> the earlier application to the same job, or None
  reconcile(db)  -> marks reposts of applied jobs as "Already applied (repost)", and keeps
                    only the best copy of an ad that is listed more than once but not applied to yet
"""
from __future__ import annotations

import re

from .db import (STATUS_APPLIED, STATUS_NEW, STATUS_REPOST, STATUS_SEEN, STATUS_SUPERSEDED, JobDB)
from .models import APPLY_EMAIL, APPLY_SITE_FORM_OPEN, Job

_COMPANY_NOISE = re.compile(r"\((pvt|private)\)|\b(pvt|private|ltd|limited|plc|pte|inc|llc|lk)\b\.?", re.I)


def clean_title(title: str) -> str:
    """Drops location tails like ' | Colombo 03' from board titles."""
    title = re.sub(r"\s[?\ufffd]\s", " - ", title or "")      # a dash the job site lost ("Intern ? Information Technology")
    return re.sub(r"\s*\|\s*.*$", "", title).strip() or title


def norm_company(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _COMPANY_NOISE.sub(" ", (name or "").lower()))


def norm_title(title: str) -> str:
    return re.sub(r"[^a-z0-9]", "", clean_title(title).lower())


def company_known(job: Job) -> bool:
    """'Company name withheld' or empty -> company can't be used to compare jobs."""
    return bool(norm_company(job.company)) and "withheld" not in (job.company or "").lower()


class History:
    def __init__(self, db: JobDB):
        self.applied: list[tuple] = []        # (company, title, email, row, job), oldest first
        for row in db.all_rows():
            if row["status"] == STATUS_APPLIED and row["applied_at"]:
                job = db.job_of(row)
                self.applied.append((norm_company(job.company) if company_known(job) else "",
                                     norm_title(job.title), (job.apply_email or "").lower(), row, job))
        self.applied.sort(key=lambda t: t[3]["applied_at"])

    def previous(self, job: Job):
        """The first application to the same job (repost, or the same ad on another site)."""
        c = norm_company(job.company) if company_known(job) else ""
        t, e = norm_title(job.title), (job.apply_email or "").lower()
        for ac, at, ae, row, _ in self.applied:
            if row["key"] == job.key or at != t:
                continue
            if (c and ac == c) or (e and ae == e):
                return row
        return None


def _agent_can_apply(job: Job) -> bool:
    return (job.apply_method == APPLY_EMAIL and bool(job.apply_email)) or job.apply_method == APPLY_SITE_FORM_OPEN


def reconcile(db: JobDB, log=None) -> tuple[int, int]:
    """Returns (reposts of applied jobs, duplicate ads set aside). Changes statuses only."""
    hist = History(db)
    reposts = 0
    for row in db.all_rows():
        if row["status"] not in (STATUS_NEW, STATUS_SEEN):
            continue
        prev = hist.previous(db.job_of(row))
        if prev:
            db.set_status(row["key"], STATUS_REPOST,
                          f"Same ad you applied to on {prev['applied_at'][:10]} ({prev['key']}) - not applied again")
            reposts += 1

    # the same ad listed more than once, none applied to yet: keep one
    groups: dict[tuple, list] = {}
    for row in db.all_rows():
        if row["status"] not in (STATUS_NEW, STATUS_SEEN):
            continue
        job = db.job_of(row)
        if company_known(job):
            groups.setdefault((norm_company(job.company), norm_title(job.title)), []).append((row, job))
    dupes = 0
    for items in groups.values():
        if len(items) < 2:
            continue
        # prefer the copy the agent can apply to, then the one that closes last, then the newest
        items.sort(key=lambda rj: (_agent_can_apply(rj[1]), rj[1].closing_iso or "", rj[0]["first_seen"]),
                   reverse=True)
        keep_row, keep_job = items[0]
        for row, job in items[1:]:
            if row["decision"] == "Y" and keep_row["decision"] != "Y":
                db.set_decision(keep_row["key"], "Y")      # your Y moves to the copy that is kept
            db.set_status(row["key"], STATUS_SUPERSEDED,
                          f"Same ad as {keep_job.site_name} {keep_row['key']} (kept that one)")
            dupes += 1
    db.commit()
    if log and (reposts or dupes):
        log.info("Reposts of jobs you applied to: %d | duplicate ads set aside: %d", reposts, dupes)
    return reposts, dupes
