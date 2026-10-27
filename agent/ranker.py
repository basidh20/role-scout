"""Learns from your own choices which internships you go for, and ranks the rest the same way.

  Picks:  jobs you marked Y (or applied to).
  Passes: jobs you marked N, or that sat in the tracker for more than 3 days without a Y.

A small word-count model (naive Bayes) over: role type, CV type, site, how you apply,
your matching skills and the words in the title. It runs on your laptop only.
"Pick %" = how much a job looks like the ones you usually pick. It is blank until there
are at least 8 picks and 8 passes to learn from.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from datetime import datetime, timedelta

from .db import STATUS_APPLIED, STATUS_MANUAL, STATUS_SEEN, STATUS_SKIPPED
from .history import clean_title
from .models import SITE_NAMES, Job

PASSED_OVER_DAYS = 3
MIN_EACH = 8
STOP = {"intern", "internship", "internships", "interns", "trainee", "trainees", "the", "and", "for", "with",
        "of", "in", "at", "to", "a", "an", "program", "programme", "opportunity", "opportunities", "position",
        "role", "student", "students", "undergraduate", "undergraduates", "job", "vacancy", "vacancies"}
HOW = {"EMAIL": "jobs the agent emails", "SITE_FORM_OPEN": "ITPro form jobs", "LOGIN": "login-only jobs",
       "SITE_FORM": "reCAPTCHA-form jobs", "EXTERNAL": "company-portal jobs", "UNKNOWN": "unclear-apply jobs"}


def features(job: Job, cv_kind: str) -> set[str]:
    f = {"site:" + job.site, "how:" + (job.apply_method or "UNKNOWN")}
    for r in (job.role or "").split(","):
        if r.strip():
            f.add("role:" + r.strip())
    if cv_kind:
        f.add("cv:" + cv_kind)
    for s in job.matched_skills or []:
        f.add("skill:" + s)
    for w in re.findall(r"[a-z][a-z0-9+#.]*", clean_title(job.title).lower()):
        w = w.strip(".")
        if len(w) > 1 and w not in STOP:
            f.add("word:" + w)
    return f


def describe(feature: str) -> str:
    kind, _, v = feature.partition(":")
    return {"role": f"{v} roles", "cv": f"{v}-CV jobs", "site": SITE_NAMES.get(v, v), "how": HOW.get(v, v),
            "skill": f"{v} jobs", "word": f"'{v}' in the title"}.get(kind, v)


def label(row, now: datetime):
    """1 = you picked it, 0 = you passed on it, None = not decided yet."""
    status, decision = row["status"], (row["decision"] or "")
    if decision == "Y" or status in (STATUS_APPLIED, STATUS_MANUAL):
        return 1
    if decision == "N" or status == STATUS_SKIPPED:
        return 0
    if status == STATUS_SEEN:
        try:
            first = datetime.strptime(row["first_seen"][:16], "%Y-%m-%d %H:%M")
        except ValueError:
            return None
        if now - first > timedelta(days=PASSED_OVER_DAYS):
            return 0
    return None


class Ranker:
    def __init__(self, db, cv_kind):
        self.cv_kind = cv_kind                     # callable: job -> "SE" / "QA" / ...
        self.pos, self.neg = Counter(), Counter()
        self.npos = self.nneg = 0
        self.own: dict[str, tuple[int, set]] = {}  # key -> (label, features), for leave-one-out
        now = datetime.now()
        for row in db.all_rows():
            lab = label(row, now)
            if lab is None:
                continue
            job = db.job_of(row)
            f = features(job, cv_kind(job))
            self.own[row["key"]] = (lab, f)
            if lab:
                self.pos.update(f)
                self.npos += 1
            else:
                self.neg.update(f)
                self.nneg += 1
        self.ready = self.npos >= MIN_EACH and self.nneg >= MIN_EACH

    def score(self, job: Job) -> tuple[int | None, str]:
        """(Pick % 0-100, short reason). The job's own Y/N is left out, so it can't vote for itself."""
        if not self.ready:
            return None, ""
        npos, nneg = self.npos, self.nneg
        own = self.own.get(job.key)
        if own:
            npos, nneg = (npos - 1, nneg) if own[0] else (npos, nneg - 1)
        contrib = []
        for x in features(job, self.cv_kind(job)):
            p, n = self.pos[x], self.neg[x]
            if own and x in own[1]:
                p, n = (p - 1, n) if own[0] else (p, n - 1)
            if p + n < 2:
                continue                           # seen once: too little to learn from
            w = math.log(((p + 1) / (npos + 2)) / ((n + 1) / (nneg + 2)))
            contrib.append((w, x))
        logit = math.log((npos + 1) / (nneg + 1))
        if contrib:
            logit += sum(w for w, _ in contrib) / math.sqrt(len(contrib))
        pct = round(100 / (1 + math.exp(-logit)))
        contrib.sort(key=lambda t: abs(t[0]), reverse=True)
        ups = [describe(x) for w, x in contrib if w > 0.3][:2]
        downs = [describe(x) for w, x in contrib if w < -0.3][:2]
        why = (["you often pick " + ", ".join(ups)] if ups else []) + \
              (["you usually pass on " + ", ".join(downs)] if downs else [])
        return pct, "; ".join(why)

    def rank_value(self, job: Job) -> float:
        pick, _ = self.score(job)
        return job.score if pick is None else (job.score + pick) / 2
