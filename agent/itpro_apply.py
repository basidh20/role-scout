"""Submits ITPro.lk "Apply now" forms (name, email, cover letter, CV).

Sends exactly what the browser sends when you press "Send application":
a multipart POST of the form, with the "Email me a copy of my job application"
box ticked (copy_applicant=on), so ITPro emails you a copy of every submission.

Safety checks for each job:
  - the form must still be on the job page and reCAPTCHA must be off
    (otherwise the job is handed back to you to apply yourself)
  - ITPro's own "/apply-status" check is asked first: if this email already
    applied to the job (by hand or by the agent), it is NOT sent again
  - after sending, the same check must show the new application, otherwise
    the job is marked Failed
"""
from __future__ import annotations

import logging
import mimetypes
import re
from datetime import datetime
from pathlib import Path

from bs4 import BeautifulSoup

from .config import SENT_DIR
from .models import Job
from .sites import common

log = logging.getLogger("itpro_apply")
BASE = "https://itpro.lk"
STATUS_URL = BASE + "/apply-status"
MAX_CV_BYTES = 3 * 1024 * 1024
CV_SUFFIX = ".pdf"


class FormUnavailable(Exception):
    """The ITPro form can't be used for this job (closed, removed, or reCAPTCHA on)."""


class ItproFormSender:
    def __init__(self, profile: dict):
        self.name = profile["name"][:50]
        self.email = profile["email"][:50]
        # same file name for every CV version (the employer never sees "SE" / "QA" etc.)
        from .cv_picker import send_name
        self.cv_name = send_name(profile, CV_SUFFIX)
        self.s = common.session()

    @staticmethod
    def _cv_file(cv: Path) -> tuple[bytes, str]:
        """Bytes + content type of the CV chosen for this job (agent.cv_picker)."""
        if not cv.exists():
            raise FileNotFoundError(f"CV not found at {cv}")
        if cv.stat().st_size > MAX_CV_BYTES:
            raise ValueError(f"CV is {cv.stat().st_size // 1024} KB - ITPro accepts at most 3 MB")
        ctype, _ = mimetypes.guess_type(cv.name)
        return cv.read_bytes(), ctype or "application/pdf"

    # ---------- checks ----------
    def _open_form(self, job: Job) -> tuple[str, str]:
        """Loads the job page; returns (form action URL, job_id) or raises FormUnavailable."""
        r = self.s.get(job.url, timeout=30)
        if r.status_code == 404:
            raise FormUnavailable("Job page no longer exists (ad removed or closed)")
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        form = soup.select_one("form#frm-apply-online")
        if form is None:
            raise FormUnavailable("The ITPro form is no longer on the job page")
        if re.search(r"enableRecaptcha:\s*true", r.text):
            raise FormUnavailable("ITPro turned on reCAPTCHA for this form")
        jid = form.select_one("input[name=job_id]")
        job_id = (jid.get("value") if jid else "") or job.job_id
        action = form.get("action") or BASE + "/apply-online/"
        return action, job_id

    def applied_date(self, job_id: str, referer: str) -> str:
        """ITPro's own check: date this email applied to the job, or '' if never."""
        r = self.s.post(STATUS_URL, data={"job_id": job_id, "email": self.email}, timeout=30,
                        headers={"X-Requested-With": "XMLHttpRequest", "Referer": referer})
        r.raise_for_status()
        try:
            return (r.json() or {}).get("applied_date") or ""
        except ValueError:
            m = re.search(r'"applied_date"\s*:\s*"([^"]+)"', r.text)
            return m.group(1) if m else ""

    # ---------- submit ----------
    def submit(self, job: Job, message: str, cv: Path) -> tuple[str, str]:
        """Returns ("applied", detail) or ("already", date). Raises on failure."""
        cv_bytes, cv_type = self._cv_file(cv)        # checked before anything is sent
        action, job_id = self._open_form(job)
        before = self.applied_date(job_id, job.url)
        if before:
            return "already", before
        data = {
            "apply_name": self.name,
            "apply_email": self.email,
            "apply_msg": message,
            "copy_applicant": "on",          # "Email me a copy of my job application" - always ticked
            "job_id": job_id,
            "recaptcha_response": "",
        }
        files = {"apply_cv": (self.cv_name, cv_bytes, cv_type)}
        r = self.s.post(action, data=data, files=files, timeout=90,
                        headers={"Referer": job.url, "Origin": BASE})
        r.raise_for_status()
        after = self.applied_date(job_id, job.url)
        page_ok = f'data-myjobs-applied-job-id="{job_id}"' in r.text
        if not after and not page_ok:
            raise RuntimeError("ITPro did not confirm the application (status check still empty)")
        return "applied", after or "confirmed on the result page"


def save_form_copy(job: Job, sender_name: str, sender_email: str, message: str, cv_name: str,
                   stamp: str, preview: bool, result: str = "", cv_kind: str = "") -> Path:
    """Keeps a text copy of what was (or would be) submitted, next to the sent emails."""
    SENT_DIR.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9]+", "_", f"{job.company}_{job.title}")[:70]
    path = SENT_DIR / f"{'PREVIEW_' if preview else ''}{stamp}_{safe}_ITPro_form.txt"
    lines = [
        f"ITPro.lk application form {'(PREVIEW - not submitted)' if preview else ''}".strip(),
        f"Job:      {job.title}",
        f"Company:  {job.company}",
        f"Link:     {job.url}",
        f"Time:     {datetime.now():%Y-%m-%d %H:%M}",
        f"Result:   {result}" if result else "",
        "",
        f"Your Name:  {sender_name}",
        f"Your Email: {sender_email}",
        f"Resume/CV:  {cv_name}" + (f"  ({cv_kind} version)" if cv_kind else ""),
        "Email me a copy of my job application: ticked",
        "",
        "Message or Cover Letter:",
        message,
    ]
    path.write_text("\n".join(l for l in lines if l is not None), encoding="utf-8")
    return path
