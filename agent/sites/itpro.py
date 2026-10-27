"""itpro.lk scraper.

ITPro.lk is an IT-only job board. The internship list (/jobs/internship?p=N) is plain
HTML, 50 jobs per page, newest first, so everything uses plain HTTP (no browser).
Most ads are applied for through ITPro's own form (name, email, cover letter, CV).
That form needs no account and currently has no reCAPTCHA, but the agent only
applies by email, so form jobs are listed for you to apply yourself.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta

from bs4 import BeautifulSoup

from ..models import APPLY_EMAIL, APPLY_EXTERNAL, APPLY_SITE_FORM, APPLY_SITE_FORM_OPEN, Job
from . import common

log = logging.getLogger("itpro")
LIST_URL = "https://itpro.lk/jobs/internship?p={page}"
JOB_RE = re.compile(r"itpro\.lk/job/(\d+)/")


def _date(value: str):
    try:
        return datetime.strptime((value or "")[:10], "%Y-%m-%d")
    except ValueError:
        return None


def parse_listing(html: str) -> list[Job]:
    soup = BeautifulSoup(html, "html.parser")
    jobs, seen = [], set()
    for card in soup.select("article.job-card"):
        a = card.select_one("a.jcl[href]")
        m = JOB_RE.search(a["href"]) if a else None
        if not m or m.group(1) in seen:
            continue
        seen.add(m.group(1))
        title = card.select_one(".jc-title")
        comp = card.select_one(".jc-company")
        # "Remote • Internship"
        place = card.select_one(".jc-company-info .la")
        parts = [p.strip() for p in (place.get_text(" ", strip=True) if place else "").split("•")]
        posted = card.select_one("time.time-posted[datetime]") or card.select_one("time[datetime]")
        pd = _date(posted.get("datetime", "")) if posted else None
        jobs.append(Job(
            site="itpro",
            job_id=m.group(1),
            title=title.get_text(" ", strip=True) if title else "",
            company=comp.get_text(" ", strip=True) if comp else "",
            url=a["href"].split("?")[0],
            location=parts[0] if parts else "",
            job_type=parts[1] if len(parts) > 1 else "",
            posted=pd.strftime("%Y-%m-%d") if pd else "",
        ))
    return jobs


def parse_job_page(html: str, job: Job) -> None:
    soup = BeautifulSoup(html, "html.parser")
    h1 = soup.select_one("h1.job-header")
    if h1 and not job.title:
        job.title = h1.get_text(" ", strip=True)
    emp = soup.select_one("#job-details-subrow .emp-name")
    if emp:
        job.company = emp.get_text(" ", strip=True) or job.company
    sub = soup.select_one("#job-details-subrow > span.la")
    if sub:
        parts = [p.strip() for p in sub.get_text(" ", strip=True).split("•")]
        job.location = parts[0] or job.location
        if len(parts) > 1 and parts[1]:
            job.job_type = parts[1]
    # category link in the footer, e.g. /jobs/software-engineering/ "Software Engineering"
    for a in soup.select(".job-action-item a[href]"):
        if re.search(r"itpro\.lk/jobs/[a-z-]+/?$", a["href"]) and a.get("title"):
            job.category = a["title"].strip()
            break
    t = soup.select_one(".job-action-item time[datetime]")
    if t and not job.posted:
        pd = _date(t["datetime"])
        job.posted = pd.strftime("%Y-%m-%d") if pd else ""

    desc = soup.select_one("section#job-description")
    if desc:
        for h in desc.select("h2.visually-hidden"):
            h.decompose()
        job.description = common.collapse(desc.get_text("\n", strip=True))
    job.description_source = "text" if job.description else "title only"

    email = common.find_apply_email(job.description)
    form = soup.select_one("form#frm-apply-online")
    if email:
        job.apply_method, job.apply_email = APPLY_EMAIL, email
        job.apply_note = "Email address given in the job description"
    elif form is not None:
        if re.search(r"enableRecaptcha:\s*true", html):
            job.apply_method = APPLY_SITE_FORM
            job.apply_note = "ITPro.lk application form (reCAPTCHA)"
        else:
            job.apply_method = APPLY_SITE_FORM_OPEN
            job.apply_note = "ITPro.lk 'Apply now' form on the job page: name, email, cover letter, CV upload"
    else:
        job.apply_method = APPLY_EXTERNAL
        job.apply_note = "ITPro 'Apply now' button opens the company's own careers page"


def fetch(settings: dict, matcher, ocr=None, known=None) -> list[Job]:
    cfg = settings["sites"].get("itpro", {})
    max_pages = int(cfg.get("max_pages", 3))
    oldest_allowed = datetime.now() - timedelta(days=int(cfg.get("stop_when_older_than_days", 21)))
    s = common.session()
    rows, seen = [], set()
    for page in range(1, max_pages + 1):
        try:
            batch = parse_listing(common.get(s, LIST_URL.format(page=page)).text)
        except Exception as e:
            log.warning("itpro list page %d failed: %s", page, e)
            break
        batch = [j for j in batch if j.job_id not in seen]
        if not batch:
            break
        seen.update(j.job_id for j in batch)
        rows += [j for j in batch if not (_date(j.posted) and _date(j.posted) < oldest_allowed)]
        dates = [d for d in (_date(j.posted) for j in batch) if d]
        if dates and min(dates) < oldest_allowed:
            break
        common.polite_pause()
    log.info("itpro: %d recent internships listed", len(rows))
    candidates = [j for j in rows if matcher.title_prefilter(j.title, j.job_type, j.category)]
    todo = [j for j in candidates if not common.reuse_known(j, known)]
    log.info("itpro: %d internship candidates (%d already known), opening %d pages",
             len(candidates), len(candidates) - len(todo), len(todo))
    for job in todo:
        try:
            parse_job_page(common.get(s, job.url).text, job)
            common.mark_fetched(job)
        except Exception as e:
            log.warning("itpro job failed %s: %s", job.url, e)
            job.description_source = "title only"
        common.polite_pause()
    return candidates
