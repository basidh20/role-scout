"""topjobs.lk scraper. The site is plain server-rendered HTML, so no browser is needed."""
from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from ..models import APPLY_EMAIL, APPLY_EXTERNAL, APPLY_SITE_FORM, APPLY_UNKNOWN, Job
from . import common

log = logging.getLogger("topjobs")
BASE = "https://www.topjobs.lk"
LIST_URL = BASE + "/applicant/vacancybyfunctionalarea.jsp?FA={fa}&jst=OPEN"
AD_URL = BASE + "/employer/JobAdvertismentServlet?rid={rid}&ac={ac}&jc={jc}&ec={ec}&pg=applicant/vacancybyfunctionalarea.jsp"
CATEGORY_NAMES = {"SDQ": "IT-Sware/DB/QA/Web (SDQ)", "HNS": "IT-HWare/Networks/Systems (HNS)"}


def _text(el) -> str:
    return el.get_text(" ", strip=True) if el else ""


def _parse_date(s: str) -> str:
    s = (s or "").strip()
    for fmt in ("%a %b %d %Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except ValueError:
            pass
    return ""


def parse_listing(html: str, fa: str) -> list[Job]:
    soup = BeautifulSoup(html, "html.parser")
    jobs = []
    for tr in soup.select("tr[id^=tr]"):
        idx = tr["id"][2:]
        jc = _text(tr.find(id=f"hdnJC{idx}"))
        ec = _text(tr.find(id=f"hdnEC{idx}"))
        ac = _text(tr.find(id=f"hdnAC{idx}"))
        if not jc:
            continue
        tds = tr.find_all("td", recursive=False)
        title = re.sub(r"\s*\(\d+\)\s*$", "", _text(tr.find("h2")))
        title = re.sub(r"^[^\w(]+", "", title).strip()   # drop stray leading ". " etc.
        company = _text(tr.find("h1"))
        opening = _text(tds[4]) if len(tds) > 4 else ""
        closing = _text(tds[5]) if len(tds) > 5 else ""
        town = _text(tds[6]) if len(tds) > 6 else ""
        jobs.append(Job(
            site="topjobs",
            job_id=jc.lstrip("0") or jc,
            ref_no=jc.lstrip("0"),
            title=title,
            company=company,
            url=AD_URL.format(rid=idx, ac=ac, jc=jc, ec=ec),
            location=town,
            posted=_parse_date(opening) or opening,
            closing=_parse_date(closing) or closing,
            closing_iso=_parse_date(closing),
            category=CATEGORY_NAMES.get(fa, fa),
            description=_text(tds[3]) if len(tds) > 3 else "",
        ))
    return jobs


def parse_ad(html: str, job: Job) -> None:
    """Fills description, apply method and email from the ad page."""
    soup = BeautifulSoup(html, "html.parser")

    # structured data (dates)
    for sc in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(sc.string or "{}")
        except (ValueError, TypeError):
            continue
        if data.get("@type") == "JobPosting":
            vt = (data.get("validThrough") or "")[:10]
            if vt:
                job.closing_iso = vt
                job.closing = vt
            if data.get("datePosted"):
                job.posted = data["datePosted"][:10]

    remark = soup.find(id="remark")
    ad_text = common.collapse(remark.get_text("\n", strip=True)) if remark else ""
    img = remark.find("img") if remark else None
    if img and img.get("src"):
        job.ad_image_url = urljoin(BASE, img["src"])
    if len(ad_text) > 80:
        job.description = ad_text
        job.description_source = "text"
    else:
        job.description_source = "title only"

    # where does "apply" go?
    company_email = soup.find(id="txtAVECompanyEmail")
    email = (company_email.get("value") or "").strip() if company_email else ""
    if not email:
        email = common.find_apply_email(ad_text)
    external = None
    if remark:
        a = remark.find("a", href=True)
        if a and not a["href"].startswith("mailto:"):
            external = a["href"]

    if email:
        job.apply_method, job.apply_email = APPLY_EMAIL, email.lower()
        job.apply_note = "Employer's application email from the topjobs ad"
    elif external:
        job.apply_method = APPLY_EXTERNAL
        job.apply_note = f"Apply on the company site: {external}"
    elif soup.find(id="ave-form-panel"):
        job.apply_method = APPLY_SITE_FORM
        job.apply_note = "topjobs 'Apply by email' form (reCAPTCHA)"
    else:
        job.apply_method = APPLY_UNKNOWN


def fetch(settings: dict, matcher, ocr=None, known=None) -> list[Job]:
    cfg = settings["sites"]["topjobs"]
    s = common.session()
    candidates: dict[str, Job] = {}
    for fa in cfg.get("categories", ["SDQ"]):
        r = common.get(s, LIST_URL.format(fa=fa))
        r.encoding = r.encoding or "windows-1252"
        rows = parse_listing(r.text, fa)
        log.info("topjobs %s: %d vacancies listed", fa, len(rows))
        for job in rows:
            if job.key not in candidates and matcher.title_prefilter(job.title, "", job.category):
                candidates[job.key] = job
        common.polite_pause()

    out = [j for j in candidates.values() if common.reuse_known(j, known)]
    todo = [j for j in candidates.values() if j not in out]
    log.info("topjobs: %d internship candidates (%d already known), opening %d ads",
             len(candidates), len(out), len(todo))
    for job in todo:
        try:
            r = common.get(s, job.url)
            parse_ad(r.text, job)
            common.mark_fetched(job)
            if ocr and job.description_source == "title only" and job.ad_image_url:
                text = ocr(s, job.ad_image_url)
                if text:
                    job.description, job.description_source = text, "ocr"
                    if not job.apply_email:
                        e = common.find_apply_email(text)
                        if e:
                            job.apply_method, job.apply_email = APPLY_EMAIL, e
        except Exception as e:  # keep going with the listing data
            log.warning("topjobs ad failed %s: %s", job.url, e)
            job.description_source = "title only"
        out.append(job)
        common.polite_pause()
    return out
