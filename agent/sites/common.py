"""Shared helpers for the site scrapers."""
from __future__ import annotations

import logging
import random
import re
import time
from contextlib import contextmanager
from datetime import date

import requests

log = logging.getLogger("sites")

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36 Edg/126.0"
)

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
IGNORE_EMAIL_DOMAINS = ("topjobs.lk", "xpress.jobs", "rooster.jobs", "rooster.org", "itpro.lk",
                        "example.com", "sentry.io", "wixpress.com")
IGNORE_EMAIL_SUFFIX = (".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp")
PREFERRED_EMAIL_WORDS = ("career", "recruit", "hr", "jobs", "talent", "hiring", "intern", "people")

_delay_range = (1.0, 2.5)


def set_delay(rng):
    global _delay_range
    _delay_range = tuple(rng)


def polite_pause():
    time.sleep(random.uniform(*_delay_range))


# ---------- reusing ad details already in the database ----------
# Opening every ad page on every run is what made searches take 5-17 minutes. An ad
# already opened in the last `refetch_details_after_days` days is not opened again.
_refresh_days = 7
PAGE_NOTES = ("The application form has extra questions",)      # notes that come from the ad page
_PAGE_FIELDS = ("description", "description_source", "ad_image_url", "apply_method", "apply_email",
                "apply_note", "details_at", "fit", "fit_reason")
_FILL_FIELDS = ("company", "category", "job_type", "location", "posted", "closing", "closing_iso")


def set_refresh_days(days):
    global _refresh_days
    _refresh_days = max(0, int(days))


def mark_fetched(job) -> None:
    job.details_at = date.today().isoformat()


def reuse_known(job, known: dict | None) -> bool:
    """Copies the saved details of an ad opened recently instead of opening its page again."""
    old = (known or {}).get(job.key)
    if old is None or _refresh_days == 0:
        return False
    if old.description_source == "title only" and not old.ad_image_url:
        return False                     # the page failed to load last time: try again
    try:
        age = (date.today() - date.fromisoformat((old.details_at or "")[:10])).days
    except ValueError:
        return False
    if age >= _refresh_days:
        return False
    for f in _PAGE_FIELDS:
        setattr(job, f, getattr(old, f))
    for f in _FILL_FIELDS:                # the listing's own value wins (fresher closing dates etc.)
        if not getattr(job, f) and getattr(old, f):
            setattr(job, f, getattr(old, f))
    job.expired = job.expired or old.expired
    job.notes += [n for n in old.notes if n in PAGE_NOTES and n not in job.notes]
    return True


def session() -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "en-US,en;q=0.9"})
    return s


def get(s: requests.Session, url: str, **kw) -> requests.Response:
    for attempt in range(3):
        try:
            r = s.get(url, timeout=30, **kw)
            r.raise_for_status()
            return r
        except requests.RequestException as e:
            log.warning("GET failed (%s/3) %s: %s", attempt + 1, url, e)
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"Could not load {url}")


def find_apply_email(text: str) -> str:
    """Best email address to apply to, found in the ad text (not the job board's own)."""
    found = []
    for m in EMAIL_RE.findall(text or ""):
        e = m.strip(".").lower()
        if e.endswith(IGNORE_EMAIL_SUFFIX) or any(e.endswith("@" + d) or e.endswith("." + d) for d in IGNORE_EMAIL_DOMAINS):
            continue
        if e not in found:
            found.append(e)
    if not found:
        return ""
    for e in found:
        if any(w in e.split("@")[0] for w in PREFERRED_EMAIL_WORDS):
            return e
    return found[0]


def collapse(text: str) -> str:
    lines = [ln.strip() for ln in (text or "").splitlines()]
    out, blank = [], False
    for ln in lines:
        if not ln:
            if not blank and out:
                out.append("")
            blank = True
            continue
        out.append(ln)
        blank = False
    return "\n".join(out).strip()


@contextmanager
def browser(settings: dict):
    """Playwright browser. Uses Microsoft Edge (already on Windows), falls back to Chromium."""
    from playwright.sync_api import sync_playwright

    cfg = settings.get("browser", {})
    with sync_playwright() as p:
        try:
            b = p.chromium.launch(channel=cfg.get("channel") or None, headless=cfg.get("headless", True))
        except Exception as e:  # Edge missing -> bundled chromium
            log.warning("Could not start %s (%s); using Playwright Chromium", cfg.get("channel"), e)
            b = p.chromium.launch(headless=cfg.get("headless", True))
        ctx = b.new_context(user_agent=USER_AGENT, viewport={"width": 1366, "height": 900})
        ctx.set_default_timeout(45000)
        try:
            yield ctx
        finally:
            ctx.close()
            b.close()
