"""Decides whether a job is a tech internship and scores it against the CV skills.

Pure rule-based: regular expressions from config/profile.yaml, no external services.
"""
from __future__ import annotations

import re

from .cv_picker import CvPicker
from .models import Job

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
URL_RE = re.compile(r"(https?://|www\.)\S+", re.I)

# Categories that are already IT on each site
IT_CATEGORIES = ("it-sware", "it-hware", "it-jobs", "information & communication technology",
                 "information technology", "sdq", "hns", "software",
                 # ITPro.lk categories
                 "web development", "mobile development", "it and operations", "devops and cloud",
                 "ai and data", "hardware and networking")


def _compile(patterns):
    out = []
    for p in patterns:
        # "C" style patterns are written with capitals on purpose -> case-sensitive
        flags = 0 if p.startswith(r"\bC") else re.I
        out.append(re.compile(p, flags))
    return out


# ---------- remote / hybrid ----------
# Fully remote internships are dropped (settings.yaml -> filters: skip_fully_remote).
# Hybrid ones are kept (you still go to the office).
HYBRID_RE = re.compile(r"\bhybrid\b", re.I)
REMOTE_FIELD_RE = re.compile(r"\b(remote|work[\s-]*from[\s-]*home|wfh|anywhere)\b", re.I)
REMOTE_TEXT_RES = [re.compile(p, re.I) for p in (
    r"\b(work|working|job|employment)?\s*(mode|type|arrangement|model|location|setup|style)\s*[:\-\u2013]\s*(fully\s+|100%\s+)?(remote|work[\s-]*from[\s-]*home|wfh)\b",
    r"\b(fully|100%|completely|entirely|purely)[\s-]+remote\b",
    r"\bremote[\s-]+(only|first|internship|intern|role|position|opportunity|job|work|basis|setup|arrangement)\b",
    r"\b(this|a|the)\s+(is\s+a\s+)?(full[\s-]time\s+|part[\s-]time\s+|paid\s+|unpaid\s+)?remote\b",
    r"\bwork(ing)?\s+(fully\s+)?remotely\b",
    r"\b(work|working)\s+from\s+home\b",
)]


_SKIP_REMOTE: bool | None = None


def _skip_remote() -> bool:
    global _SKIP_REMOTE
    if _SKIP_REMOTE is None:
        try:
            from .config import load_settings
            _SKIP_REMOTE = bool((load_settings().get("filters") or {}).get("skip_fully_remote", True))
        except Exception:
            _SKIP_REMOTE = True
    return _SKIP_REMOTE


def remote_reason(job: Job) -> str:
    """Why the job looks fully remote ('' when it is on-site, hybrid or unknown, or the filter is off)."""
    if not _skip_remote():
        return ""
    fields = " ".join([job.title or "", job.location or "", job.job_type or ""])
    text = f"{fields}\n{job.description or ''}"
    if HYBRID_RE.search(text):
        return ""            # hybrid -> keep
    if REMOTE_FIELD_RE.search(job.location or "") or REMOTE_FIELD_RE.search(job.job_type or ""):
        return f"Listed as remote ({(job.location or job.job_type).strip()})"
    if re.search(r"\bremote\b", job.title or "", re.I):
        return "Title says remote"
    for rx in REMOTE_TEXT_RES:
        m = rx.search(job.description or "")
        if m:
            return f"Ad says '{m.group(0).strip()}'"
    return ""


def is_remote(job: Job) -> bool:
    return bool(remote_reason(job))


class Matcher:
    def __init__(self, profile: dict):
        self.skills = {k: _compile(v) for k, v in profile["skills"].items()}
        self.secondary = {k: _compile(v) for k, v in profile.get("secondary_skills", {}).items()}
        skill_names = " | ".join(list(profile["skills"]) + list(profile.get("secondary_skills") or {}))
        self.other = {k: regs for k, regs in ((k, _compile(v)) for k, v in (profile.get("other_tech") or {}).items())
                      if not any(r.search(skill_names) for r in regs)}     # a CV skill is never "other"
        self.roles = {k: _compile(v) for k, v in profile["roles"].items()}
        self.intern = _compile(profile["internship_terms"])
        self.exclude = _compile(profile.get("exclude_title_terms", []))
        self.flag = _compile(profile.get("flag_title_terms", []))
        self.non_tech = _compile(profile.get("non_tech_title_terms", []))
        self.cv = CvPicker(profile)

    # ---------- helpers ----------
    @staticmethod
    def _any(regexes, text: str) -> bool:
        return any(r.search(text) for r in regexes)

    def _found(self, table: dict, text: str) -> list[str]:
        return [name for name, regexes in table.items() if self._any(regexes, text)]

    @staticmethod
    def clean(text: str) -> str:
        """Remove emails and links so '.net' in 'abc@xyz.net' is not counted as .NET."""
        text = EMAIL_RE.sub(" ", text or "")
        return URL_RE.sub(" ", text)

    # ---------- gates ----------
    def is_internship(self, title: str, job_type: str = "") -> bool:
        return self._any(self.intern, title) or job_type.strip().lower() == "internship"

    def title_prefilter(self, title: str, job_type: str = "", category: str = "") -> bool:
        """Cheap check on the listing, before opening the job page."""
        if not self.is_internship(title, job_type):
            return False
        if self._any(self.exclude, title):
            return False
        role_in_title = bool(self._found(self.roles, title)) or bool(self._found(self.skills, title))
        if self._any(self.non_tech, title) and not role_in_title:
            return False
        it_cat = any(c in (category or "").lower() for c in IT_CATEGORIES)
        generic_it_title = re.search(r"\b(it|ict|computing|computer science|technology|tech|engineering|data)\b", title, re.I)
        # keep if the title shows a role, or the site lists it under IT,
        # or the title is a generic IT internship ("Intern - IT")
        return role_in_title or it_cat or bool(generic_it_title)

    # ---------- scoring ----------
    def evaluate(self, job: Job) -> bool:
        """Fills score/role/skills on the job. Returns True if it is a relevant tech internship."""
        title = job.title or ""
        if not self.title_prefilter(title, job.job_type, job.category):
            return False
        if is_remote(job):
            return False  # fully remote internships are not wanted
        cv = self.cv.choose(job)
        if cv.blocked:
            return False  # BA internship whose ad does not mention computer science / IT

        desc = self.clean(job.description)
        title_c = self.clean(title)
        full = f"{title_c}\n{desc}"

        roles_title = self._found(self.roles, title_c)
        roles_desc = self._found(self.roles, desc)
        skills = self._found(self.skills, full)
        secondary = self._found(self.secondary, full)
        other = self._found(self.other, full)
        skills_in_title = self._found(self.skills, title_c)

        it_cat = any(c in (job.category or "").lower() for c in IT_CATEGORIES) or bool(
            re.search(r"\b(it|ict|information technology|computing|computer science)\b", title, re.I))
        if not (roles_title or roles_desc or skills or it_cat):
            return False  # nothing technical about it

        score = 0
        if roles_title:
            score += 30
        elif roles_desc:
            score += 18
        elif it_cat:
            score += 20 if job.description_source == "title only" else 12
        score += min(10 * len(skills), 50)
        score += min(4 * len(secondary), 12)
        if skills_in_title:
            score += 8
        if job.description_source == "title only" and not skills:
            score += 10   # ad is an image; don't punish for unknown skills
        score = max(0, min(100, score))

        job.score = score
        job.role = ", ".join(roles_title or roles_desc) or ("IT (general)" if it_cat else "")
        job.matched_skills = skills
        job.secondary_matches = secondary
        job.other_skills = [o for o in other if o not in skills]

        flags = [m.group(0) for r in self.flag for m in [r.search(title)] if m]
        if flags:
            job.notes.append(f"Mixed level: title also says '{flags[0]}'")
        if job.description_source == "title only":
            job.notes.append("Details are in the ad image - open the link to read them")
        if cv.kind == self.cv.ba_kind:
            job.notes.append(f"BA internship kept: {cv.reason}")
        return True
