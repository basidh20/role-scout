"""xpress.jobs scraper, using the same public JSON feed the website itself loads."""
from __future__ import annotations

import logging
from urllib.parse import urlencode

from bs4 import BeautifulSoup

from ..models import APPLY_EMAIL, APPLY_EXTERNAL, APPLY_LOGIN, Job
from . import common

log = logging.getLogger("xpress")
API = "https://xpress.jobs/api/jobs"
# friendly category name -> sector id used by xpress.jobs
SECTORS = {"internship-jobs": 27, "internship": 27, "it-jobs": 30, "it": 30,
           "quality-assurance": 134, "it-hware": 139, "startup": 142, "trainee": 157}
SECTOR_LABELS = {27: "Internship / Undergraduate", 30: "IT-SWare / Internet",
                 134: "Quality Assurance", 139: "IT-HWare / Networks", 142: "Startup", 157: "Trainee"}


def _search_url(sector: int, page: int, size: int = 50) -> str:
    q = {"page": page, "pageSize": size, "keyword": "", "locations": "", "sectors": sector,
         "jobTypes": "", "careerLevels": "", "sortBy": "SortedCreateDate DESC",
         "byCVLess": "false", "byWalkIn": "false"}
    return f"{API}/searchJobs?{urlencode(q)}"


def _slug(text: str) -> str:
    import re
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def item_to_job(it: dict, sector: int) -> Job:
    jid = str(it["jobId"])
    title = (it.get("jobTitle") or "").strip()
    company = (it.get("organizationName") or "").strip()
    expiry = (it.get("expiryDateOnWebsite") or "")[:10]
    days = it.get("expireDayCountDown")
    return Job(
        site="xpress",
        job_id=jid,
        title=title,
        company=company,
        url=f"https://xpress.jobs/jobs/view/{jid}/{_slug(title + ' ' + company)}",
        location=(it.get("locations") or "").strip(),
        closing=expiry + (f" ({days} days left)" if days is not None else ""),
        closing_iso=expiry,
        category=SECTOR_LABELS.get(sector, str(sector)),
        job_type=it.get("jobType") or "",
        description=(it.get("overview") or "").strip(),
        expired=bool(it.get("archived")) or (days is not None and days < 0),
    )


def apply_detail(data: dict, job: Job) -> None:
    info_html = data.get("jobInfo") or ""
    text = common.collapse(BeautifulSoup(info_html, "html.parser").get_text("\n", strip=True))
    extra = [f"Education: {data.get('education')}" if data.get("education") else "",
             f"Experience: {data.get('experience')}" if data.get("experience") else ""]
    body = "\n".join([job.description, text] + [e for e in extra if e]).strip()
    job.description = body
    job.description_source = "text" if len(text) > 80 else "title only"
    if data.get("jobHasImage") and data.get("jobImageUri"):
        job.ad_image_url = data["jobImageUri"]
    for s in data.get("sectors") or []:
        name = s.get("sectorName")
        if name and name not in job.category:
            job.category += f", {name}"

    email = common.find_apply_email(text)
    if email:
        job.apply_method, job.apply_email = APPLY_EMAIL, email
        job.apply_note = "Email address given in the job ad"
    elif data.get("isRedirected") and data.get("redirectingUrl"):
        job.apply_method = APPLY_EXTERNAL
        job.apply_note = f"Apply on the company site: {data['redirectingUrl']}"
    else:
        job.apply_method = APPLY_LOGIN
        job.apply_note = "Apply button on XpressJobs (needs an XpressJobs account)"


def fetch(settings: dict, matcher, ocr=None, known=None) -> list[Job]:
    cfg = settings["sites"]["xpress"]
    s = common.session()
    s.headers["Accept"] = "application/json"
    candidates: dict[str, Job] = {}
    for cat in cfg.get("categories", ["internship-jobs", "it-jobs"]):
        sector = SECTORS.get(cat) or int(cat)
        listed = 0
        for page in range(1, int(cfg.get("max_pages", 5)) + 1):
            items = common.get(s, _search_url(sector, page)).json()
            if not items:
                break
            listed += len(items)
            for it in items:
                job = item_to_job(it, sector)
                if job.expired or job.key in candidates:
                    continue
                if matcher.title_prefilter(job.title, job.job_type, job.category):
                    candidates[job.key] = job
            total = items[0].get("recordCount") or 0
            common.polite_pause()
            if listed >= total:
                break
        log.info("xpress %s: %d jobs listed", cat, listed)

    out = [j for j in candidates.values() if common.reuse_known(j, known)]
    todo = [j for j in candidates.values() if j not in out]
    log.info("xpress: %d internship candidates (%d already known), opening %d ads",
             len(candidates), len(out), len(todo))
    for job in todo:
        try:
            data = common.get(s, f"{API}/publishedJob?jobId={job.job_id}").json()
            apply_detail(data, job)
            common.mark_fetched(job)
            if ocr and job.description_source == "title only" and job.ad_image_url:
                text = ocr(s, job.ad_image_url)
                if text:
                    job.description += "\n" + text
                    job.description_source = "ocr"
        except Exception as e:
            log.warning("xpress job failed %s: %s", job.url, e)
            job.description_source = job.description_source or "title only"
        out.append(job)
        common.polite_pause()
    return out
