"""Applies to the internships you marked Y in Internship_Tracker.xlsx.

  python apply.py            -> shows what it will do, asks once, then sends
  python apply.py --preview  -> builds the emails / ITPro forms and saves copies, sends nothing
  python apply.py --yes      -> no confirmation question
  python apply.py --rewrite  -> write the tailored letters again instead of reusing saved ones
  python apply.py --assist   -> walk through the jobs you have to apply for yourself (assist.bat)
  python apply.py --allow-reapply -> also apply to reposts of ads you already applied to (normally blocked)

Reposted ads: if you already applied to the same job (same company + title, or same email + title),
it is not sent again, even when it is marked Y.
Jobs the agent can't apply to (login, reCAPTCHA, company portal): the agent prepares the letter and
the right CV, opens the page in your browser and you submit it yourself.

Each letter's middle paragraphs are written by Gemini for the job ad and then fact-checked by Gemini
against your CV - DeepSeek never writes letters (config/tailored_template.txt holds
the fixed greeting, closing and signature). Letters are saved, so what --preview shows is exactly
what is sent later. If tailoring is not possible the standard config/email_template.txt is used.
Fully remote internships are never applied to.

Emails go from your Gmail with the CV attached. ITPro.lk jobs with the site's own
"Apply now" form are submitted through that form, with "Email me a copy" ticked.

The CV sent is the one generateCV.bat made for that job: a copy of the base CV for the job title
(SE / DevOps / QA / BA / General - see the 'cv:' section of config/profile.yaml) rearranged for the ad.
A Y job with no generated CV, or an out-of-date one (the ad or the master CV changed), is NOT applied
to - run generateCV.bat, check the CV, then run this again. BA internships are only applied to when
the ad mentions computer science or IT. If any CV file is missing or broken, nothing is sent.
"""
from __future__ import annotations

import argparse
import random
import sys
import time
from datetime import datetime

from agent import assist, config
from agent.db import (STATUS_APPLIED, STATUS_EXPIRED, STATUS_FAILED, STATUS_MANUAL, STATUS_REPOST, STATUS_SKIPPED,
                      STATUS_SUPERSEDED, JobDB, now)
from agent.history import History, reconcile
from agent.emailer import GmailSender, build_message, clean_title, company_name, compose, save_copy
from agent.extras import notify
from agent.itpro_apply import FormUnavailable, ItproFormSender, save_form_copy
from agent.cv_picker import CvChoice, CvPicker
from agent.cv_tailor import cleanup_old, tailored_choice
from agent.matcher import remote_reason
from agent.models import APPLY_EMAIL, APPLY_LABELS, APPLY_SITE_FORM_OPEN
from agent.report import _is_closed, wait_until_tracker_closed, write_apply_report, write_tracker
from agent.writer import Letter, LetterWriter
from search import sync_decisions


def _is_email(job) -> bool:
    return job.apply_method == APPLY_EMAIL and bool(job.apply_email)


def _is_itpro_form(job) -> bool:
    return job.site == "itpro" and job.apply_method == APPLY_SITE_FORM_OPEN


def make_letter_for(db, writer, rewrite: bool):
    """Returns letter_for(job): the saved letter when the ad is unchanged, otherwise a new one."""
    def letter_for(job) -> Letter:
        company, title = company_name(job), clean_title(job.title)
        fp = writer.fingerprint(job, company, title)
        saved = db.get_letter(job.key)
        if saved and saved["fingerprint"] == fp and not rewrite:
            return Letter(paragraphs=saved["paragraphs"] or "", source=saved["source"],
                          note=saved["note"] or "", model=saved["model"] or "", fingerprint=fp)
        letter = writer.write(job, company, title)
        # a standard letter caused only by a missing key / API trouble is not saved, so it is retried next time
        if not letter.temporary:
            db.save_letter(job.key, letter.fingerprint, letter.paragraphs, letter.source, letter.note, letter.model)
            db.commit()
        return letter
    return letter_for


def run_assist(db, settings, profile, picker, args, stamp, log=None) -> int:
    """assist.bat: the jobs waiting for you to apply yourself, one by one."""
    import logging
    log = log or logging.getLogger("apply")
    hist = History(db)
    rows = [(r, JobDB.job_of(r)) for r in db.all_rows() if r["status"] == STATUS_MANUAL]
    closed = [j for _, j in rows if _is_closed(j)]
    rows = [(r, j) for r, j in rows if not _is_closed(j)]
    if closed:
        print(f"{len(closed)} job(s) on your apply-yourself list have closed and are left out.")
    if not rows:
        print("\nNothing to apply for yourself right now.")
        return 0
    if not assist.interactive():
        print("assist.bat needs your keyboard - double-click it instead of running it in the background.")
        return 1
    print(f"\n{len(rows)} job(s) to apply for yourself. For each: the letter goes on your clipboard, the right CV "
          "is shown in Explorer and the job page opens in your browser.")
    ans = assist.ask("Type Y to start, or press Enter to stop: ")
    if (ans or "").strip().upper() != "Y":
        print("Stopped. Nothing was opened.")
        return 0
    writer = LetterWriter(settings, profile)
    letter_for = make_letter_for(db, writer, args.rewrite)
    tailor = None
    for n, (row, job) in enumerate(rows, 1):
        prev = hist.previous(job)
        if prev:
            print(f"\n[{n}/{len(rows)}] {job.title} | {job.company} - already applied on {prev['applied_at'][:10]}, skipped.")
            db.set_status(job.key, STATUS_REPOST, f"Same ad you applied to on {prev['applied_at'][:10]} ({prev['key']})")
            continue
        base = picker.choose(job)
        cv, why = tailored_choice(db, job, base)
        if cv is None and remote_reason(job):
            print(f"\n[{n}/{len(rows)}] {job.title} | {job.company} - fully remote, skipped (no CV made).")
            continue
        if cv is None:
            # CVs for this list are made only when you get here, so no tokens go on jobs you skip
            print(f"\n[{n}/{len(rows)}] {job.title} | {job.company}")
            print(f"   No up-to-date CV for this job ({why}).")
            ans = assist.ask("   Type Y to make it now (1-3 minutes, uses DeepSeek), N if you won't apply, "
                             "Q to stop, or press Enter to skip for now: ")
            ans = (ans or "").strip().upper()
            if ans == "Q":
                break
            if ans == "N":
                db.set_decision(job.key, "N")
                db.set_status(job.key, STATUS_SKIPPED, "You chose not to apply")
                db.commit()
                continue
            if ans != "Y":
                continue
            from agent import cv_render
            from agent.cv_tailor import CvTailor
            from generate_cv import make_cv
            tailor = tailor or CvTailor(settings, profile)
            ok, why = tailor.ready()
            if not ok:
                print(f"   Cannot make the CV: {why}.")
                continue
            with cv_render.PdfPrinter((settings.get("browser") or {}).get("channel", "msedge")) as printer:
                make_cv(tailor, printer, db, job, base, db.get_tailored(job.key), "   CV:", log)
            cv, why = tailored_choice(db, job, base)
            if cv is None:
                print(f"   Skipped: {why}.")
                continue
            print(f"   Check it before you upload it: {cv.path} (and changes.txt next to it)")
        subject, body = compose(profile, job, letter_for(job).paragraphs)
        pack = assist.save_pack(job, subject, body, cv, stamp)
        outcome = assist.walk_one(n, len(rows), job, body, cv, pack)
        if outcome == "done":
            db.set_status(job.key, STATUS_APPLIED, f"You applied on {assist.where(job)}", applied=True)
        elif outcome == "no":
            db.set_decision(job.key, "N")
            db.set_status(job.key, STATUS_SKIPPED, "You chose not to apply")
        db.commit()
        if outcome == "quit":
            break
    write_tracker(db, int(settings.get("min_score", 30)))
    print("\nDone. The tracker is updated.")
    return 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser()
    ap.add_argument("--preview", action="store_true", help="build emails / forms but do not send")
    ap.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    ap.add_argument("--rewrite", action="store_true", help="write tailored letters again (ignore saved ones)")
    ap.add_argument("--assist", action="store_true", help="apply yourself to the jobs the agent can't do")
    ap.add_argument("--allow-reapply", action="store_true", help="also apply to reposts of jobs already applied to")
    args = ap.parse_args()

    config.ensure_dirs()
    config.load_env()
    log = config.setup_logging("apply")
    settings, profile = config.load_settings(), config.load_profile()
    acfg = settings["apply"]
    stamp = datetime.now().strftime("%Y-%m-%d_%H%M")
    # ---------------- CVs: every CV listed in profile.yaml must be in place before anything is sent ----------------
    try:
        picker = CvPicker(profile)
        cv_problems = picker.check_files()
    except Exception as e:
        cv_problems = [str(e)]
    if cv_problems:
        print("\nStopped - nothing was sent. Fix these CV problems first:")
        for prob in cv_problems:
            print(f"  - {prob}")
            log.error("CV problem: %s", prob)
        return 1
    cvs: dict[str, CvChoice] = {}

    def cv_tag(job) -> str:
        return f"  [CV: {cvs[job.key].kind}]"

    db = JobDB()
    try:
        wait_until_tracker_closed("so your latest Y/N choices are read")
        sync_decisions(db, log)
        reconcile(db, log)                       # reposts of jobs you applied to / duplicate ads
        if args.assist:
            return run_assist(db, settings, profile, picker, args, stamp, log)
        if not args.preview:                      # apply.bat: tidy up generated CVs older than a month
            keep_days = int(settings.get("tailored_cv_keep_days", 30))
            gone, kept = cleanup_old(db, keep_days)
            if gone:
                print(f"Deleted {len(gone)} generated CV folder(s) older than {keep_days} days from cv\\tailored.")
                log.info("Deleted old CV folders: %s", ", ".join(gone))
            if kept:
                print(f"Kept {len(kept)} old CV folder(s) because those jobs replied with an interview/assessment.")
        hist = History(db)
        chosen, remote, blocked, repeats, needs_cv = [], [], [], [], []
        for row in db.all_rows():
            if row["decision"] != "Y" or row["status"] in (STATUS_APPLIED, STATUS_MANUAL, STATUS_SKIPPED,
                                                           STATUS_SUPERSEDED):
                continue
            job = JobDB.job_of(row)
            prev = None if args.allow_reapply else hist.previous(job)
            if prev:                              # same ad as one you already applied to: never twice
                if row["status"] != STATUS_REPOST:
                    repeats.append((job, prev))
                continue
            why = remote_reason(job)
            if why:
                remote.append((job, why))     # fully remote internships are not wanted
                continue
            cvs[job.key] = picker.choose(job)
            if cvs[job.key].blocked:
                blocked.append(job)           # BA internship whose ad does not mention CS / IT
                continue
            if row["status"] != STATUS_MANUAL and not _is_closed(job):
                tailored, why = tailored_choice(db, job, cvs[job.key])
                if tailored is None:
                    needs_cv.append((job, why))   # you see every CV before it is sent: generateCV.bat first
                    continue
                cvs[job.key] = tailored
            chosen.append((row, job))
        for job, why in remote:
            print(f"  Not applying (fully remote): {clean_title(job.title)} | {job.company} - {why}")
            if not args.preview:
                db.set_status(job.key, STATUS_SKIPPED, f"Fully remote - not applied ({why})")
        for job in blocked:
            print(f"  Not applying (BA rule): {clean_title(job.title)} | {job.company} - {cvs[job.key].blocked}")
            if not args.preview:
                db.set_status(job.key, STATUS_SKIPPED, f"Not applied - {cvs[job.key].blocked}")
        for job, prev in repeats:
            print(f"  Not applying (already applied on {prev['applied_at'][:10]}): {clean_title(job.title)} | "
                  f"{job.company} - same ad. Use --allow-reapply to send it anyway.")
            if not args.preview:
                db.set_status(job.key, STATUS_REPOST,
                              f"Same ad you applied to on {prev['applied_at'][:10]} ({prev['key']}) - not applied again")
        for job, why in needs_cv:
            print(f"  Not applying yet: {clean_title(job.title)} | {job.company} - {why}.")
        if needs_cv:
            print(f"  -> Run generateCV.bat to make {'this CV' if len(needs_cv) == 1 else 'these CVs'}, check "
                  f"{'it' if len(needs_cv) == 1 else 'them'} in cv\\tailored, then run this again.")
        db.commit()
        if not chosen:
            if not needs_cv:
                print("\nNo new jobs marked Y in Internship_Tracker.xlsx. Mark some with Y, save, close Excel and run again.")
            return 0

        emails = [(r, j) for r, j in chosen if _is_email(j)]
        forms = [(r, j) for r, j in chosen if not _is_email(j) and _is_itpro_form(j)]
        manual = [(r, j) for r, j in chosen if not _is_email(j) and not _is_itpro_form(j)]
        cap = int(acfg.get("max_emails_per_run", 15))
        form_cap = int(acfg.get("max_itpro_forms_per_run", 15))
        preview_note = " (PREVIEW - nothing is sent)" if args.preview else ""

        print(f"\nYou marked {len(chosen)} job(s) with Y.")
        if emails:
            print(f"  The agent will email {min(len(emails), cap)} of them{preview_note}:")
            for _, j in emails[:cap]:
                print(f"    - {clean_title(j.title)} | {j.company} -> {j.apply_email}{cv_tag(j)}")
            if len(emails) > cap:
                print(f"  ({len(emails) - cap} more will go next time - limit is {cap} per run)")
        if forms:
            print(f"  The agent will fill the ITPro.lk form for {min(len(forms), form_cap)} of them{preview_note}:")
            for _, j in forms[:form_cap]:
                print(f"    - {clean_title(j.title)} | {j.company} -> ITPro.lk form (copy emailed to you){cv_tag(j)}")
            if len(forms) > form_cap:
                print(f"  ({len(forms) - form_cap} more will go next time - limit is {form_cap} per run)")
        if manual:
            print(f"  {len(manual)} need you to apply on the website - the agent opens them for you with the letter ready.")

        # ---------------- letters (written before you confirm, saved for reuse) ----------------
        writer = LetterWriter(settings, profile)
        letters: dict[str, Letter] = {}
        letter_for = make_letter_for(db, writer, args.rewrite)
        to_write = [j for _, j in emails[:cap] + forms[:form_cap] + manual if not _is_closed(j)]
        if to_write:
            ok, why = writer.ready()
            if not ok:
                print(f"\nTailored letters are off ({why}) - the standard letter will be used.")
            else:
                print(f"\nPreparing {len(to_write)} letter(s) tailored to each ad...")
            for n, job in enumerate(to_write, 1):
                letters[job.key] = letter_for(job)
                lt = letters[job.key]
                tag = "tailored" if lt.source == "tailored" else "standard"
                print(f"  [{n}/{len(to_write)}] {tag:8s} {clean_title(job.title)} | {job.company}"
                      + (f"  ({lt.note})" if lt.note else ""))
            n_tail = sum(1 for l in letters.values() if l.source == "tailored")
            print(f"  -> {n_tail} tailored, {len(letters) - n_tail} standard. "
                  "Run preview_emails.bat first if you want to read them.")

        def letter_detail(job) -> str:
            lt = letters.get(job.key)
            if not lt:
                return ""
            return " | Letter: tailored" + (f" - {lt.note}" if lt.note else "") if lt.source == "tailored" \
                else f" | {lt.note or 'Letter: standard'}"

        sender = None
        if not args.preview and (emails or forms):
            if emails:
                sender = GmailSender(settings)
                ok, why = sender.ready()
                if not ok:
                    print(f"\nCannot send emails: {why}. See README.md, step 'Gmail app password'.")
                    return 1
            if not args.yes and sys.stdin and sys.stdin.isatty():
                if input("\nSend these applications now? Type Y and press Enter: ").strip().upper() != "Y":
                    print("Cancelled. Nothing was sent.")
                    return 0

        results = []
        sent_to = set()

        def record(job, result, **kw):
            results.append({"result": result, "title": job.title, "company": job.company,
                            "site": job.site_name, "url": job.url, "time": now(), **kw})

        late_manual = []

        def hand_back(job, why):
            """Can't be done by the agent after all -> goes to the 'apply yourself' list below."""
            job.apply_note = why
            late_manual.append((None, job))

        # ---------------- emails ----------------
        to_send = emails[:cap]
        if to_send:
            ctx = sender if sender else None
            if ctx:
                ctx.__enter__()
            try:
                for i, (row, job) in enumerate(to_send):
                    dedupe = (job.apply_email, clean_title(job.title).lower())
                    if dedupe in sent_to:
                        record(job, "Skipped - duplicate", to=job.apply_email,
                               detail="Same job and address already emailed in this run")
                        db.set_status(job.key, STATUS_APPLIED, "Duplicate of another posting", applied=True)
                        continue
                    if _is_closed(job):
                        record(job, "Not sent - closed", detail=f"Closing date {job.closing_iso or job.closing} has passed")
                        db.set_status(job.key, STATUS_EXPIRED, "Closed before applying")
                        continue
                    try:
                        subject, body = compose(profile, job, letters.get(job.key, Letter()).paragraphs)
                        cv = cvs[job.key]
                        msg = build_message(profile, job, subject, body, bool(acfg.get("bcc_yourself", False)), cv.path)
                        if args.preview:
                            path = save_copy(msg, job, stamp, preview=True)
                            record(job, "Preview only", to=job.apply_email, subject=subject,
                                   detail=f"Email saved for review: reports\\sent_emails\\{path.name}"
                                   + f" | CV: {cv.kind} ({cv.reason})" + letter_detail(job))
                            continue
                        ctx.send(msg)
                        save_copy(msg, job, stamp, preview=False)
                        db.set_message_id(job.key, msg["Message-ID"])   # lets the reply check find answers
                        sent_to.add(dedupe)
                        db.set_status(job.key, STATUS_APPLIED, f"Emailed {job.apply_email}", applied=True)
                        db.commit()
                        record(job, "Applied - email sent", to=job.apply_email, subject=subject,
                               detail=f"{cv.kind} CV attached" + (", copy sent to you (Bcc)" if acfg.get("bcc_yourself", False) else "")
                               + letter_detail(job))
                        log.info("Sent: %s -> %s (CV: %s)", job.title, job.apply_email, cv.kind)
                    except Exception as e:
                        log.exception("Sending failed for %s", job.key)
                        db.set_status(job.key, STATUS_FAILED, str(e)[:150])
                        record(job, "Failed", to=job.apply_email, detail=str(e)[:300])
                    if i < len(to_send) - 1 and not args.preview:
                        time.sleep(random.uniform(*acfg.get("delay_between_emails_seconds", [25, 50])))
            finally:
                if ctx:
                    ctx.__exit__(None, None, None)

        # ---------------- ITPro.lk forms ----------------
        to_fill = forms[:form_cap]
        if to_fill:
            try:
                itpro = ItproFormSender(profile)
            except Exception as e:
                itpro = None
                log.error("ITPro forms not possible: %s", e)
            for i, (row, job) in enumerate(to_fill):
                if itpro is None:
                    db.set_status(job.key, STATUS_FAILED, "ITPro form sender could not start - see log") if not args.preview else None
                    record(job, "Failed", to="ITPro.lk form", detail="ITPro form sender could not start - see logs\\agent.log")
                    continue
                if _is_closed(job):
                    record(job, "Not sent - closed", detail=f"Closing date {job.closing_iso or job.closing} has passed")
                    if not args.preview:
                        db.set_status(job.key, STATUS_EXPIRED, "Closed before applying")
                    continue
                _, body = compose(profile, job, letters.get(job.key, Letter()).paragraphs)
                cv = cvs[job.key]
                if args.preview:
                    path = save_form_copy(job, itpro.name, itpro.email, body, itpro.cv_name, stamp, preview=True,
                                          cv_kind=cv.kind)
                    record(job, "Preview only", to="ITPro.lk form",
                           detail=f"Form content saved for review: reports\\sent_emails\\{path.name}"
                           + f" | CV: {cv.kind} ({cv.reason})" + letter_detail(job))
                    continue
                try:
                    outcome, info = itpro.submit(job, body, cv.path)
                    if outcome == "already":
                        record(job, "Skipped - already applied", to="ITPro.lk form",
                               detail=f"ITPro says you already applied on {info}. Not sent again.")
                        db.set_status(job.key, STATUS_APPLIED, f"Already applied on ITPro ({info})", applied=True)
                    else:
                        save_form_copy(job, itpro.name, itpro.email, body, itpro.cv_name, stamp,
                                       preview=False, result=f"Submitted, ITPro confirmed ({info})", cv_kind=cv.kind)
                        db.set_status(job.key, STATUS_APPLIED, "ITPro.lk form submitted (copy emailed to you)",
                                      applied=True)
                        record(job, "Applied - ITPro form submitted", to="ITPro.lk form",
                               detail=f"{cv.kind} CV uploaded, 'Email me a copy' ticked - ITPro emails the copy to {itpro.email}"
                               + letter_detail(job))
                        log.info("ITPro form submitted: %s | %s (CV: %s)", job.title, job.company, cv.kind)
                    db.commit()
                except FormUnavailable as e:
                    hand_back(job, f"{e}. Open the link and apply yourself.")
                except Exception as e:
                    log.exception("ITPro form failed for %s", job.key)
                    db.set_status(job.key, STATUS_FAILED, str(e)[:150])
                    record(job, "Failed", to="ITPro.lk form", detail=str(e)[:300])
                if i < len(to_fill) - 1:
                    time.sleep(random.uniform(*acfg.get("delay_between_itpro_forms_seconds", [20, 40])))

        # ---------------- apply yourself: the agent opens everything, you submit ----------------
        for _, job in manual + late_manual:
            if _is_closed(job):
                record(job, "Not sent - closed", detail=f"Closing date {job.closing_iso or job.closing} has passed")
                if not args.preview:
                    db.set_status(job.key, STATUS_EXPIRED, "Closed before applying")
        yourself = [(j, j.apply_note or APPLY_LABELS.get(j.apply_method, "")) for _, j in manual + late_manual
                    if not _is_closed(j)]
        walk = False
        if yourself and not args.preview and assist.interactive():
            ans = assist.ask(f"\n{len(yourself)} job(s) need you to apply on the website. Open them now, one by one, "
                             "with the letter on your clipboard? Type Y to start, or press Enter to do it later "
                             "with assist.bat: ")
            walk = (ans or "").strip().upper() == "Y"
        stopped = False
        for n, (job, how) in enumerate(yourself, 1):
            cv = cvs[job.key]
            if job.key not in letters:
                letters[job.key] = letter_for(job)
            subject, body = compose(profile, job, letters[job.key].paragraphs)
            pack = assist.save_pack(job, subject, body, cv, stamp)
            outcome = "later"
            if walk and not stopped:
                outcome = assist.walk_one(n, len(yourself), job, body, cv, pack)
                stopped = outcome == "quit"
            if outcome == "done":
                db.set_status(job.key, STATUS_APPLIED, f"You applied on {assist.where(job)}", applied=True)
                record(job, "Applied - by you", detail=f"{cv.kind} CV | letter: reports\\apply_yourself\\{pack.name}")
            elif outcome == "no":
                db.set_decision(job.key, "N")
                db.set_status(job.key, STATUS_SKIPPED, "You chose not to apply")
                record(job, "Not applying - your choice")
            else:
                record(job, "Apply yourself - open the link",
                       detail=f"{APPLY_LABELS.get(job.apply_method, '')}. {how} | Upload the {cv.kind} CV "
                              f"({cv.path}) | Letter ready: reports\\apply_yourself\\{pack.name} | Run assist.bat")
                if not args.preview:
                    db.set_status(job.key, STATUS_MANUAL, how)
            db.commit()
        db.commit()

        report = write_apply_report(results, stamp)
        write_tracker(db, int(settings.get("min_score", 30)))
        sent = sum(1 for r in results if r["result"] == "Applied - email sent")
        filled = sum(1 for r in results if r["result"] == "Applied - ITPro form submitted")
        failed = sum(1 for r in results if r["result"].startswith("Failed"))
        by_you = sum(1 for r in results if r["result"] == "Applied - by you")
        todo = sum(1 for r in results if r["result"].startswith("Apply yourself"))
        print(f"\nDone. Emails sent: {sent}, ITPro forms submitted: {filled}, applied by you: {by_you}, "
              f"failed: {failed}, still to apply yourself: {todo}" + (" (run assist.bat)" if todo else "") + ".")
        print(f"Report: {report}")
        notify(settings, "Applications done",
               f"Emails {sent}, ITPro forms {filled}, by you {by_you}, failed {failed}, {todo} to apply yourself", report)
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
