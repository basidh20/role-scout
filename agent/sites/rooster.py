"""rooster.jobs scraper.

The job list loads 20 jobs at a time with a "Load More" button, so the list uses a
browser. Each job page carries its full data as JSON, so job pages use plain HTTP.
"""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timedelta

from bs4 import BeautifulSoup

from ..models import APPLY_EMAIL, APPLY_EXTERNAL, APPLY_SITE_FORM, Job
from . import common

log = logging.getLogger("rooster")
HOME = "https://rooster.jobs/"


def _posted_date(text: str):
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{2,4})", text or "")
    if not m:
        return None
    d, mth, y = (int(x) for x in m.groups())
    y = y + 2000 if y < 100 else y
    try:
        return datetime(y, mth, d)
    except ValueError:
        return None


def parse_listing(html: str) -> list[Job]:
    soup = BeautifulSoup(html, "html.parser")
    jobs = []
    for item in soup.select("div.job-item"):
        a = item.select_one("a.job-title")
        if not a or not a.get("href"):
            continue
        m = re.search(r"/jobs/(\d+)", a["href"])
        if not m:
            continue
        title = a.get_text(" ", strip=True)
        comp = item.select_one("button.company a") or item.select_one(".company")
        cls = item.select_one(".job-class span")
        items = [s.get_text(" ", strip=True) for s in item.select(".data-row .item > span")]
        posted = item.select_one(".posted-on-label span")
        posted_txt = posted.get_text(strip=True) if posted else ""
        pd = _posted_date(posted_txt)
        jobs.append(Job(
            site="rooster",
            job_id=m.group(1),
            title=title,
            company=comp.get_text(" ", strip=True) if comp else "",
            url=f"https://rooster.jobs/jobs/{m.group(1)}",
            category=cls.get_text(" ", strip=True) if cls else "",
            job_type=items[0] if items else "",
            location=items[1] if len(items) > 1 else "",
            posted=pd.strftime("%Y-%m-%d") if pd else posted_txt.replace("Posted on", "").strip(),
        ))
    return jobs


def _markdown_to_text(md: str) -> str:
    t = re.sub(r"[#*_`>]+", " ", md or "")
    t = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", r"\1 \2", t)
    return common.collapse(t)


def parse_job_page(html: str, job: Job) -> None:
    m = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', html, re.S)
    data = {}
    if m:
        try:
            data = json.loads(m.group(1))["props"]["pageProps"].get("job") or {}
        except (ValueError, KeyError, TypeError):
            data = {}
    if data:
        job.description = _markdown_to_text(data.get("description", ""))
        tags = data.get("tags") or []
        if tags:
            job.description += "\n\nTags: " + ", ".join(map(str, tags))
        if data.get("jobType"):
            job.job_type = str(data["jobType"]).replace("-", " ").title()
        if data.get("active") is False:
            job.expired = True
        if data.get("customQuestions"):
            job.notes.append("The application form has extra questions")
    else:
        soup = BeautifulSoup(html, "html.parser")
        reader = soup.select_one(".reader")
        job.description = common.collapse(reader.get_text("\n", strip=True)) if reader else ""
    job.description_source = "text" if job.description else "title only"

    email = common.find_apply_email(job.description)
    if email:
        job.apply_method, job.apply_email = APPLY_EMAIL, email
        job.apply_note = "Email address given in the job description"
    elif "Submit Application" in html:
        job.apply_method = APPLY_SITE_FORM
        job.apply_note = "Rooster application form (reCAPTCHA)"
    else:
        job.apply_method = APPLY_EXTERNAL
        job.apply_note = "Apply through the link on the job page"


def _load_listing(settings: dict) -> str:
    cfg = settings["sites"]["rooster"]
    max_more = int(cfg.get("max_load_more", 10))
    oldest_allowed = datetime.now() - timedelta(days=int(cfg.get("stop_when_older_than_days", 10)))
    with common.browser(settings) as ctx:
        page = ctx.new_page()
        page.goto(HOME, wait_until="domcontentloaded")
        page.wait_for_selector("div.job-item", timeout=45000)
        for i in range(max_more):
            dates = [d for d in (_posted_date(t) for t in page.locator(".posted-on-label span").all_inner_texts()) if d]
            if dates and min(dates) < oldest_allowed:
                break
            btn = page.get_by_text("Load More", exact=True)
            if btn.count() == 0:
                break
            before = page.locator("div.job-item").count()
            btn.first.scroll_into_view_if_needed()
            btn.first.click()
            try:
                page.wait_for_function(
                    f"document.querySelectorAll('div.job-item').length > {before}", timeout=20000
                )
            except Exception:
                break
            common.polite_pause()
        html = page.content()
        page.close()
    return html


def fetch(settings: dict, matcher, ocr=None, known=None) -> list[Job]:
    html = _load_listing(settings)
    rows = parse_listing(html)
    log.info("rooster: %d recent jobs listed", len(rows))
    candidates = [j for j in rows if matcher.title_prefilter(j.title, j.job_type, j.category)]
    todo = [j for j in candidates if not common.reuse_known(j, known)]
    log.info("rooster: %d internship candidates (%d already known), opening %d pages",
             len(candidates), len(candidates) - len(todo), len(todo))
    s = common.session()
    for job in todo:
        try:
            parse_job_page(common.get(s, job.url).text, job)
            common.mark_fetched(job)
        except Exception as e:
            log.warning("rooster job failed %s: %s", job.url, e)
            job.description_source = "title only"
        common.polite_pause()
    return candidates
