"""Builds the application email from config/email_template.txt and sends it through Gmail."""
from __future__ import annotations

import mimetypes
import os
import re
import smtplib
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from pathlib import Path

from .config import ROOT, SENT_DIR, load_email_template
from .models import Job


def _join(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def _pick_project_line(profile: dict, job: Job) -> str:
    roles = [r.strip() for r in (job.role or "").split(",") if r.strip()]
    have = set(job.matched_skills) | set(job.secondary_matches)
    best, best_score, default = "", 0, ""
    for entry in profile.get("project_lines", []):
        when = entry.get("when") or []
        if not when:
            default = default or entry.get("text", "")
            continue
        score = sum(2 for w in when if w in roles) + sum(1 for w in when if w in have)
        if score > best_score:
            best, best_score = entry.get("text", ""), score
    return best or default


def _skills_sentence(profile: dict, job: Job) -> str:
    """'I have hands-on experience with ...' - only skills that are on YOUR CV (profile.yaml skills)."""
    skip = set(profile.get("email_exclude_skills", []))
    order = [s for s in profile["skills"].keys() if s not in skip]
    matched = [s for s in order if s in job.matched_skills]
    related = {"ASP.NET Core": "C#", "Spring Boot": "Java", "Flask": "Python", "Django": "Python",
               "Laravel": "PHP", "Express": "JavaScript", "React": "JavaScript"}
    related_first = [related[s] for s in matched if s in related]
    # pad with your core skills (profile.yaml email_core_skills, else the first skills on your CV)
    core = list(profile.get("email_core_skills") or order[:4])
    for extra in related_first + core:
        if len(matched) >= 4:
            break
        if extra in order and extra not in matched:      # never a skill that is not on the CV
            matched.append(extra)
    matched = [{"Microservices": "microservices"}.get(s, s) for s in matched[:5]]
    if not matched:
        return "I have built several projects during my degree, working both individually and in teams."
    return f"I have hands-on experience with {_join(matched)} through my university and team projects."


def clean_title(title: str) -> str:
    """Drops location tails like ' | Colombo 03' from board titles."""
    title = re.sub(r"\s[?\ufffd]\s", " - ", title or "")      # a dash the job site lost ("Intern ? Information Technology")
    return re.sub(r"\s*\|\s*.*$", "", title).strip() or title


def company_name(job: Job) -> str:
    return job.company if job.company and "withheld" not in job.company.lower() else "your company"


TAILORED_TEMPLATE = "tailored_template.txt"
_SLOT = "\x00LETTER\x00"


def compose(profile: dict, job: Job, paragraphs: str = "") -> tuple[str, str]:
    """Subject + body. With `paragraphs` (a checked tailored letter) the tailored template is used,
    otherwise the standard email_template.txt."""
    tailored = bool(paragraphs) and (ROOT / "config" / TAILORED_TEMPLATE).exists()
    subject_tpl, body_tpl = load_email_template(TAILORED_TEMPLATE if tailored else "email_template.txt")
    fields = {
        "job_title": clean_title(job.title),
        "company": company_name(job),
        "letter_paragraphs": _SLOT,
        "site_name": job.site_name,
        "ref_part": f" (Ref: {job.ref_no})" if job.ref_no else "",
        "skills_sentence": _skills_sentence(profile, job),
        "project_sentence": _pick_project_line(profile, job),
        **{k: v for k, v in profile.items() if isinstance(v, str)},
    }
    subject = subject_tpl.format(**fields)
    body = body_tpl.format(**fields)
    body = re.sub(r"[ \t]+\n", "\n", body)
    # signature lines like "{linkedin} | {github}" when one of them is empty
    body = "\n".join(re.sub(r"^\s*\|\s*|\s*\|\s*$", "", ln) if "|" in ln else ln for ln in body.split("\n"))
    body = re.sub(r"\n{3,}", "\n\n", body).rstrip()
    if tailored:
        body = body.replace(_SLOT, paragraphs.strip())
    return subject, body


def build_message(profile: dict, job: Job, subject: str, body: str, bcc_self: bool, cv: Path) -> EmailMessage:
    """`cv` = the CV chosen for this job (agent.cv_picker). The attachment name is always the same."""
    sender = os.environ.get("GMAIL_ADDRESS") or profile["email"]
    msg = EmailMessage()
    msg["From"] = formataddr((profile["name"], sender))
    msg["To"] = job.apply_email
    msg["Subject"] = subject
    msg["Reply-To"] = profile["email"]
    msg["Message-ID"] = make_msgid(domain=sender.split("@")[-1])
    if bcc_self:
        msg["Bcc"] = sender
    msg.set_content(body)
    if not cv.exists():
        raise FileNotFoundError(f"CV not found at {cv}")
    ctype, _ = mimetypes.guess_type(cv.name)
    maintype, subtype = (ctype or "application/pdf").split("/", 1)
    from .cv_picker import send_name
    nice_name = send_name(profile, cv.suffix)
    msg.add_attachment(cv.read_bytes(), maintype=maintype, subtype=subtype, filename=nice_name)
    return msg


def save_copy(msg: EmailMessage, job: Job, stamp: str, preview: bool) -> Path:
    SENT_DIR.mkdir(parents=True, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9]+", "_", f"{job.company}_{job.title}")[:70]
    path = SENT_DIR / f"{'PREVIEW_' if preview else ''}{stamp}_{safe}.eml"
    path.write_bytes(bytes(msg))
    return path


class GmailSender:
    def __init__(self, settings: dict):
        a = settings["apply"]
        self.host, self.port = a.get("smtp_host", "smtp.gmail.com"), int(a.get("smtp_port", 587))
        self.user = os.environ.get("GMAIL_ADDRESS", "")
        self.password = os.environ.get("GMAIL_APP_PASSWORD", "").replace(" ", "")
        self.smtp = None

    def ready(self) -> tuple[bool, str]:
        if not self.user or not self.password:
            return False, "GMAIL_ADDRESS / GMAIL_APP_PASSWORD missing in the .env file"
        return True, ""

    def __enter__(self):
        self.smtp = smtplib.SMTP(self.host, self.port, timeout=60)
        self.smtp.starttls()
        self.smtp.login(self.user, self.password)
        return self

    def send(self, msg: EmailMessage):
        self.smtp.send_message(msg)

    def __exit__(self, *exc):
        try:
            self.smtp.quit()
        except Exception:
            pass
