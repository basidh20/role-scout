"""Chooses which CV to send for a job (settings in the 'cv:' section of config/profile.yaml).

How it decides (job TITLE only - the title is what the employer is hiring for):
  1. Every CV type whose words appear in the title is a candidate.
  2. "Weak" words (e.g. a bare "software" or "web") only count when no other
     specific type (DevOps / QA / BA) is in the title, so "Software QA Intern"
     gets the QA CV but "Software Intern" gets the SE CV.
  3. The first candidate in `priority` wins (SE, then DevOps, then QA, then BA).
  4. A title with none of them (AI/ML, data science, "IT Intern", ...) gets the default (General).

BA rule: a BA internship is only kept and applied to when the job ad mentions
computer science or IT (the `ba_needs_any_of` words, or "IT" written in capitals
inside a normal sentence). Otherwise it is left out of the tracker and never sent.
This also holds when you have no separate BA CV (a BA job then gets the default CV).

You don't need all five CVs: list only the ones you have under `cv: files:` (one General CV is
enough - every job then gets it, tailored to the ad). The title words can live under `cv:` or
under a separate `cv_rules:` section; both are read.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .config import ROOT
from .models import Job

MAX_CV_BYTES = 3 * 1024 * 1024        # ITPro.lk upload limit; also a sane email size
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
URL_RE = re.compile(r"(https?://|www\.)\S+", re.I)
IT_ACRONYM_RE = re.compile(r"\bIT\b")          # case-sensitive on purpose ("it" is a normal word)


def send_name(profile: dict, suffix: str = ".pdf") -> str:
    """The file name employers see for every CV (profile.yaml -> cv: send_as)."""
    name = str((profile.get("cv") or {}).get("send_as") or "").strip()
    if not name:
        name = f"{profile['name'].replace('.', '').replace(' ', '_')}_CV{suffix}"
    if not name.lower().endswith(suffix.lower()):
        name = re.sub(r"\.[A-Za-z0-9]+$", "", name) + suffix
    return re.sub(r'[\\/:*?"<>|]+', "_", name)


@dataclass
class CvChoice:
    kind: str            # SE / DevOps / QA / BA / General
    path: Path
    reason: str          # what in the title decided it
    blocked: str = ""    # not empty -> do NOT apply to this job (the reason)

    @property
    def label(self) -> str:
        return f"{self.kind} - NOT SENT ({self.blocked})" if self.blocked else self.kind


def _clean(text: str) -> str:
    text = EMAIL_RE.sub(" ", text or "")
    return URL_RE.sub(" ", text)


def _title_only(title: str) -> str:
    """Drops location tails like ' | Colombo 03' from board titles."""
    return re.sub(r"\s*\|\s*.*$", "", title or "").strip() or (title or "")


def _compile(patterns) -> list[re.Pattern]:
    return [re.compile(p, re.I) for p in (patterns or [])]


class CvPicker:
    def __init__(self, profile: dict):
        cfg = dict(profile.get("cv_rules") or {})
        cfg.update(profile.get("cv") or {})
        if not cfg.get("files"):
            raise ValueError("config/profile.yaml has no 'cv: files:' section - the agent does not know which CVs to send")
        self.files = {k: ROOT / v for k, v in cfg["files"].items()}
        self.priority = [k for k in (cfg.get("priority") or [])]
        self.default = cfg.get("default", "General")
        self.strong = {k: _compile(v) for k, v in (cfg.get("title_terms") or {}).items()}
        self.weak = {k: _compile(v) for k, v in (cfg.get("weak_title_terms") or {}).items()}
        self.ba_kind = cfg.get("ba_type", "BA")
        self.ba_terms = _compile(cfg.get("ba_needs_any_of"))
        for kind in self.priority + [self.default]:
            if kind not in self.files:
                raise ValueError(f"profile.yaml 'cv:' lists '{kind}' but has no file for it under 'files:'")

    # ---------- files ----------
    def check_files(self) -> list[str]:
        """Problems with the CV files (missing, empty, too big, not a PDF). Empty list = all good."""
        problems = []
        for kind, path in self.files.items():
            if not path.exists():
                problems.append(f"{kind} CV missing: {path}")
                continue
            size = path.stat().st_size
            if size == 0:
                problems.append(f"{kind} CV is empty: {path}")
            elif size > MAX_CV_BYTES:
                problems.append(f"{kind} CV is {size // 1024} KB - ITPro.lk accepts at most 3 MB: {path}")
            elif path.suffix.lower() == ".pdf" and not path.read_bytes()[:5] == b"%PDF-":
                problems.append(f"{kind} CV is not a valid PDF: {path}")
        return problems

    # ---------- BA rule ----------
    def ba_ad_ok(self, job: Job) -> str:
        """The computer science / IT wording found in the ad ('' if none)."""
        text = f"{_title_only(job.title)}\n{_clean(job.description)}"
        for rx in self.ba_terms:
            m = rx.search(text)
            if m:
                return m.group(0).strip()
        for m in IT_ACRONYM_RE.finditer(text):
            window = text[max(0, m.start() - 25): m.end() + 25]
            if sum(ch.islower() for ch in window) >= 3:     # skip ALL-CAPS lines (OCR'd shouting)
                return "IT"
        return ""

    # ---------- choice ----------
    def kind_for_title(self, title: str) -> tuple[str, str]:
        """(CV type, the title words that decided it)."""
        t = _title_only(title)
        found: dict[str, str] = {}
        for kind, regs in self.strong.items():
            for rx in regs:
                m = rx.search(t)
                if m:
                    found[kind] = m.group(0).strip()
                    break
        specific = [k for k in found if k not in (self.default,)]
        for kind, regs in self.weak.items():
            if kind in found:
                continue
            if any(k != kind for k in specific):
                continue            # weak word loses to a specific type, e.g. "Software QA" -> QA
            for rx in regs:
                m = rx.search(t)
                if m:
                    found[kind] = m.group(0).strip()
                    break
        for kind in self.priority:
            if kind in found:
                return kind, found[kind]
        if self.default in found:
            return self.default, found[self.default]
        return self.default, ""

    def _title_is(self, kind: str, title: str) -> bool:
        t = _title_only(title)
        return any(rx.search(t) for rx in self.strong.get(kind, []))

    def choose(self, job: Job) -> CvChoice:
        kind, word = self.kind_for_title(job.title)
        reason = f"title says '{word}'" if word else "no specific role in the title"
        choice = CvChoice(kind=kind, path=self.files[kind], reason=reason)
        is_ba = kind == self.ba_kind or (self.ba_kind not in self.files and self._title_is(self.ba_kind, job.title))
        if is_ba and self.ba_terms:
            hit = self.ba_ad_ok(job)
            if hit:
                choice.reason += f"; ad mentions '{hit}'"
            else:
                choice.blocked = "BA role but the ad does not mention computer science or IT"
        return choice
