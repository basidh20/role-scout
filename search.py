"""Finds new internships on the job sites and updates the Excel tracker (run_search.bat).

Each run also:
  - marks reposts of ads you already applied to, so they are never applied to twice
  - reuses ad details opened in the last week instead of opening every page again
  - adds a one-line Gemini fit check for new jobs (and older ones still waiting)
  - checks Gmail (read-only) for replies to your applications
"""
from __future__ import annotations

import re
import sys
import time
from datetime import datetime

from agent import config
from agent.db import STATUS_NEW, STATUS_SEEN, STATUS_SKIPPED, JobDB
from agent.extras import make_ocr, notify
from agent.fit import FitChecker
from agent.history import reconcile
from agent.matcher import Matcher, is_remote
from agent.report import (_is_closed, read_decisions, wait_until_tracker_closed, write_search_report,
                          write_tracker)
from agent.sites import common, itpro, rooster, topjobs, xpress

SITES = {"topjobs": topjobs, "xpress": xpress, "rooster": rooster, "itpro": itpro}
LOCK = config.ROOT / "data" / "search.lock"


def sync_decisions(db: JobDB, log) -> int:
    n = 0
    for key, val in read_decisions().items():
        row = db.get(key)
        if not row:
            continue
        if (row["decision"] or "") != val:
            db.set_decision(key, val)
            n += 1
        if val == "N" and row["status"] in (STATUS_NEW, STATUS_SEEN):
            db.set_status(key, STATUS_SKIPPED)
        if val != "N" and row["status"] == STATUS_SKIPPED:
            db.set_status(key, STATUS_SEEN)
    db.commit()
    if n:
        log.info("Read %d Y/N choices from the tracker", n)
    return n


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def known_jobs(db: JobDB) -> dict:
    """Jobs already in the database, so their ad pages are not opened again for a week."""
    known = {}
    for row in db.all_rows():
        job = JobDB.job_of(row)
        if not job.details_at:          # saved before this was tracked: details are from the last run
            job.details_at = (row["last_seen"] or "")[:10]
        known[row["key"]] = job
    return known


def run_fit_checks(db: JobDB, settings: dict, profile: dict, min_score: int, log) -> int:
    fitter = FitChecker(settings, profile)
    ok, why = fitter.ready()
    if not ok:
        log.info("Fit check skipped: %s", why)
        return 0
    todo = []
    for row in db.all_rows():
        if row["status"] not in (STATUS_NEW, STATUS_SEEN):
            continue
        job = JobDB.job_of(row)
        if job.fit or job.score < min_score or _is_closed(job) or is_remote(job) or not fitter.can_check(job):
            continue
        todo.append((row["status"] != STATUS_NEW, -job.score, job))   # new jobs first, best match first
    todo.sort(key=lambda t: t[:2])
    done = 0
    for _, _, job in todo[: fitter.max_per_run]:
        try:
            job.fit, job.fit_reason = fitter.check(job)
        except RuntimeError as e:
            log.warning("Fit check stopped for this run: %s", e)
            break
        except ValueError as e:
            log.info("Fit check failed for %s: %s", job.key, e)
            continue
        db.update_data(job)
        db.commit()
        done += 1
    if todo:
        log.info("Fit checks: %d done, %d still to do next time", done, max(0, len(todo) - done))
    return done


def check_inbox(db: JobDB, settings: dict, log) -> list:
    if not (settings.get("replies") or {}).get("check_after_search", True):
        return []
    try:
        from agent.inbox import check_replies
        res = check_replies(db, log)
    except Exception as e:
        log.warning("Reply check failed: %s", e)
        return []
    if res.get("error"):
        log.warning("Reply check skipped: %s", res["error"])
        return []
    for kind, job, subject, day in res["new"]:
        print(f"  Reply - {kind}: {job.company} ({job.title}) on {day}: {subject}")
    return res["new"]


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    config.ensure_dirs()
    config.load_env()
    log = config.setup_logging("search")
    settings, profile = config.load_settings(), config.load_profile()
    common.set_delay(settings.get("page_delay_seconds", [1.0, 2.5]))
    common.set_refresh_days(settings.get("refetch_details_after_days", 7))
    min_score = int(settings.get("min_score", 30))

    if LOCK.exists() and time.time() - LOCK.stat().st_mtime < 2 * 3600:
        log.info("Another search is still running (lock file present) - skipping this run")
        return 0
    LOCK.write_text(str(datetime.now()))
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    db = JobDB()
    try:
        log.info("=== Search run %s ===", stamp)
        wait_until_tracker_closed("so your latest Y/N choices are read")
        sync_decisions(db, log)
        # last run's "New" jobs are now just waiting for a decision
        db.mark_seen([r["key"] for r in db.all_rows() if r["status"] == STATUS_NEW])
        known = known_jobs(db)

        matcher = Matcher(profile)
        ocr = make_ocr(settings)
        stats, relevant = {}, []
        for name, module in SITES.items():
            if not settings["sites"].get(name, {}).get("enabled"):
                continue
            st = stats.setdefault(module.__name__.split(".")[-1], {})
            try:
                jobs = module.fetch(settings, matcher, ocr, known)
                st["listed"] = len(jobs)
                for job in jobs:
                    if matcher.evaluate(job):
                        relevant.append(job)
                st["relevant"] = sum(1 for j in relevant if j.site == name)
            except Exception as e:
                log.exception("%s failed", name)
                st["error"] = str(e)[:200]

        # the same internship posted several times on one site: keep the one that closes last
        by_site: dict[str, list] = {}
        for job in relevant:
            by_site.setdefault(job.site + "|" + _norm(job.company) + "|" + _norm(job.title), []).append(job)
        kept = []
        for same in by_site.values():
            same.sort(key=lambda j: j.closing_iso or "", reverse=True)
            if len(same) > 1:
                same[0].notes.append(f"Posted {len(same)} times on {same[0].site_name}")
            kept.append(same[0])
        relevant = kept
        # the same internship on more than one site
        groups: dict[str, list] = {}
        for job in relevant:
            groups.setdefault(_norm(job.company) + "|" + _norm(job.title), []).append(job)
        for same in groups.values():
            if len(same) > 1:
                for job in same:
                    others = sorted({j.site_name for j in same if j is not job})
                    job.notes.append("Also posted on " + ", ".join(others))

        # a page opened again (details older than a week) keeps its fit check if the ad text is unchanged
        for job in relevant:
            old = known.get(job.key)
            if old and not job.fit and old.fit and old.description == job.description:
                job.fit, job.fit_reason = old.fit, old.fit_reason

        new_keys = []
        for job in relevant:
            is_new = db.upsert(job)
            if is_new and job.score >= min_score and not _is_closed(job):
                new_keys.append(job.key)
            stats[job.site]["new"] = stats[job.site].get("new", 0) + (1 if job.key in new_keys else 0)
        db.forget_old(int(settings.get("forget_after_days", 60)))
        db.commit()
        reconcile(db, log)                  # reposts of applied jobs / duplicate ads
        new_keys = [k for k in new_keys if (db.get(k) is not None and db.get(k)["status"] == STATUS_NEW)]
        run_fit_checks(db, settings, profile, min_score, log)
        replies = check_inbox(db, settings, log)

        rows = {r["key"]: r for r in db.all_rows()}
        new_items = sorted(((rows[k], JobDB.job_of(rows[k])) for k in new_keys), key=lambda rj: -rj[1].score)
        tracker = write_tracker(db, min_score)
        report = write_search_report(new_items, stats, stamp, db)
        log.info("New matching internships: %d | tracker: %s | report: %s", len(new_items), tracker.name, report.name)
        if new_items:
            notify(settings, f"{len(new_items)} new internship(s) found",
                   "Open Internship_Tracker.xlsx, mark Y on the ones you want, then run apply.bat", tracker)
        important = [r for r in replies if r[0] in ("Interview", "Assessment", "Bounced")]
        if important:
            notify(settings, f"{len(important)} reply(s) need your attention",
                   "; ".join(f"{k}: {j.company}" for k, j, _, _ in important)[:200], tracker)
        errors = [f"{k}: {v['error']}" for k, v in stats.items() if v.get("error")]
        if errors:
            notify(settings, "Internship agent: a site failed", "; ".join(errors)[:200])
        return 0
    finally:
        db.close()
        LOCK.unlink(missing_ok=True)


if __name__ == "__main__":
    sys.exit(main())
